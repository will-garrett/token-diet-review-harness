from harness.common import get_case
from harness.diet_runner import run_case as run_diet
from harness.raw_runner import run_case as run_raw


def test_raw_vs_diet_case_01_token_savings_and_accuracy():
    case = get_case("case-01")
    raw = run_raw(case, use_llm=False)
    diet = run_diet(case, use_llm=False)

    assert raw.mode == "raw"
    assert diet.mode == "diet"
    assert raw.tokens_total > 0
    assert diet.tokens_compressed > 0

    # Diet should use substantially fewer tokens than raw full-file reads.
    savings = (raw.tokens_total - diet.tokens_compressed) / raw.tokens_total
    assert savings >= 0.50, f"expected >=50% savings, got {savings:.2%} raw={raw.tokens_total} diet={diet.tokens_compressed}"

    assert "src/click/utils.py" in raw.predicted_files or raw.file_recall >= 1.0
    assert "src/click/utils.py" in diet.predicted_files or diet.file_recall >= 1.0
    assert raw.bugs_caught or raw.file_recall >= 1.0
    assert diet.bugs_caught or diet.file_recall >= 1.0
    assert raw.trace_path
    assert diet.trace_path


def test_raw_vs_diet_case_02_localizes_core():
    case = get_case("case-02")
    raw = run_raw(case, use_llm=False)
    diet = run_diet(case, use_llm=False)
    assert raw.file_recall >= 1.0
    assert diet.file_recall >= 1.0
    assert any("get_help_option" in s or "get_params" in s for s in raw.predicted_symbols) or raw.symbol_recall >= 0.5
    assert any("get_help_option" in s or "get_params" in s for s in diet.predicted_symbols) or diet.symbol_recall >= 0.5
    savings = (raw.tokens_total - diet.tokens_compressed) / max(raw.tokens_total, 1)
    assert savings >= 0.50
