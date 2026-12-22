# Token-Diet Review Harness Report

| Case | Verified | Raw tokens | Diet tokens | Savings | Raw cost | Diet cost | Raw latency | Diet latency | Raw caught | Diet caught | File recall (R/D) | Symbol recall (R/D) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|
| case-01 | yes | 34222 | 3570 | 89.6% | $0.00513 | $0.00055 | 98ms | 1737ms | yes | yes | 1.00/1.00 | 1.00/1.00 |
| case-02 | yes | 64390 | 5024 | 92.2% | $0.00966 | $0.00077 | 347ms | 155ms | yes | yes | 1.00/1.00 | 1.00/1.00 |
| case-03 | no | — | — | — | — | — | — | — | — | — | missing | missing |
| case-04 | no | — | — | — | — | — | — | — | — | — | missing | missing |
| case-05 | no | — | — | — | — | — | — | — | — | — | missing | missing |
| case-06 | no | — | — | — | — | — | — | — | — | — | missing | missing |
| case-07 | no | — | — | — | — | — | — | — | — | — | missing | missing |
| case-08 | no | — | — | — | — | — | — | — | — | — | missing | missing |
| case-09 | no | — | — | — | — | — | — | — | — | — | missing | missing |
| case-10 | no | — | — | — | — | — | — | — | — | — | missing | missing |

## Summary

- Compared cases: **2**
- Average token savings (raw → diet): **90.9%**
- Bugs caught raw/diet: **2/2**
- Diet tokens use compressed tool-context totals (`tokens_compressed`); raw uses full grep+file-read context.
- Live Langfuse: set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_BASE_URL` (or `LANGFUSE_HOST`). Otherwise traces are JSONL under `artifacts/langfuse_traces/`.
- Token savings are within the **60–80%** demo target band (or better).
