from harness.common import load_cases
from harness.tools_diet import compress_tool_output, ensure_graph, graph_search


def test_ensure_graph_and_search():
    case = next(c for c in load_cases() if c.id == "case-01")
    meta = ensure_graph(case.repo_path)
    assert "stats" in meta
    out, rec, payload = graph_search(case.repo_path, "_make_default_short_help", limit=5)
    assert rec.tokens_raw > 0
    assert isinstance(payload, dict)
    assert out


def test_compress_tool_output_reduces_large_payload():
    # Large repetitive JSON-ish tool output should shrink under densify/fallback.
    blob = '{"files":[' + ",".join(f'{{"path":"src/click/core.py","n":{i},"note":"{"x" * 80}"}}' for i in range(200)) + "]}"
    compressed, before, after, transforms = compress_tool_output("graph_impact", blob)
    assert before > 500
    assert after < before
    assert compressed
    assert transforms
