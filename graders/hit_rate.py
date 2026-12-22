"""File/symbol precision-recall grader for promptfoo and unit tests."""

from __future__ import annotations

import re
from typing import Any


def _parse_output_lists(output: str) -> tuple[list[str], list[str]]:
    files: list[str] = []
    symbols: list[str] = []
    for line in output.splitlines():
        if line.startswith("FILES="):
            raw = line.split("=", 1)[1].strip()
            if raw and raw != "(none)":
                files = [x.strip() for x in raw.split(",") if x.strip()]
        if line.startswith("SYMBOLS="):
            raw = line.split("=", 1)[1].strip()
            if raw and raw != "(none)":
                symbols = [x.strip() for x in raw.split(",") if x.strip()]
    return files, symbols


def _norm_file(path: str) -> str:
    return path.replace("\\", "/").lstrip("./")


def _norm_sym(name: str) -> str:
    return name.split(".")[-1].split("::")[-1]


def _as_list(value: Any) -> list[str]:
    """Normalize promptfoo vars that may be list, CSV string, or scalar."""
    if value is None:
        return []
    if isinstance(value, list):
        # Guard against a single string accidentally treated as a char list elsewhere.
        return [str(x).strip() for x in value if str(x).strip()]
    if isinstance(value, str):
        if not value.strip() or value.strip() == "(none)":
            return []
        return [part.strip() for part in value.split(",") if part.strip()]
    return [str(value)]


def _ctx_get(context: Any, key: str, default: Any = None) -> Any:
    if context is None:
        return default
    if isinstance(context, dict):
        return context.get(key, default)
    return getattr(context, key, default)


def file_symbol_hit_rate(output: str, context: Any) -> dict[str, Any]:
    """Promptfoo python assertion entrypoint."""
    vars_ = _ctx_get(context, "vars") or {}
    if not isinstance(vars_, dict):
        vars_ = dict(vars_) if vars_ else {}
    provider_response = _ctx_get(context, "providerResponse") or {}
    if not isinstance(provider_response, dict):
        provider_response = {
            "metadata": getattr(provider_response, "metadata", None) or {},
        }
    meta = provider_response.get("metadata") or {}
    if not isinstance(meta, dict):
        meta = {}

    got_files = [_norm_file(x) for x in _as_list(meta.get("predicted_files"))]
    got_syms = [_norm_sym(x) for x in _as_list(meta.get("predicted_symbols"))]
    if not got_files and not got_syms:
        parsed_files, parsed_syms = _parse_output_lists(output)
        got_files = [_norm_file(x) for x in parsed_files]
        got_syms = [_norm_sym(x) for x in parsed_syms]

    # Last-resort substring presence against expected lists.
    exp_files = [_norm_file(x) for x in _as_list(vars_.get("expected_files"))]
    exp_syms = [_norm_sym(x) for x in _as_list(vars_.get("expected_symbols"))]
    if not got_files:
        got_files = [f for f in exp_files if f in output]
    if not got_syms:
        got_syms = [s for s in exp_syms if re.search(rf"\b{re.escape(s)}\b", output)]

    pf, ef = set(got_files), set(exp_files)
    ps, es = set(got_syms), set(exp_syms)
    file_hits = len(pf & ef)
    sym_hits = len(ps & es)
    file_recall = file_hits / len(ef) if ef else 1.0
    symbol_recall = sym_hits / len(es) if es else 1.0
    file_precision = file_hits / len(pf) if pf else 0.0
    symbol_precision = sym_hits / len(ps) if ps else 0.0
    # Combined score weights files higher (primary localization target).
    score = 0.65 * file_recall + 0.35 * symbol_recall
    threshold = float((context.get("test") or {}).get("threshold") or 0.5)
    # promptfoo passes threshold via assert config; default soft threshold:
    passed = score >= 0.5
    return {
        "pass": passed,
        "score": score,
        "reason": (
            f"file_recall={file_recall:.2f} symbol_recall={symbol_recall:.2f} "
            f"file_precision={file_precision:.2f} symbol_precision={symbol_precision:.2f} "
            f"got_files={sorted(pf)} got_symbols={sorted(ps)}"
        ),
        "namedScores": {
            "file_recall": file_recall,
            "symbol_recall": symbol_recall,
            "file_precision": file_precision,
            "symbol_precision": symbol_precision,
            "hit_rate": score,
        },
        "threshold": threshold,
    }


def get_assert(output: str, context: dict[str, Any]) -> dict[str, Any]:
    return file_symbol_hit_rate(output, context)
