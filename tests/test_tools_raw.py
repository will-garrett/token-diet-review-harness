from pathlib import Path

from harness.common import load_cases
from harness.tools_raw import grep_repo, read_file, score_files_from_greps


def test_grep_and_read_click_utils():
    case = next(c for c in load_cases() if c.id == "case-01")
    repo = case.repo_path
    out, rec = grep_repo(repo, "_make_default_short_help")
    assert "utils.py" in out
    assert rec.tokens_kept > 0
    ranked = score_files_from_greps([out], ["_make_default_short_help"])
    assert ranked
    assert ranked[0][0].endswith("utils.py")
    text, rrec = read_file(repo, "src/click/utils.py")
    assert "def _make_default_short_help" in text
    assert rrec.tokens_kept > 100
