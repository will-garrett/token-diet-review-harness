"""Shared types, token counting, case loading, and tracing helpers."""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

try:
    import tiktoken

    _ENC = tiktoken.get_encoding("cl100k_base")
except Exception:  # pragma: no cover - fallback when tiktoken unavailable
    _ENC = None


ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"
TRACE_DIR = ARTIFACTS / "langfuse_traces"
RESULT_DIR = ARTIFACTS / "results"


@dataclass
class Case:
    id: str
    repo: str
    snapshot: str
    bug_report: str
    expected_files: list[str]
    expected_symbols: list[str]
    keywords: list[str] = field(default_factory=list)
    verified: bool = False
    source_commit: str = ""
    fix_commit: str = ""
    notes: str = ""

    @property
    def repo_path(self) -> Path:
        return (ROOT / self.snapshot).resolve()


@dataclass
class ToolCallRecord:
    name: str
    args: dict[str, Any]
    output_chars: int
    tokens_raw: int
    tokens_kept: int
    latency_ms: float
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class RunResult:
    case_id: str
    mode: str
    predicted_files: list[str]
    predicted_symbols: list[str]
    tokens_prompt: int
    tokens_completion: int
    tokens_total: int
    tokens_uncompressed: int
    tokens_compressed: int
    cost_usd: float
    latency_ms: float
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    graph_meta: dict[str, Any] = field(default_factory=dict)
    trace_id: str = ""
    trace_path: str = ""
    llm_used: bool = False
    output: str = ""
    file_recall: float = 0.0
    symbol_recall: float = 0.0
    file_precision: float = 0.0
    symbol_precision: float = 0.0
    bugs_caught: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def count_tokens(text: str) -> int:
    """Count tokens with tiktoken when available, else ~4 chars/token."""
    if not text:
        return 0
    if _ENC is not None:
        return len(_ENC.encode(text))
    return max(1, len(text) // 4)


def load_cases(path: str | Path | None = None) -> list[Case]:
    cases_path = Path(path) if path else ROOT / "benchmark" / "cases.yaml"
    data = yaml.safe_load(cases_path.read_text(encoding="utf-8"))
    out: list[Case] = []
    for row in data.get("cases", []):
        out.append(
            Case(
                id=row["id"],
                repo=row["repo"],
                snapshot=row["snapshot"],
                bug_report=row["bug_report"],
                expected_files=list(row.get("expected_files") or []),
                expected_symbols=list(row.get("expected_symbols") or []),
                keywords=list(row.get("keywords") or []),
                verified=bool(row.get("verified", False)),
                source_commit=str(row.get("source_commit") or ""),
                fix_commit=str(row.get("fix_commit") or ""),
                notes=str(row.get("notes") or ""),
            )
        )
    return out


def get_case(case_id: str, path: str | Path | None = None) -> Case:
    for case in load_cases(path):
        if case.id == case_id:
            return case
    raise KeyError(f"Unknown case id: {case_id}")


def extract_keywords(bug_report: str, extra: list[str] | None = None) -> list[str]:
    """Pull useful search terms from a bug report."""
    stop = {
        "the",
        "and",
        "for",
        "with",
        "when",
        "that",
        "this",
        "from",
        "into",
        "should",
        "would",
        "could",
        "a",
        "an",
        "of",
        "to",
        "in",
        "on",
        "is",
        "are",
        "be",
        "as",
        "by",
        "or",
        "it",
        "its",
        "if",
        "not",
        "no",
        "bug",
        "fix",
        "issue",
        "error",
        "fails",
        "failed",
        "failing",
        "because",
        "instead",
        "while",
        "using",
        "user",
        "users",
        "click",
        "python",
    }
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", bug_report)
    ranked: list[str] = []
    seen: set[str] = set()
    for w in words:
        low = w.lower()
        if low in stop or low in seen:
            continue
        seen.add(low)
        ranked.append(w)
    for item in extra or []:
        if item and item.lower() not in seen:
            ranked.insert(0, item)
            seen.add(item.lower())
    # Prefer identifiers with underscores / CamelCase first.
    ranked.sort(key=lambda w: (0 if ("_" in w or any(c.isupper() for c in w[1:])) else 1, -len(w)))
    return ranked[:12]


def grade_predictions(
    predicted_files: list[str],
    predicted_symbols: list[str],
    expected_files: list[str],
    expected_symbols: list[str],
) -> dict[str, float | bool]:
    pf = {_norm_path(p) for p in predicted_files}
    ef = {_norm_path(p) for p in expected_files}
    ps = {s.split(".")[-1] for s in predicted_symbols}
    es = {s.split(".")[-1] for s in expected_symbols}

    file_hits = len(pf & ef)
    sym_hits = len(ps & es)
    file_recall = file_hits / len(ef) if ef else 1.0
    symbol_recall = sym_hits / len(es) if es else 1.0
    file_precision = file_hits / len(pf) if pf else 0.0
    symbol_precision = sym_hits / len(ps) if ps else 0.0
    bugs_caught = file_recall >= 1.0 and (symbol_recall >= 0.5 if es else True)
    return {
        "file_recall": file_recall,
        "symbol_recall": symbol_recall,
        "file_precision": file_precision,
        "symbol_precision": symbol_precision,
        "bugs_caught": bugs_caught,
    }


def _norm_path(path: str) -> str:
    p = path.replace("\\", "/").lstrip("./")
    for marker in ("src/click/", "src/", "tests/"):
        idx = p.find(marker)
        if idx >= 0:
            return p[idx:]
    for prefix in (
        "workspace/benchmark/snapshots/pallets-click/",
        "benchmark/snapshots/pallets-click/",
    ):
        if p.startswith(prefix):
            return p[len(prefix) :]
    return p


def estimate_cost_usd(tokens_total: int, model: str | None = None) -> float:
    """Rough USD estimate for telemetry (not billing-accurate)."""
    # Default to cheap mini-model rates when unknown.
    rate_per_1k = 0.00015
    if model and "gpt-4o" in model and "mini" not in model:
        rate_per_1k = 0.005
    return round((tokens_total / 1000.0) * rate_per_1k, 6)


def llm_configured() -> bool:
    return bool(os.getenv("OPENAI_API_KEY") or os.getenv("ANTHROPIC_API_KEY"))


def langfuse_configured() -> bool:
    return bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))


class TraceLogger:
    """Langfuse when configured; otherwise JSONL under artifacts/langfuse_traces/."""

    def __init__(self, mode: str, case_id: str):
        self.mode = mode
        self.case_id = case_id
        self.trace_id = f"{mode}-{case_id}-{uuid.uuid4().hex[:10]}"
        self.events: list[dict[str, Any]] = []
        self.started = time.time()
        self._lf = None
        self._root = None
        TRACE_DIR.mkdir(parents=True, exist_ok=True)
        if langfuse_configured():
            try:
                from langfuse import Langfuse

                self._lf = Langfuse()
                # Prefer modern observation API; fall back gracefully.
                if hasattr(self._lf, "start_as_current_observation"):
                    self._root_cm = self._lf.start_as_current_observation(
                        as_type="agent",
                        name=f"{mode}:{case_id}",
                        metadata={"mode": mode, "case_id": case_id, "trace_id": self.trace_id},
                    )
                    self._root = self._root_cm.__enter__()
                else:  # pragma: no cover - older SDK
                    self._root = None
            except Exception as exc:  # pragma: no cover
                self.events.append({"type": "langfuse_init_error", "error": str(exc)})
                self._lf = None

    def event(self, name: str, **payload: Any) -> None:
        row = {"name": name, "ts": time.time(), **payload}
        self.events.append(row)

    def log_generation(
        self,
        *,
        name: str,
        input_text: str,
        output_text: str,
        model: str,
        usage: dict[str, int],
        cost: float,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self.event(
            "generation",
            generation_name=name,
            model=model,
            usage=usage,
            cost=cost,
            metadata=metadata or {},
            input_chars=len(input_text),
            output_chars=len(output_text),
        )
        if self._lf is None:
            return
        try:
            if hasattr(self._lf, "start_as_current_observation"):
                with self._lf.start_as_current_observation(
                    as_type="generation",
                    name=name,
                    model=model,
                ) as gen:
                    update = {
                        "input": input_text[:4000],
                        "output": output_text[:4000],
                        "usage_details": {
                            "input_tokens": usage.get("prompt", 0),
                            "output_tokens": usage.get("completion", 0),
                            "total_tokens": usage.get("total", 0),
                        },
                        "cost_details": {"total": cost},
                        "metadata": metadata or {},
                    }
                    if hasattr(gen, "update"):
                        gen.update(**update)
        except Exception as exc:  # pragma: no cover
            self.event("langfuse_generation_error", error=str(exc))

    def finish(self, result: RunResult) -> Path:
        payload = {
            "id": self.trace_id,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "name": f"{self.mode}:{self.case_id}",
            "metadata": {
                "mode": self.mode,
                "case_id": self.case_id,
                "llm_used": result.llm_used,
            },
            "latency_ms": result.latency_ms,
            "usage": {
                "prompt_tokens": result.tokens_prompt,
                "completion_tokens": result.tokens_completion,
                "total_tokens": result.tokens_total,
                "uncompressed_tokens": result.tokens_uncompressed,
                "compressed_tokens": result.tokens_compressed,
            },
            "cost": result.cost_usd,
            "output": {
                "predicted_files": result.predicted_files,
                "predicted_symbols": result.predicted_symbols,
                "bugs_caught": result.bugs_caught,
            },
            "events": self.events,
            "tool_calls": result.tool_calls,
            "graph_meta": result.graph_meta,
        }
        path = TRACE_DIR / f"{self.trace_id}.jsonl"
        with path.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
            for ev in self.events:
                fh.write(json.dumps({"type": "event", **ev}, ensure_ascii=False) + "\n")

        if self._lf is not None:
            try:
                if self._root is not None and hasattr(self._root, "update"):
                    self._root.update(
                        output=result.output[:4000],
                        metadata={
                            "tokens_total": result.tokens_total,
                            "tokens_uncompressed": result.tokens_uncompressed,
                            "tokens_compressed": result.tokens_compressed,
                            "predicted_files": result.predicted_files,
                            "predicted_symbols": result.predicted_symbols,
                        },
                    )
                if hasattr(self, "_root_cm") and self._root_cm is not None:
                    self._root_cm.__exit__(None, None, None)
                self._lf.flush()
            except Exception as exc:  # pragma: no cover
                self.event("langfuse_finish_error", error=str(exc))

        result.trace_id = self.trace_id
        result.trace_path = str(path)
        return path


def save_result(result: RunResult) -> Path:
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULT_DIR / f"{result.mode}_{result.case_id}.json"
    path.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
    return path


def format_prediction_output(result: RunResult) -> str:
    files = ", ".join(result.predicted_files) or "(none)"
    symbols = ", ".join(result.predicted_symbols) or "(none)"
    return (
        f"MODE={result.mode}\n"
        f"FILES={files}\n"
        f"SYMBOLS={symbols}\n"
        f"TOKENS_TOTAL={result.tokens_total}\n"
        f"TOKENS_UNCOMPRESSED={result.tokens_uncompressed}\n"
        f"TOKENS_COMPRESSED={result.tokens_compressed}\n"
        f"COST_USD={result.cost_usd}\n"
        f"LATENCY_MS={result.latency_ms:.1f}\n"
        f"TRACE={result.trace_path}\n"
    )
