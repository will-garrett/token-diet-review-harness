#!/usr/bin/env python3
"""Run raw vs diet on verified cases (or a filter) and write the comparison report."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness.common import load_cases  # noqa: E402
from harness.diet_runner import run_case as run_diet  # noqa: E402
from harness.raw_runner import run_case as run_raw  # noqa: E402
from scripts.report import render  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default=str(ROOT / "benchmark" / "cases.yaml"))
    parser.add_argument(
        "--only-verified",
        action="store_true",
        help="Restrict to cases marked verified: true (vertical slice).",
    )
    parser.add_argument("--case-id", action="append", default=[])
    parser.add_argument("--report-out", default=str(ROOT / "artifacts" / "results" / "REPORT.md"))
    args = parser.parse_args(argv)

    cases = load_cases(args.cases)
    if args.case_id:
        wanted = set(args.case_id)
        cases = [c for c in cases if c.id in wanted]
    elif args.only_verified:
        cases = [c for c in cases if c.verified]

    if not cases:
        print("No cases selected.", file=sys.stderr)
        return 1

    for case in cases:
        print(f"==> raw {case.id}")
        raw = run_raw(case)
        print(f"    tokens={raw.tokens_total} caught={raw.bugs_caught} files={raw.predicted_files}")
        print(f"==> diet {case.id}")
        diet = run_diet(case)
        print(
            f"    tokens={diet.tokens_compressed} (uncompressed={diet.tokens_uncompressed}) "
            f"caught={diet.bugs_caught} files={diet.predicted_files}"
        )

    report = render(ROOT / "artifacts" / "results", Path(args.cases))
    out = Path(args.report_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    print(report)
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
