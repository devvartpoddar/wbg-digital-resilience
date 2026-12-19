"""The data folder's layout."""
import os

from wbg_portfolio.shared import paths


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_where_names_every_home():
    assert paths.where("/d", "procurement", "packages.csv") == "/d/procurement/packages.csv"
    assert paths.where("/d", "pdf", "1.pdf") == "/d/raw/pdf/1.pdf"


def test_the_fetch_report_reads_only_columns_the_fetch_writes():
    """The text-rendition fetch was dropped while its report still read
    `has_markers`, and the box run stopped on it. Every r['...'] the report
    reads must be a column fetch/documents.py writes."""
    import re
    from wbg_portfolio.fetch import documents
    src = open(os.path.join(ROOT, "src", "wbg_portfolio", "fetch", "documents.py"), encoding="utf-8").read()
    report = src[src.index("with open(report"):]
    read = set(re.findall(r"""r\[["'](\w+)["']\]""", report))
    assert read <= set(documents.DOC_COLS), read - set(documents.DOC_COLS)


def test_every_named_place_has_a_caller():
    """A layout name nobody asks for is a folder the code never reads or writes."""
    import re
    src = os.path.join(ROOT, "src", "wbg_portfolio")
    code = ""
    for folder, _, names in os.walk(src):
        for n in names:
            if n.endswith(".py") and n != "paths.py":
                code += open(os.path.join(folder, n), encoding="utf-8").read()
    unused = [n for n in paths.LAYOUT if not re.search(rf"""["']{n}["']""", code)]
    assert not unused, f"layout names with no caller: {unused}"


def test_a_fetch_status_is_written_whole_with_no_part_file_left(tmp_path):
    import json
    from wbg_portfolio.shared import paths
    paths.write_fetch_status(str(tmp_path), "documents", {"P2", "P1"}, {"P3"})
    folder = tmp_path / paths.LAYOUT["fetch_status"]
    assert json.loads((folder / "documents.json").read_text(encoding="utf-8")) == {"ok": ["P1", "P2"], "failed": ["P3"]}
    assert os.listdir(folder) == ["documents.json"]


def test_a_worktree_whose_git_fails_stops_and_a_plain_checkout_returns_itself(tmp_path, monkeypatch):
    import subprocess
    import pytest

    def broken(*a, **k):
        raise subprocess.CalledProcessError(128, "git")
    monkeypatch.setattr(paths.subprocess, "run", broken)
    plain = tmp_path / "plain"
    (plain / ".git").mkdir(parents=True)
    assert paths.main_checkout(str(plain)) == str(plain)
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / ".git").write_text("gitdir: /elsewhere\n")
    with pytest.raises(SystemExit, match="WBG_DATA"):
        paths.main_checkout(str(tree))
