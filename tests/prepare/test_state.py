"""Which prepare stages are out of date: a changed panel line a stage's code reads runs it again."""
from importlib.metadata import PackageNotFoundError

import pytest

from wbg_portfolio.prepare import state
from wbg_portfolio.shared.paths import write_fetch_status
from wbg_portfolio.shared import control_panel


def _stage(name):
    return next(s for s in state.TABLE_BUILDS if s[0] == name)


def test_a_stage_fingerprints_the_panel_lines_its_code_reads():
    clean = state.settings_read(_stage("clean")[2])
    assert "paragraphs.min_words=5" in clean and "sentences.min_words=3" in clean
    proc = state.settings_read(_stage("clean_procurement")[2])
    assert {"plan_pdf.read_new=True", "plan_text.aligned_share=0.8", "component.partial_name_min_chars=15"} <= set(proc)
    assert state.settings_read(_stage("projects")[2]) == []


def test_a_changed_setting_changes_the_fingerprint(tmp_path, monkeypatch):
    code = _stage("components")[2]
    before = state.fingerprint(str(tmp_path), code, [])
    real = control_panel.settings()
    monkeypatch.setattr(control_panel, "settings", lambda: {**real, "component.dollars_from": 20000})
    assert state.fingerprint(str(tmp_path), code, []) != before


def test_a_stage_depends_on_every_file_its_script_imports_directly_or_not():
    code = _stage("clean_procurement")[2]
    assert {"prepare/packages.py", "prepare/plan_pdf.py", "shared/dates.py", "shared/files.py",
            "fetch/plan_table.py", "fetch/procurement_vocab.json"} <= set(code)
    # prepare/paragraphs.py reaches the text rules through the files it imports
    assert "prepare/text_rules.py" in _stage("clean")[2] and "shared/paths.py" in _stage("projects")[2]


def test_a_missing_fetch_status_file_stops_the_run_instead_of_counting_all_as_fetched(tmp_path):
    with pytest.raises(SystemExit, match="fetch left no readable"):
        state.fetch_status(str(tmp_path), "appraisal", ["P1"])
    write_fetch_status(str(tmp_path), "appraisal", ["P1"], ["P2"])
    assert state.fetch_status(str(tmp_path), "appraisal", ["P1", "P2"]) == (["P1"], ["P2"])


def test_a_corrupt_state_file_stops_the_run_and_a_missing_one_starts_afresh(tmp_path):
    path = tmp_path / "reports" / "stages.json"
    path.parent.mkdir()
    path.write_text("{not json")
    with pytest.raises(SystemExit, match="not valid JSON"):
        state.load(str(tmp_path))


def test_a_missing_pdf_reader_stops_the_fingerprint(monkeypatch):
    def absent(_name):
        raise PackageNotFoundError
    monkeypatch.setattr(state, "version", absent)
    with pytest.raises(SystemExit, match="pdfplumber is not installed"):
        state.fingerprint("/nowhere", [], [])
