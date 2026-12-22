"""The project record fetch (src/wbg_portfolio/fetch/projects.py); the HTTP call is faked."""
import json

import pytest

from wbg_portfolio.fetch import projects


def test_both_forms_make_one_record_with_the_commitment_in_millions():
    v2 = {"id": "P1", "curr_total_commitment": "12.5", "lendinginstr": "IPF"}
    v3 = {"id": "P1", "project_name": "Invented", "curr_total_commitment": "13000000"}
    rec = projects.merge(v2, v3)
    assert rec["curr_total_commitment"] == "13" and rec["commitment_source"] == "v3"
    assert rec["commitment_v2"] == "12.5" and rec["commitment_v3"] == "13"
    assert rec["record_source"] == "v2+v3" and rec["lendinginstr"] == "IPF"


def test_a_v2_only_record_keeps_its_commitment_and_says_so():
    rec = projects.merge({"id": "P1", "curr_total_commitment": "1,2"}, {})
    assert rec["commitment_source"] == "v2" and rec["record_source"] == "v2"


def test_a_stored_record_is_not_rewritten_when_nothing_changed(tmp_path, monkeypatch):
    forms = {"v2": {"id": "P1", "project_name": "A"}, "v3": {"id": "P1", "status": "Active"}}

    def record(url, pid):
        return forms["v2" if url == projects.PROJECTS else "v3"]
    monkeypatch.setattr(projects, "_record", record)
    monkeypatch.setattr(projects.time, "sleep", lambda s: None)
    found, missing, failed = projects.fetch(["P1"], str(tmp_path), 0)
    assert (found, missing, failed) == (["P1"], [], [])
    path = projects.where(str(tmp_path), "projects_json", "P1.json")
    first = open(path, encoding="utf-8").read()
    projects.fetch(["P1"], str(tmp_path), 0)
    assert open(path, encoding="utf-8").read() == first
    assert json.loads(first)["record_source"] == "v2+v3"


def test_a_record_the_interface_lacks_is_stored_empty_and_a_failed_request_is_listed(tmp_path, monkeypatch):
    def record(url, pid):
        if pid == "P2":
            raise RuntimeError("down")
        return {"id": pid}
    monkeypatch.setattr(projects, "_record", record)
    monkeypatch.setattr(projects.time, "sleep", lambda s: None)
    found, missing, failed = projects.fetch(["P1", "P2"], str(tmp_path), 0)
    assert missing == ["P1"] and failed == [("P2", "down")] and found == []


def test_the_record_request_is_made_for_the_fields_asked_only(monkeypatch):
    asked = []

    class R:
        content = b"{}"

        def json(self):
            return {"projects": {"P1": {"id": "P1", "project_name": "A", "team": "no"}}}
    monkeypatch.setattr(projects, "get", lambda url, timeout: asked.append(url) or R())
    rec = projects._record(projects.PROJECTS, "P1")
    assert "team" not in rec and rec["project_name"] == "A" and "fl=" in asked[0]


def _answer(monkeypatch, body):
    class R:
        def json(self):
            return body
    monkeypatch.setattr(projects, "get", lambda url, timeout: R())


def test_a_reply_without_a_projects_entry_is_an_error_not_an_empty_record(monkeypatch):
    _answer(monkeypatch, {"error": "busy"})
    with pytest.raises(RuntimeError, match="without a 'projects' entry"):
        projects._record(projects.PROJECTS, "P1")


def test_a_reply_with_an_empty_projects_entry_is_no_record(monkeypatch):
    _answer(monkeypatch, {"projects": {}})
    assert projects._record(projects.PROJECTS, "P1") == {}
