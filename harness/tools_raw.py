"""Plain search / file-read tools for the baseline (raw) agent."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from harness.common import ToolCallRecord, count_tokens


def list_python_files(repo: Path) -> list[Path]:
    return sorted(p for p in repo.rglob("*.py") if ".code-review-graph" not in p.parts)


def grep_repo(repo: Path, pattern: str, max_hits: int = 80) -> tuple[str, ToolCallRecord]:
    """Ripgrep-like plain search over Python sources."""
    t0 = time.time()
    rx = re.compile(pattern, re.IGNORECASE)
    lines: list[str] = []
    hits = 0
    for path in list_python_files(repo):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = path.relative_to(repo).as_posix()
        for i, line in enumerate(text.splitlines(), 1):
            if rx.search(line):
                lines.append(f"{rel}:{i}:{line[:240]}")
                hits += 1
                if hits >= max_hits:
                    break
        if hits >= max_hits:
            break
    output = "\n".join(lines) if lines else f"(no matches for {pattern!r})"
    tokens = count_tokens(output)
    rec = ToolCallRecord(
        name="grep",
        args={"pattern": pattern, "max_hits": max_hits},
        output_chars=len(output),
        tokens_raw=tokens,
        tokens_kept=tokens,
        latency_ms=(time.time() - t0) * 1000,
        meta={"hits": hits},
    )
    return output, rec


def read_file(repo: Path, rel_path: str, max_chars: int = 120_000) -> tuple[str, ToolCallRecord]:
    """Read a full file (baseline burns tokens deliberately)."""
    t0 = time.time()
    path = (repo / rel_path).resolve()
    if not str(path).startswith(str(repo.resolve())):
        output = f"error: path escapes repo ({rel_path})"
    elif not path.exists():
        output = f"error: missing file {rel_path}"
    else:
        text = path.read_text(encoding="utf-8", errors="replace")
        if len(text) > max_chars:
            text = text[:max_chars] + f"\n...[truncated at {max_chars} chars]"
        output = f"# FILE {rel_path}\n{text}"
    tokens = count_tokens(output)
    rec = ToolCallRecord(
        name="read_file",
        args={"path": rel_path, "max_chars": max_chars},
        output_chars=len(output),
        tokens_raw=tokens,
        tokens_kept=tokens,
        latency_ms=(time.time() - t0) * 1000,
    )
    return output, rec


def extract_symbols_near_hits(grep_output: str, repo: Path) -> dict[str, list[str]]:
    """Map files -> nearby def/class names from grep hit lines."""
    by_file: dict[str, set[str]] = {}
    for line in grep_output.splitlines():
        if ":" not in line or line.startswith("("):
            continue
        parts = line.split(":", 2)
        if len(parts) < 2:
            continue
        rel, lineno_s = parts[0], parts[1]
        try:
            lineno = int(lineno_s)
        except ValueError:
            continue
        path = repo / rel
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="replace").splitlines()
        window = text[max(0, lineno - 40) : min(len(text), lineno + 5)]
        for wline in window:
            m = re.match(r"^\s*(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)", wline)
            if m:
                by_file.setdefault(rel, set()).add(m.group(1))
            m = re.match(r"^\s*class\s+([A-Za-z_][A-Za-z0-9_]*)", wline)
            if m:
                by_file.setdefault(rel, set()).add(m.group(1))
    return {k: sorted(v) for k, v in by_file.items()}


def score_files_from_greps(grep_outputs: list[str], keywords: list[str]) -> list[tuple[str, float]]:
    scores: dict[str, float] = {}
    for output in grep_outputs:
        for line in output.splitlines():
            if ":" not in line or line.startswith("("):
                continue
            rel = line.split(":", 1)[0]
            scores[rel] = scores.get(rel, 0.0) + 1.0
            low = line.lower()
            for kw in keywords:
                k = kw.lower()
                if k in low:
                    scores[rel] += 2.0
                # Exact def/class hits are strong localization evidence.
                if f"def {k}" in low or f"class {k}" in low:
                    scores[rel] += 12.0
                if f"def _{k}" in low:
                    scores[rel] += 8.0
            # Prefer library source over tests for localization demos.
            if rel.startswith("src/"):
                scores[rel] += 1.5
            if "/test" in rel or rel.startswith("tests/"):
                scores[rel] -= 1.5
            # Large catch-all modules get a mild penalty so specific helpers win.
            if rel.endswith("core.py"):
                scores[rel] -= 0.5
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    return ranked
