"""The one control panel file: each setting once, every setting read in the code written, and
every description says what the setting does now."""
import csv
import os
import re


CONFIG = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "inputs", "config")
SRC = os.path.join(os.path.dirname(CONFIG), "..", "src", "wbg_portfolio")


def sources():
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
    read = set()
    for path in sources():
        with open(path, encoding="utf-8") as fh:
            read |= set(re.findall(r"""(?:panel\.(?:get|require)|setting)\(\s*["']([a-z_]+\.[a-z_.]+)["']""",
                                   fh.read()))
    assert read, "the pattern found no setting"
    assert read <= written, sorted(read - written)


def test_no_description_speaks_of_a_before_and_after():
    bad = re.compile(r"\bv2\b|\bnew\b|\bold\b|retired|when on|as before", re.I)
    for r in shipped():
        assert not bad.search(r["what_it_does"]), r["setting"]


def test_a_setting_the_code_needs_is_read_loudly_with_no_hidden_default():
    """control_panel.require everywhere; control_panel.get only for an optional override (feedback's asset_feedback.<k>).
    The posterior layer's own reads are left as they are: the layer is off and untouched."""
    left = {"posterior.py", "fits.py"}
    for path in sources():
        name = os.path.basename(path)
        if name not in left:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            assert not re.search(r"panel\.get\([^)]*,", text), name           # no default given
            if name != "feedback.py":
                assert "control_panel.get(" not in text or name == "control_panel.py", name
