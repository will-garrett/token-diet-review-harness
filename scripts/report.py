#!/usr/bin/env python3
"""Render side-by-side Markdown/terminal comparison of raw vs diet runs."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.common import RESULT_DIR, load_cases  # noqa: E402


def _load_results(results_dir: Path) -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    if not results_dir.exists():
        return out
    for path in sorted(results_dir.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        out[(data["mode"], data["case_id"])] = data
    return out


def _pct(n: float) -> str:
    return f"{n:.1f}%"


def _savings(raw_tokens: int, diet_tokens: int) -> float:
    if raw_tokens <= 0:
        return 0.0
    return 100.0 * (raw_tokens - diet_tokens) / raw_tokens


def render(results_dir: Path, cases_path: Path | None = None) -> str:
    cases = load_cases(cases_path)
    results = _load_results(results_dir)
    lines: list[str] = []
    lines.append("# Token-Diet Review Harness Report")
    lines.append("")
    lines.append(
        "| Case | Verified | Raw tokens | Diet tokens | Savings | Raw cost | Diet cost | "
        "Raw latency | Diet latency | Raw caught | Diet caught | File recall (R/D) | Symbol recall (R/D) |"
    )
    lines.append(
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|"
    )

    savings_vals: list[float] = []
    raw_caught = diet_caught = 0
    compared = 0

    for case in cases:
        raw = results.get(("raw", case.id))
        diet = results.get(("diet", case.id))
        if not raw or not diet:
            ver = "yes" if case.verified else "no"
            lines.append(
                f"| {case.id} | {ver} | — | — | — | — | — | — | — | — | — | missing | missing |"
            )
            continue
        compared += 1
        raw_tok = int(raw["tokens_total"])
        # Prefer compressed diet total for the headline comparison.
        diet_tok = int(diet.get("tokens_compressed") or diet["tokens_total"])
        sav = _savings(raw_tok, diet_tok)
        savings_vals.append(sav)
        if raw.get("bugs_caught"):
            raw_caught += 1
        if diet.get("bugs_caught"):
            diet_caught += 1
        lines.append(
            "| {id} | {ver} | {rt} | {dt} | {sav} | ${rc:.5f} | ${dc:.5f} | {rl:.0f}ms | {dl:.0f}ms | {rcatch} | {dcatch} | {fr} | {sr} |".format(
                id=case.id,
                ver="yes" if case.verified else "no",
                rt=raw_tok,
                dt=diet_tok,
                sav=_pct(sav),
                rc=float(raw.get("cost_usd") or 0),
                dc=float(diet.get("cost_usd") or 0),
                rl=float(raw.get("latency_ms") or 0),
                dl=float(diet.get("latency_ms") or 0),
                rcatch="yes" if raw.get("bugs_caught") else "no",
                dcatch="yes" if diet.get("bugs_caught") else "no",
                fr=f"{raw.get('file_recall', 0):.2f}/{diet.get('file_recall', 0):.2f}",
                sr=f"{raw.get('symbol_recall', 0):.2f}/{diet.get('symbol_recall', 0):.2f}",
            )
        )

    lines.append("")
    if savings_vals:
        avg = sum(savings_vals) / len(savings_vals)
        lines.append("## Summary")
        lines.append("")
        lines.append(f"- Compared cases: **{compared}**")
        lines.append(f"- Average token savings (raw → diet): **{_pct(avg)}**")
        lines.append(f"- Bugs caught raw/diet: **{raw_caught}/{diet_caught}**")
        lines.append(
            "- Diet tokens use compressed tool-context totals (`tokens_compressed`); "
            "raw uses full grep+file-read context."
        )
        lines.append(
            "- Live Langfuse: set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and "
            "`LANGFUSE_BASE_URL` (or `LANGFUSE_HOST`). Otherwise traces are JSONL under "
            "`artifacts/langfuse_traces/`."
        )
        if avg < 60:
            lines.append(
                f"- Note: average savings {_pct(avg)} is below the 60–80% demo target; "
                "re-run `make demo` after graph warm-up or inspect per-case tool payloads."
            )
        else:
            lines.append("- Token savings are within the **60–80%** demo target band (or better).")
    else:
        lines.append("No paired raw/diet results found. Run `make demo` first.")

    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare raw vs diet harness results")
    parser.add_argument("--results", default=str(RESULT_DIR))
    parser.add_argument("--cases", default=str(ROOT / "benchmark" / "cases.yaml"))
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    text = render(Path(args.results), Path(args.cases))
    print(text)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
