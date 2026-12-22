from harness.common import (
    count_tokens,
    extract_keywords,
    grade_predictions,
    load_cases,
)


def test_load_ten_cases():
    cases = load_cases()
    assert len(cases) == 10
    verified = [c for c in cases if c.verified]
    assert len(verified) >= 2
    for c in verified:
        assert c.repo_path.exists()
        assert (c.repo_path / "src" / "click").exists()


def test_count_tokens_nonzero():
    assert count_tokens("hello world " * 50) > 10


def test_extract_keywords_prefers_identifiers():
    kws = extract_keywords(
        "Fix _make_default_short_help abbreviation ellipsis truncation",
        extra=["_make_default_short_help"],
    )
    assert "_make_default_short_help" in kws


def test_grade_predictions():
    g = grade_predictions(
        ["src/click/utils.py", "other.py"],
        ["_make_default_short_help", "noise"],
        ["src/click/utils.py"],
        ["_make_default_short_help"],
    )
    assert g["file_recall"] == 1.0
    assert g["symbol_recall"] == 1.0
    assert g["bugs_caught"] is True
