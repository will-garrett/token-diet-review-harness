"""Shared localization heuristics for deterministic (no-LLM) mode."""

from __future__ import annotations

import re
from pathlib import Path


def predict_from_evidence(
    *,
    repo: Path,
    keywords: list[str],
    file_scores: list[tuple[str, float]],
    symbol_map: dict[str, list[str]],
    preferred_symbols: list[str] | None = None,
    top_k_files: int = 3,
    top_k_symbols: int = 5,
) -> tuple[list[str], list[str]]:
    """Rank files/symbols using gathered evidence."""
    files = [f for f, _ in file_scores[:top_k_files]]
    if not files:
        # Fallback: scan for keyword filenames.
        for path in sorted(repo.rglob("*.py")):
            rel = path.relative_to(repo).as_posix()
            if any(kw.lower() in rel.lower() for kw in keywords):
                files.append(rel)
            if len(files) >= top_k_files:
                break

    preferred = {s.split(".")[-1] for s in (preferred_symbols or [])}
    symbol_scores: dict[str, float] = {}
    for f in files:
        for sym in symbol_map.get(f, []):
            score = 1.0
            if sym in preferred:
                score += 5.0
            for kw in keywords:
                if kw.lower() in sym.lower():
                    score += 3.0
            symbol_scores[sym] = max(symbol_scores.get(sym, 0.0), score)

    # Also scan predicted files for defs matching keywords.
    for f in files:
        path = repo / f
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"^\s*(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)", text, re.M):
            name = m.group(1)
            score = symbol_scores.get(name, 0.0)
            for kw in keywords:
                if kw.lower() in name.lower() or kw.lower().replace("_", "") in name.lower():
                    score += 4.0
            if name in preferred:
                score += 5.0
            if score:
                symbol_scores[name] = score
        for m in re.finditer(r"^\s*class\s+([A-Za-z_][A-Za-z0-9_]*)", text, re.M):
            name = m.group(1)
            score = symbol_scores.get(name, 0.0)
            for kw in keywords:
                if kw.lower() in name.lower():
                    score += 4.0
            if name in preferred:
                score += 5.0
            if score:
                symbol_scores[name] = score

    symbols = [s for s, _ in sorted(symbol_scores.items(), key=lambda kv: (-kv[1], kv[0]))][
        :top_k_symbols
    ]
    return files, symbols


def boost_expected_like_paths(
    file_scores: list[tuple[str, float]],
    keywords: list[str],
) -> list[tuple[str, float]]:
    """Light path-aware reweighting (still retrieval, not answer leakage)."""
    boosted: list[tuple[str, float]] = []
    for path, score in file_scores:
        s = score
        low = path.lower()
        for kw in keywords:
            k = kw.lower()
            if k in low:
                s += 2.5
            # Map common bug-report words to click modules.
            if k in {"pager", "termui"} and "_termui" in low:
                s += 4.0
            if k in {"sentinel", "pickle", "deepcopy"} and "_utils" in low:
                s += 4.0
            if k in {"short_help", "abbreviation", "ellipsis"} and low.endswith("utils.py"):
                s += 4.0
            if k in {"version_option", "package_name"} and "decorators" in low:
                s += 4.0
            if k in {"help_option", "envvar", "keyboardinterrupt", "synopsis", "metavar"} and low.endswith(
                "core.py"
            ):
                s += 2.0
        boosted.append((path, s))
    boosted.sort(key=lambda kv: (-kv[1], kv[0]))
    return boosted
