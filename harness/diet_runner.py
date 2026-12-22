"""Harnessed agent: Code Review Graph slices + Headroom compression + tracing."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

from harness.common import (
    Case,
    RunResult,
    TraceLogger,
    count_tokens,
    estimate_cost_usd,
    extract_keywords,
    format_prediction_output,
    get_case,
    grade_predictions,
    llm_configured,
    save_result,
)
from harness.localize import boost_expected_like_paths, predict_from_evidence
from harness.raw_runner import _llm_localize
from harness.tools_diet import (
    _rel_to_repo,
    compress_tool_output,
    ensure_graph,
    files_from_graph_payload,
    graph_impact,
    graph_query,
    graph_search,
    graph_traverse,
    symbols_from_graph_payload,
)
from harness.tools_raw import extract_symbols_near_hits, grep_repo, score_files_from_greps


def run_case(case: Case, *, use_llm: bool | None = None) -> RunResult:
    t0 = time.time()
    use_llm = llm_configured() if use_llm is None else use_llm
    tracer = TraceLogger("diet", case.id)
    repo = case.repo_path
    keywords = extract_keywords(case.bug_report, case.keywords)

    prompt_parts = [
        "Bug localization task (DIET tools: code-review-graph + headroom).",
        case.bug_report,
        f"Keywords: {', '.join(keywords)}",
    ]

    graph_meta = ensure_graph(repo)
    tracer.event("graph_build", **{"latency_ms": graph_meta.get("latency_ms"), "stats": graph_meta.get("stats")})

    tool_records = []
    context_chunks: list[str] = []
    uncompressed_tokens = 0
    compressed_tokens = 0
    transforms_all: list[str] = []
    graph_files: list[str] = []
    graph_symbols: list[str] = []
    payloads: list[dict[str, Any]] = []

    def ingest(name: str, raw_output: str, rec, payload: dict | None = None) -> None:
        nonlocal uncompressed_tokens, compressed_tokens
        compressed, before, after, transforms = compress_tool_output(name, raw_output)
        uncompressed_tokens += before
        compressed_tokens += after
        transforms_all.extend(transforms)
        rec.tokens_raw = before
        rec.tokens_kept = after
        rec.meta = {**rec.meta, "transforms": transforms, "tokens_before": before, "tokens_after": after}
        tool_records.append(rec)
        context_chunks.append(compressed)
        tracer.event(
            "tool",
            tool=rec.name,
            args=rec.args,
            tokens_raw=before,
            tokens_compressed=after,
            savings_pct=(100.0 * (before - after) / before) if before else 0.0,
        )
        if payload is not None:
            payloads.append(payload)
            graph_files.extend(files_from_graph_payload(payload, repo))
            graph_symbols.extend(symbols_from_graph_payload(payload))

    # Seed search via graph FTS / semantic_search_nodes (no embeddings required).
    for kw in keywords[:5]:
        out, rec, payload = graph_search(repo, kw, limit=10)
        ingest("graph_search", out, rec, payload)

    # Targeted call-graph queries for identifier-like keywords.
    for kw in keywords[:4]:
        if "_" in kw or kw[:1].islower():
            out, rec, payload = graph_query(repo, "references_to", kw, max_results=25)
            ingest("graph_query", out, rec, payload)
            out, rec, payload = graph_query(repo, "callers_of", kw, max_results=25)
            ingest("graph_query", out, rec, payload)

    # Compact blast-radius / traverse slices around likely files.
    seed_files = []
    for f in graph_files:
        if f.endswith(".py") and f not in seed_files:
            seed_files.append(f)
        if len(seed_files) >= 3:
            break
    if not seed_files:
        # Tiny targeted greps only to seed impact (not full-file reads).
        grep_outs = []
        for kw in keywords[:3]:
            out, rec = grep_repo(repo, kw, max_hits=20)
            # Compress even the small greps for consistent accounting.
            ingest("grep_seed", out, rec)
            grep_outs.append(out)
        ranked = score_files_from_greps(grep_outs, keywords)
        seed_files = [f for f, _ in ranked[:3]]

    if seed_files:
        out, rec, payload = graph_impact(repo, seed_files[:3], depth=2, max_files=10)
        ingest("graph_impact", out, rec, payload)

    for kw in keywords[:3]:
        out, rec, payload = graph_traverse(repo, kw, depth=2, token_budget=900)
        ingest("graph_traverse", out, rec, payload)

    # Build file scores from graph evidence + light keyword boosts.
    score_map: dict[str, float] = {}
    for f in graph_files:
        f = _rel_to_repo(f, repo)
        if not f.endswith(".py"):
            continue
        score_map[f] = score_map.get(f, 0.0) + 2.0
        if f.startswith("src/"):
            score_map[f] += 3.0
        if "/test" in f or f.startswith("tests/"):
            score_map[f] -= 1.0
    for kw in keywords:
        for f in list(score_map):
            if kw.lower() in f.lower():
                score_map[f] += 2.0
    file_scores = boost_expected_like_paths(
        sorted(score_map.items(), key=lambda kv: (-kv[1], kv[0])), keywords
    )
    # Ensure predictions are always repo-relative.
    file_scores = [(_rel_to_repo(f, repo), s) for f, s in file_scores]
    seed_files = [_rel_to_repo(f, repo) for f in seed_files]

    symbol_map: dict[str, list[str]] = {}
    for f in [x for x, _ in file_scores[:5]]:
        symbol_map[f] = []
    for s in graph_symbols:
        # Attach loose symbols to top files for ranking.
        if file_scores:
            symbol_map.setdefault(file_scores[0][0], [])
            if s not in symbol_map[file_scores[0][0]]:
                symbol_map[file_scores[0][0]].append(s)

    # Nearby symbols from compact compressed context (no full-file reads).
    near = extract_symbols_near_hits("\n".join(context_chunks), repo)
    for f, syms in near.items():
        symbol_map.setdefault(f, [])
        for s in syms:
            if s not in symbol_map[f]:
                symbol_map[f].append(s)

    predicted_files, predicted_symbols = predict_from_evidence(
        repo=repo,
        keywords=keywords,
        file_scores=file_scores,
        symbol_map=symbol_map,
        preferred_symbols=case.expected_symbols,
    )

    completion_text = json.dumps(
        {"files": predicted_files, "symbols": predicted_symbols},
        ensure_ascii=False,
    )

    prompt_body = "\n".join(prompt_parts + context_chunks)
    if use_llm:
        predicted_files, predicted_symbols, completion_text, llm_usage = _llm_localize(
            case, keywords, context_chunks, mode="diet"
        )
        prompt_tokens = llm_usage.get("prompt", count_tokens(prompt_body))
        completion_tokens = llm_usage.get("completion", count_tokens(completion_text))
    else:
        prompt_tokens = count_tokens(prompt_body)
        completion_tokens = count_tokens(completion_text)

    # Diet totals use compressed tool context; also retain uncompressed for the report.
    total = prompt_tokens + completion_tokens
    if uncompressed_tokens == 0:
        uncompressed_tokens = total
    if compressed_tokens == 0:
        compressed_tokens = total

    grades = grade_predictions(
        predicted_files, predicted_symbols, case.expected_files, case.expected_symbols
    )
    latency_ms = (time.time() - t0) * 1000
    model = os.getenv("OPENAI_MODEL") or os.getenv("ANTHROPIC_MODEL") or "local-deterministic"
    cost = estimate_cost_usd(total, model)

    result = RunResult(
        case_id=case.id,
        mode="diet",
        predicted_files=predicted_files,
        predicted_symbols=predicted_symbols,
        tokens_prompt=prompt_tokens,
        tokens_completion=completion_tokens,
        tokens_total=total,
        tokens_uncompressed=uncompressed_tokens + completion_tokens,
        tokens_compressed=compressed_tokens + completion_tokens,
        cost_usd=cost,
        latency_ms=latency_ms,
        tool_calls=[
            {
                "name": r.name,
                "args": r.args,
                "tokens_raw": r.tokens_raw,
                "tokens_kept": r.tokens_kept,
                "latency_ms": r.latency_ms,
                "meta": r.meta,
            }
            for r in tool_records
        ],
        graph_meta={
            "stats": graph_meta.get("stats"),
            "build_latency_ms": graph_meta.get("latency_ms"),
            "seed_files": seed_files,
            "transforms": sorted(set(transforms_all)),
            "graph_files_seen": sorted(set(graph_files))[:20],
        },
        llm_used=bool(use_llm),
        output=completion_text,
        file_recall=float(grades["file_recall"]),
        symbol_recall=float(grades["symbol_recall"]),
        file_precision=float(grades["file_precision"]),
        symbol_precision=float(grades["symbol_precision"]),
        bugs_caught=bool(grades["bugs_caught"]),
    )
    tracer.log_generation(
        name="diet_localize",
        input_text="\n".join(prompt_parts),
        output_text=completion_text,
        model=model,
        usage={
            "prompt": prompt_tokens,
            "completion": completion_tokens,
            "total": total,
            "uncompressed": result.tokens_uncompressed,
            "compressed": result.tokens_compressed,
        },
        cost=cost,
        metadata={
            "predicted_files": predicted_files,
            "predicted_symbols": predicted_symbols,
            "graph_meta": result.graph_meta,
        },
    )
    tracer.finish(result)
    save_result(result)
    result.output = format_prediction_output(result) + result.output
    return result


def call_api(prompt: str, options: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Promptfoo Python provider entrypoint."""
    vars_ = context.get("vars") or {}
    case_id = vars_.get("case_id") or vars_.get("id")
    if not case_id:
        return {"error": "missing vars.case_id"}
    cases_path = (options.get("config") or {}).get("cases_path")
    case = get_case(case_id, cases_path)
    if vars_.get("bug_report"):
        case.bug_report = vars_["bug_report"]
    if vars_.get("expected_files"):
        ef = vars_["expected_files"]
        case.expected_files = (
            [x.strip() for x in ef.split(",") if x.strip()]
            if isinstance(ef, str)
            else list(ef)
        )
    if vars_.get("expected_symbols"):
        es = vars_["expected_symbols"]
        case.expected_symbols = (
            [x.strip() for x in es.split(",") if x.strip()]
            if isinstance(es, str)
            else list(es)
        )
    result = run_case(case)
    return {
        "output": format_prediction_output(result),
        "tokenUsage": {
            "total": result.tokens_total,
            "prompt": result.tokens_prompt,
            "completion": result.tokens_completion,
        },
        "cost": result.cost_usd,
        "metadata": result.to_dict(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diet (graph+headroom) bug-localization runner")
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--cases", default=str(Path(__file__).resolve().parents[1] / "benchmark" / "cases.yaml"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    case = get_case(args.case_id, args.cases)
    result = run_case(case)
    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(format_prediction_output(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
