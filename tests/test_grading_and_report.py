from pathlib import Path

from graders.hit_rate import file_symbol_hit_rate
from harness.common import RESULT_DIR, get_case
from harness.diet_runner import run_case as run_diet
from harness.raw_runner import run_case as run_raw
from scripts.report import render


def test_hit_rate_grader_from_output():
    output = (
        "MODE=raw\n"
        "FILES=src/click/utils.py\n"
        "SYMBOLS=_make_default_short_help\n"
        "TOKENS_TOTAL=123\n"
    )
    result = file_symbol_hit_rate(
        output,
        {
            "vars": {
                "expected_files": ["src/click/utils.py"],
                "expected_symbols": ["_make_default_short_help"],
            }
        },
    )
    assert result["pass"] is True
    assert result["namedScores"]["file_recall"] == 1.0
    assert result["namedScores"]["symbol_recall"] == 1.0


def test_report_renders_savings_table(tmp_path: Path):
    case = get_case("case-01")
    run_raw(case, use_llm=False)
    run_diet(case, use_llm=False)
    text = render(RESULT_DIR)
    assert "Token-Diet Review Harness Report" in text
    assert "case-01" in text
    assert "Savings" in text
    assert "%" in text
