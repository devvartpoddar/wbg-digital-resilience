"""Bringing the store up to date (corpus_update.py, prepare/state.py): what is fetched, what is rebuilt,
what is left alone. The stage files are faked; invented cohort and tables throughout."""
import os
import pytest

from wbg_portfolio import corpus_update, stage_processes
from wbg_portfolio.prepare import state
from wbg_portfolio.shared import selection
from wbg_portfolio.shared.paths import where, write_fetch_status

from fixtures import write_table


COHORT = [
    {"project_id": "P000001", "country_code": "AA", "region": "Western and Central Africa",
     "approval_fy": "2024", "practice": "", "included": "true", "exclusion_reason": "",
     "cohort_version": "x"},
    {"project_id": "P000002", "country_code": "BB", "region": "South Asia",
     "approval_fy": "2022", "practice": "", "included": "true", "exclusion_reason": "",
     "cohort_version": "x"},
    {"project_id": "P000003", "country_code": "", "region": "", "approval_fy": "",
     "practice": "", "included": "true", "exclusion_reason": "", "cohort_version": "x"},
    {"project_id": "P000004", "country_code": "AA", "region": "Western and Central Africa",
     "approval_fy": "2024", "practice": "", "included": "false",
     "exclusion_reason": "no_documents_disclosed", "cohort_version": "x"},
]


@pytest.fixture
def cohort(tmp_path):
    path = str(tmp_path / "cohort.csv")
    write_table(path, COHORT)
    return path



@pytest.fixture
def store(tmp_path, cohort):
    data = str(tmp_path / "data")
    write_table(os.path.join(data, "raw", "documents.csv"), [
        {"doc_id": "D1", "project_ids": "P000001", "doc_kind": "pad",
         "disclosure_date": "2023-01-01"},
        {"doc_id": "D2", "project_ids": "P000001|P000002", "doc_kind": "restructuring",
         "disclosure_date": "2025-01-01"}])
    write_table(os.path.join(data, "appraisal", "components.csv"), [
        {"project_ids": "P000001", "doc_id": "D1", "doc_kind": "pad",
         "disclosure_date": "2023-01-01", "source": "datasheet", "level": "component",
         "number": "1", "name": "Rural radio masts", "cost_usd_m": "10.00", "action": "",
         "page": "5"},
        {"project_ids": "P000001", "doc_id": "D2", "doc_kind": "restructuring",
         "disclosure_date": "2025-01-01", "source": "restructuring", "level": "component",
         "number": "1", "name": "Rural radio masts", "cost_usd_m": "12.00", "action": "",
         "page": "3"}])
    pk = {"package_id": "", "project_id": "P000001", "borrower_ref": "", "status": "",
          "planned_date": "", "estimated_amount": "", "plan_disclosure_date": "2026-01-01",
          "description_clean": "x", "category": "goods", "method": "RFB"}
    write_table(os.path.join(data, "procurement", "packages.csv"), [
        dict(pk, package_id="a", status="Pending Implementation", planned_date="2030-01-01",
             estimated_amount="100.00"),
        dict(pk, package_id="b", status="Pending", planned_date="2020-01-01",
             estimated_amount="50.00"),
        dict(pk, package_id="c", status="Signed", planned_date="2021-01-01")])
    os.makedirs(os.path.join(data, "raw", "projects"))
    with open(os.path.join(data, "raw", "projects", "P000001.json"), "w") as fh:
        fh.write("{}\n")
    write_table(os.path.join(data, "projects", "projects.csv"), [
        {"project_id": "P000001", "project_name": "Radio masts", "status": "Active",
         "closing_date": "2028-06-30", "practice": "Digital Development",
         "practice_code": "DDT", "managing_unit": "Digital Dev - West (IDD02)",
         "unit_code": "IDD02", "region": "", "country_code": "", "approval_fy": ""},
        {"project_id": "P000003", "project_name": "Roads", "status": "Active",
         "closing_date": "", "practice": "Transport", "practice_code": "TRA",
         "managing_unit": "", "unit_code": "", "region": "South Asia",
         "country_code": "CC", "approval_fy": "2023"}])
    write_table(os.path.join(data, "procurement", "packages_raw.csv"), [
        {"package_version_id": "R1:00000", "project_id": "P000001"}])
    write_table(os.path.join(data, "procurement", "notices.csv"), [
        {"notice_id": "N1", "project_id": "P000001", "publication_date": "2026-01-01",
         "deadline_date": "2030-02-01", "notice_type": "x", "borrower_ref": "",
         "description_clean": "x", "category": "goods", "method": "RFB",
         "package_id": "a", "package_link": "reference"}])
    write_table(os.path.join(data, "procurement", "awards.csv"), [
        {"contract_id": "C1", "project_id": "P000001", "signed_date": "2025-06-01",
         "total_amount": "75.50"}])
    return data



KINDS = {"fetch/documents.py": "appraisal", "fetch/procurement.py": "procurement", "fetch/projects.py": "projects"}


def _fetch_says_all_fetched(script, args, data):
    """What the real fetches always leave: the status file naming the projects they read."""
    if script in KINDS:
        write_fetch_status(data, KINDS[script], args[1].split(","), [])


def test_prepare_fetches_only_what_is_new_and_skips_what_did_not_change(
        store, cohort, monkeypatch):
    calls = []
    outputs = {script: outs for _, script, _, _, outs in state.TABLE_BUILDS}

    def run(script, *a, data, tail=0):
        calls.append((script, a))
        _fetch_says_all_fetched(script, a, data)
        for spec in outputs.get(script, []):          # a stage writes its outputs
            path = where(data, *spec)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if not os.path.exists(path):
                open(path, "w").close()
    monkeypatch.setattr(stage_processes, "run_file", run)
    sel = selection.select(project="P000001", path=cohort)
    corpus_update.bring_up_to_date(sel, data=store)
    # The store already holds P000001's documents and packages: only the
    # project record is fetched again (once a day: status and closing dates move).
    assert [s for s, _ in calls if s.startswith("fetch")] == ["fetch/projects.py"]
    assert {s for s, _ in calls} >= {"prepare/paragraphs.py", "prepare/components.py"}
    calls.clear()
    corpus_update.bring_up_to_date(sel, data=store)
    assert calls == [], "nothing changed, nothing reruns"
    calls.clear()
    os.remove(where(store, "appraisal", "components.csv"))
    corpus_update.bring_up_to_date(sel, data=store)
    assert "prepare/components.py" in [s for s, _ in calls], "a missing output is rebuilt"
    calls.clear()
    corpus_update.bring_up_to_date(selection.select(project="P000002", path=cohort), data=store)
    assert ("fetch/procurement.py", ("--projects", "P000002")) in calls



def test_a_project_whose_fetch_failed_is_tried_again(store, cohort, monkeypatch, capsys):
    """Tried again on the next day's run (or at once with --update), not at every restart the
    same day: a restart does not go back to the interface for it and rewrite the fetched tables."""
    import json
    calls = []

    def fake_run(script, *a, data, tail=0):
        calls.append(script)
        if script != "fetch/procurement.py":
            _fetch_says_all_fetched(script, a, data)
        if script == "fetch/procurement.py":
            path = os.path.join(data, "reports", "fetch_status", "procurement.json")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                json.dump({"ok": [], "failed": ["P000002"]}, fh)
    monkeypatch.setattr(stage_processes, "run_file", fake_run)
    sel = selection.select(project="P000002", path=cohort)
    corpus_update.bring_up_to_date(sel, data=store)
    assert "P000002" in capsys.readouterr().out          # named as not fully fetched
    calls.clear()
    corpus_update.bring_up_to_date(sel, data=store)
    assert "fetch/procurement.py" not in calls, "not again the same day"
    assert "tried again tomorrow" in capsys.readouterr().out
    corpus_update.bring_up_to_date(sel, data=store, update=True)
    assert "fetch/procurement.py" in calls, "--update tries it now"
    # the next day
    record = state.load(store)
    record["failed"]["procurement"]["P000002"] = "2000-01-01"
    state.save(store, record)
    calls.clear()
    corpus_update.bring_up_to_date(sel, data=store)
    assert "fetch/procurement.py" in calls
    assert "fetch/documents.py" not in calls, "the appraisal fetch succeeded and is not repeated"


def test_a_stage_is_stale_by_one_rule_for_the_run_and_the_status(tmp_path):
    fp, out = "f1", {"a": 1}
    assert not state.is_stale({"in": fp, "out": out}, fp, out)
    assert state.is_stale(None, fp, out) and state.is_stale({"in": "f0", "out": out}, fp, out)
    assert state.is_stale({"in": fp, "out": out}, fp, None) and state.is_stale({"in": fp, "out": {"a": 2}}, fp, out)
    # a record from before outputs were kept: only its inputs are compared, and it does not crash
    assert not state.is_stale(fp, fp, out) and not state.is_stale({"in": fp, "out": None}, fp, out)


def test_the_fingerprint_recorded_is_the_one_taken_before_the_stage_ran(tmp_path, monkeypatch):
    before = state.fingerprint(str(tmp_path), *state.TABLE_BUILDS[0][2:4])
    seen = iter(["before"] + ["after"] * 20)
    monkeypatch.setattr(state, "fingerprint", lambda *a: next(seen))
    monkeypatch.setattr(state, "TABLE_BUILDS", state.TABLE_BUILDS[:1])
    monkeypatch.setattr(stage_processes, "run_file", lambda *a, **k: 0)
    record = {}
    corpus_update._rebuild(record, str(tmp_path), [])
    assert before is not None and record["stages"][state.TABLE_BUILDS[0][0]]["in"] == "before"
