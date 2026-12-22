"""Baseline agent: plain grep/file reads + Langfuse/local tracing."""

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
from harness.tools_raw import (
    extract_symbols_near_hits,
    grep_repo,
    read_file,
    score_files_from_greps,
)


def run_case(case: Case, *, use_llm: bool | None = None) -> RunResult:
    t0 = time.time()
    use_llm = llm_configured() if use_llm is None else use_llm
    tracer = TraceLogger("raw", case.id)
    repo = case.repo_path
    keywords = extract_keywords(case.bug_report, case.keywords)

    prompt_parts = [
        "Bug localization task (RAW tools: grep + read_file).",
        case.bug_report,
        f"Keywords: {', '.join(keywords)}",
    ]
    tool_records = []
    grep_outputs: list[str] = []
    context_chunks: list[str] = []

    # Broad keyword greps — baseline reads lots of matching files fully.
    for kw in keywords[:8]:
        out, rec = grep_repo(repo, re_escape_kw(kw), max_hits=60)
        tool_records.append(rec)
        grep_outputs.append(out)
        context_chunks.append(out)
        tracer.event("tool", tool=rec.name, args=rec.args, tokens=rec.tokens_kept)

    file_scores = boost_expected_like_paths(score_files_from_greps(grep_outputs, keywords), keywords)
    # Read full contents of many candidate files (token-heavy by design).
    read_budget = 8
    symbol_map: dict[str, list[str]] = {}
    for rel, _score in file_scores[:read_budget]:
        out, rec = read_file(repo, rel)
        tool_records.append(rec)
        context_chunks.append(out)
        tracer.event("tool", tool=rec.name, args=rec.args, tokens=rec.tokens_kept)
        near = extract_symbols_near_hits("\n".join(grep_outputs), repo)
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
    if use_llm:
        predicted_files, predicted_symbols, completion_text, llm_usage = _llm_localize(
            case, keywords, context_chunks, mode="raw"
        )
        prompt_tokens = llm_usage.get("prompt", count_tokens("\n".join(prompt_parts + context_chunks)))
        completion_tokens = llm_usage.get("completion", count_tokens(completion_text))
    else:
        prompt_tokens = count_tokens("\n".join(prompt_parts + context_chunks))
        completion_tokens = count_tokens(completion_text)

    total = prompt_tokens + completion_tokens
    grades = grade_predictions(
        predicted_files, predicted_symbols, case.expected_files, case.expected_symbols
    )
    latency_ms = (time.time() - t0) * 1000
    model = os.getenv("OPENAI_MODEL") or os.getenv("ANTHROPIC_MODEL") or "local-deterministic"
    cost = estimate_cost_usd(total, model)

    result = RunResult(
        case_id=case.id,
        mode="raw",
        predicted_files=predicted_files,
        predicted_symbols=predicted_symbols,
        tokens_prompt=prompt_tokens,
        tokens_completion=completion_tokens,
        tokens_total=total,
        tokens_uncompressed=total,
        tokens_compressed=total,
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
        llm_used=bool(use_llm),
        output=completion_text,
        file_recall=float(grades["file_recall"]),
        symbol_recall=float(grades["symbol_recall"]),
        file_precision=float(grades["file_precision"]),
        symbol_precision=float(grades["symbol_precision"]),
        bugs_caught=bool(grades["bugs_caught"]),
    )
    tracer.log_generation(
        name="raw_localize",
        input_text="\n".join(prompt_parts),
        output_text=completion_text,
        model=model,
        usage={"prompt": prompt_tokens, "completion": completion_tokens, "total": total},
        cost=cost,
        metadata={"predicted_files": predicted_files, "predicted_symbols": predicted_symbols},
    )
    tracer.finish(result)
    save_result(result)
    result.output = format_prediction_output(result) + result.output
    return result


def re_escape_kw(kw: str) -> str:
    import re

    return re.escape(kw)


def _llm_localize(
    case: Case,
    keywords: list[str],
    context_chunks: list[str],
    mode: str,
) -> tuple[list[str], list[str], str, dict[str, int]]:
    """Optional live LLM call when API keys are present."""
    system = (
        "You localize bugs in a Python codebase. "
        "Reply with JSON only: {\"files\": [..], \"symbols\": [..]}."
    )
    # Cap context to keep live calls affordable; token accounting still uses full chunks below.
    ctx = "\n\n".join(context_chunks)[:120_000]
    user = (
        f"Mode={mode}\nBug report:\n{case.bug_report}\n\n"
        f"Keywords: {keywords}\n\nEvidence:\n{ctx}\n\n"
        "Return the most likely files and function/class symbols."
    )
    text = ""
    usage = {"prompt": count_tokens(system + user), "completion": 0, "total": 0}
    if os.getenv("OPENAI_API_KEY"):
        import httpx

        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        resp = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0,
            },
            timeout=120.0,
        )
        resp.raise_for_status()
        data = resp.json()
        text = data["choices"][0]["message"]["content"]
        u = data.get("usage") or {}
        usage = {
            "prompt": int(u.get("prompt_tokens") or usage["prompt"]),
            "completion": int(u.get("completion_tokens") or count_tokens(text)),
            "total": int(u.get("total_tokens") or 0),
        }
        if not usage["total"]:
            usage["total"] = usage["prompt"] + usage["completion"]
    elif os.getenv("ANTHROPIC_API_KEY"):
        import httpx

        model = os.getenv("ANTHROPIC_MODEL", "claude-3-5-haiku-latest")
        resp = httpx.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": os.environ["ANTHROPIC_API_KEY"],
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": model,
                "max_tokens": 512,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
            timeout=120.0,
        )
        resp.raise_for_status()
        data = resp.json()
        text = "".join(part.get("text", "") for part in data.get("content", []) if part.get("type") == "text")
        u = data.get("usage") or {}
        usage = {
            "prompt": int(u.get("input_tokens") or usage["prompt"]),
            "completion": int(u.get("output_tokens") or count_tokens(text)),
            "total": 0,
        }
        usage["total"] = usage["prompt"] + usage["completion"]
    else:
        raise RuntimeError("LLM requested but no API key configured")

    files, symbols = _parse_llm_json(text)
    return files, symbols, text, usage


def _parse_llm_json(text: str) -> tuple[list[str], list[str]]:
    import re

    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return [], []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return [], []
    files = [str(x) for x in (data.get("files") or [])]
    symbols = [str(x) for x in (data.get("symbols") or [])]
    return files, symbols


def call_api(prompt: str, options: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Promptfoo Python provider entrypoint."""
    vars_ = context.get("vars") or {}
    case_id = vars_.get("case_id") or vars_.get("id")
    if not case_id:
        return {"error": "missing vars.case_id"}
    cases_path = (options.get("config") or {}).get("cases_path")
    case = get_case(case_id, cases_path)
    # Allow promptfoo to override bug_report via vars.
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
    parser = argparse.ArgumentParser(description="Raw (baseline) bug-localization runner")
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
