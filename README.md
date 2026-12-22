# Token-Diet Codebase Review Harness

Minimal MVP that runs the **same multi-file bug-localization prompt** twice against a real open-source tree (`pallets/click`, vendored snapshot):

1. **raw** — plain `grep` + full `read_file` tool loop  
2. **diet** — [Code Review Graph](https://github.com/tirth8205/code-review-graph) call-graph / impact slices + [Headroom](https://github.com/headroomlabs-ai/headroom) tool-output compression  

Then grades file/symbol hit rate with [Promptfoo](https://github.com/promptfoo/promptfoo) and emits [Langfuse](https://github.com/langfuse/langfuse)-compatible traces (live SDK when keys are set; otherwise JSONL under `artifacts/langfuse_traces/`).

## 60-second demo

```bash
python3 -m pip install -e ".[dev]"
npm install
make demo          # verified cases case-01 + case-02
make report        # side-by-side tokens / savings / accuracy
```

No paid LLM or Langfuse cloud credentials are required. Deterministic local mode still executes **real** search/file reads vs **real** graph slices + **real** Headroom compression and measures tokens with `tiktoken`.

## Architecture

```
bug case (YAML)
   ├─ raw_runner  → grep / read_file → large context → localize → Langfuse/JSONL
   └─ diet_runner → CRG build/query/impact/traverse → Headroom densify → localize → Langfuse/JSONL
            ↓
     artifacts/results/*.json
            ↓
     scripts/report.py  → before/after table
            ↓
     promptfoo eval     → file/symbol hit-rate assertions
```

| Path | Role |
|------|------|
| `harness/raw_runner.py` | Baseline agent loop + tracing |
| `harness/diet_runner.py` | Graph slices + Headroom + tracing |
| `benchmark/cases.yaml` | 10 historical Click bug-fix cases (2 verified) |
| `benchmark/snapshots/pallets-click/` | Vendored `src/click` @ `6d5bac5c` |
| `promptfooconfig.yaml` | raw vs diet providers + graders |
| `scripts/report.py` | Markdown/terminal comparison table |
| `graders/hit_rate.py` | Precision/recall style hit-rate grader |

## Verified upstream pins & APIs

| Project | Pin | Interface used |
|---------|-----|----------------|
| **code-review-graph** | `code-review-graph==2.4.0.1` | Python: `code_review_graph.tools.build_or_update_graph`, `semantic_search_nodes`, `query_graph`, `get_impact_radius`, `traverse_graph_func`. CLI equivalent: `code-review-graph build\|query\|impact\|search`. Local SQLite graph; **no API key**. |
| **Headroom** | `headroom-ai==0.46.0` | Python: `from headroom import densify` (lossless `mode="agent"`). Env: `HEADROOM_OFFLINE=1`. **No Headroom API key**. |
| **Promptfoo** | `promptfoo@0.119.7` (npm) | `file://harness/*.py` providers exposing `call_api(prompt, options, context)`; python assertion `file://graders/hit_rate.py:file_symbol_hit_rate`. |
| **Langfuse** | `langfuse>=3,<4` | `Langfuse()` + `start_as_current_observation` when `LANGFUSE_PUBLIC_KEY` + `LANGFUSE_SECRET_KEY` (+ `LANGFUSE_BASE_URL` / deprecated `LANGFUSE_HOST`) are set. Otherwise structured JSONL traces in `artifacts/langfuse_traces/`. |

## Benchmark cases

All 10 entries live in `benchmark/cases.yaml`, grounded in real `pallets/click` fix commits. The **verified vertical slice**:

| ID | Bug | Ground truth |
|----|-----|--------------|
| `case-01` | Short-help abbreviation / `vs.` truncation ([PR #3865](https://github.com/pallets/click/pull/3865)) | `src/click/utils.py` · `_make_default_short_help` |
| `case-02` | Parameter named `help` clobbers auto help option ([PR #3678](https://github.com/pallets/click/pull/3678)) | `src/click/core.py` · `get_help_option`, `get_params` |

## LLM + Langfuse wiring

Copy `.env.example` → `.env` (optional):

```bash
# Live LLM (otherwise deterministic local retrieval/localization)
export OPENAI_API_KEY=sk-...
export OPENAI_MODEL=gpt-4o-mini

# Live Langfuse UI traces
export LANGFUSE_PUBLIC_KEY=pk-lf-...
export LANGFUSE_SECRET_KEY=sk-lf-...
export LANGFUSE_BASE_URL=https://cloud.langfuse.com
```

Without Langfuse keys, open a local trace file after a run:

```bash
ls artifacts/langfuse_traces/
python3 -c "import json,glob; p=sorted(glob.glob('artifacts/langfuse_traces/*.jsonl'))[-1]; print(open(p).readline()[:500])"
```

## Commands

```bash
make install       # pip install -e ".[dev]" + npm install
make test          # pytest (runners, compression, graph, grading, report)
make demo          # case-01 + case-02 raw vs diet + report
make demo-all      # all 10 cases
make eval-slice    # npx promptfoo on verified cases
make eval          # promptfoo on all 10
make report        # rebuild comparison table from artifacts/results
```

## Expected demo outcome

On the verified slice, **diet** typically shows **~60–80%+ fewer tokens** than **raw** (full-file reads vs compressed graph slices) with equal or better file/symbol localization on the historical Click fixes. Exact numbers are measured at runtime—see `artifacts/results/REPORT.md` after `make demo`.
