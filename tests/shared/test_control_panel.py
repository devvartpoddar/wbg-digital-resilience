"""The one control panel file: each setting once, every setting read in the code written, and
every description says what the setting does now."""
import csv
import os
import re


CONFIG = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "inputs", "config")
SRC = os.path.join(os.path.dirname(CONFIG), "..", "src", "wbg_portfolio")


def source_paths():
    """Every source file of the package, in every folder."""
    found = sorted(os.path.join(d, f) for d, _, files in os.walk(SRC) for f in files if f.endswith(".py"))
    assert len(found) > 40, "the walk found too few source files to mean anything"
    return found


def shipped():
    with open(os.path.join(CONFIG, "control_panel.csv"), newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_there_is_one_panel_file_and_each_setting_is_written_once():
    assert sorted(f for f in os.listdir(CONFIG) if f.startswith("control_panel")) == ["control_panel.csv"]
    names = [r["setting"] for r in shipped()]
    assert len(names) == len(set(names))
    assert all(r["value"].strip() != "" and r["what_it_does"].strip() for r in shipped())


def test_every_setting_the_code_reads_is_written():
    written = {r["setting"] for r in shipped()}
    read, _ = read_in_code()
    assert len(read) > 100, "the pattern found too few settings to mean anything"
    assert set(read) <= written, sorted(set(read) - written)


def test_no_description_speaks_of_a_before_and_after():
    bad = re.compile(r"\bv2\b|\bnew\b|\bold\b|retired|when on|as before", re.I)
    for r in shipped():
        assert not bad.search(r["what_it_does"]), r["setting"]


def test_a_setting_the_code_needs_is_read_loudly_with_no_hidden_default():
    """control_panel.require everywhere; control_panel.get only for an optional override (feedback's
    asset_feedback.<k>). No file is exempt."""
    for path in source_paths():
        name = os.path.basename(path)
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        assert not re.search(r"panel\.get\([^)]*,", text), name           # no default given
        if name != "feedback.py":
            assert "control_panel.get(" not in text or name == "control_panel.py", name


KEY = r"([a-z_]+\.[a-z0-9_.]+)"
READ = re.compile(r"""control_panel\.(require|flag|get|sql_value)\(\s*["']""" + KEY + "[\"']")
EITHER = re.compile(r"""control_panel\.(require|flag)\(\s*["']""" + KEY + r"""["'] if [^)]*? else ["']""" + KEY + "[\"']")
NUMBER = re.compile(r"""(?:int|float)\(control_panel\.require\(\s*["']""" + KEY + "[\"']")
SQL_READ = re.compile(r"\{\{panel:" + KEY + r"\}\}")
VIEWS = os.path.join(os.path.dirname(CONFIG), "..", "sql", "views")


def read_in_code():
    """{setting: how it is read} for every setting a source file or a view file names; the feedback
    rounds read their four lines by prefix (decide/feedback.py) and read.grades through grades()."""
    out = {f"feedback.{k}": "require" for k in ("batch", "min_yield", "max_rounds", "negative_weight")}
    out.update({"asset_feedback.max_rounds": "get", "read.grades": "require"})
    numbers = set()
    for path in source_paths():
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        found = READ.findall(text) + [(how, k) for how, a, b in EITHER.findall(text) for k in (a, b)]
        for how, key in found:
            out[key] = "flag" if how == "flag" else out.get(key, how)
        numbers |= set(NUMBER.findall(text))
    for name in os.listdir(VIEWS):
        with open(os.path.join(VIEWS, name), encoding="utf-8") as fh:
            for key in SQL_READ.findall(fh.read()):
                out.setdefault(key, "sql_value")
    return out, numbers


def test_every_line_of_the_sheet_is_read_by_the_code():
    read, _ = read_in_code()
    assert {r["setting"] for r in shipped()} <= set(read), sorted({r["setting"] for r in shipped()} - set(read))


def test_the_live_sheet_unpinned_holds_every_setting_the_code_needs_and_each_parses(monkeypatch):
    """The suite reads the sheet with a few starting values pinned (tests/conftest.py); this reads the
    live file as a run would."""
    from wbg_portfolio.shared import control_panel
    monkeypatch.setattr(control_panel, "PATH", os.path.join(CONFIG, "control_panel.csv"))
    read, numbers = read_in_code()
    for key, how in sorted(read.items()):
        if how == "get":
            continue                                            # an optional override
        getattr(control_panel, "flag" if how == "flag" else "require")(key)
        if how == "sql_value":
            control_panel.sql_value(key)
    for key in numbers:
        assert isinstance(control_panel.require(key), (int, float)), key
    assert control_panel.grades() == (2, 3)


def test_a_missing_line_stops_the_run_with_its_name(tmp_path, monkeypatch):
    from wbg_portfolio.shared import control_panel
    path = tmp_path / "control_panel.csv"
    path.write_text("setting,value,stage,what_it_does\nfirst.model,m,classify,x\n", encoding="utf-8")
    monkeypatch.setattr(control_panel, "PATH", str(path))
    assert control_panel.require("first.model") == "m"
    import pytest
    with pytest.raises(SystemExit, match="embed.model is not set"):
        control_panel.require("embed.model")


def test_every_file_a_line_names_exists_and_names_its_setting():
    """The stage column's files are the ones that read the setting (or, for the web pages and the
    evaluation, name it to look its value up): a file that moved or never read it is a stale pointer.
    The feedback lines are read by prefix (decide/feedback.py)."""
    root = os.path.abspath(os.path.join(CONFIG, "..", ".."))
    for r in shipped():
        for name in re.findall(r"[\w/.\-]+\.(?:py|sql)", r["stage"]):
            path = os.path.join(root, name)
            assert os.path.isfile(path), f"{r['setting']}: {name} does not exist"
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            named = re.search(r"""["']""" + re.escape(r["setting"]) + r"""["']|\{\{panel:""" + re.escape(r["setting"]) + r"\}\}", text)
            by_prefix = "feedback." in r["setting"] and name.endswith("feedback.py")
            assert named or by_prefix, f"{r['setting']}: {name} does not read it"
