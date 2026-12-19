"""The second procurement pass downloads plan PDFs and nothing else."""
import json
import os
import types

from wbg_portfolio.fetch import procurement as fp


def test_plan_pdfs_only_writes_no_table_and_marks_failures(tmp_path, monkeypatch):
    data = str(tmp_path)
    status = fp.where(data, "fetch_status", "procurement.json")
    os.makedirs(os.path.dirname(status))
    with open(status, "w", encoding="utf-8") as fh:
        json.dump({"ok": ["P1", "P2"], "failed": []}, fh)
    docs = {"P1": [{"doc_id": "1", "txturl": "t", "pdfurl": "u"}],
            "P2": [{"doc_id": "2", "txturl": "t", "pdfurl": "u"}]}
    monkeypatch.setattr(fp, "list_plans", lambda pid, log, delay: docs[pid])
    monkeypatch.setattr(fp, "referenced_plan_docs", lambda data: {"1", "2"})
    seen = {}

    def pdfs(tasks, data, log, refresh, delay, workers, referenced=None):
        seen["tasks"] = [(p, d["doc_id"]) for p, d in tasks]
        return {"fetched": 1, "cached": 0, "no_pdf": [], "failed": [("P2", "2", "timeout")],
                "not_referenced": []}
    monkeypatch.setattr(fp, "fetch_plan_pdfs", pdfs)
    args = types.SimpleNamespace(data=data, delay=0, refresh=False, workers=1, all_plan_pdfs=False)
    log = types.SimpleNamespace(write=lambda: None)
    assert fp.plan_pdfs_only([{"project_id": "P1"}, {"project_id": "P2"}], args, log) == 0
    assert seen["tasks"] == [("P1", "1"), ("P2", "2")]
    with open(status, encoding="utf-8") as fh:
        assert json.load(fh) == {"ok": ["P1"], "failed": ["P2"]}
    assert not os.path.exists(os.path.join(fp.where(data, "procurement"), "packages_raw.csv"))


def test_read_new_off_reads_no_pdf_and_keeps_the_cache(tmp_path, monkeypatch):
    from wbg_portfolio.shared import files
    from wbg_portfolio.prepare import plan_pdf
    data = str(tmp_path)
    folder = plan_pdf.where(data, "plan_pdf")
    os.makedirs(folder)
    for doc in ("1", "2"):
        with open(os.path.join(folder, f"{doc}.pdf"), "wb") as fh:
            fh.write(b"%PDF " + doc.encode())
    sha1 = plan_pdf.file_sha256(os.path.join(folder, "1.pdf"), remember=False)
    cache = plan_pdf._cache_path(data)
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    files.write_csv(cache, plan_pdf.ROW_COLS, [
        {"doc_id": "1", "pdf_sha256": sha1, "row_index": -1, "ref_printed": 0},
        {"doc_id": "1", "pdf_sha256": sha1, "row_index": 0, "borrower_ref": "A-1"}])
    monkeypatch.setattr(plan_pdf, "read_pdf", lambda p: (_ for _ in ()).throw(AssertionError("read")))
    said = []
    out = plan_pdf.read_all(data, log=said.append, read_new=False)
    assert set(out) == {"1"} and len(out["1"]["rows"]) == 1
    assert any("1 plans NOT read" in line for line in said)
    assert {r["doc_id"] for r in files.read_csv(cache)} == {"1"}


def test_a_failed_plan_pdf_is_recorded_even_with_no_status_file_yet(tmp_path, monkeypatch):
    data = str(tmp_path)
    monkeypatch.setattr(fp, "list_plans", lambda pid, log, delay: [{"doc_id": "1", "txturl": "t", "pdfurl": "u"}])
    monkeypatch.setattr(fp, "referenced_plan_docs", lambda data: {"1"})
    monkeypatch.setattr(fp, "fetch_plan_pdfs", lambda *a, **k: {
        "fetched": 0, "cached": 0, "no_pdf": [], "failed": [("P1", "1", "timeout")], "not_referenced": []})
    args = types.SimpleNamespace(data=data, delay=0, refresh=False, workers=1, all_plan_pdfs=False)
    fp.plan_pdfs_only([{"project_id": "P1"}], args, types.SimpleNamespace(write=lambda: None))
    with open(fp.where(data, "fetch_status", "procurement.json"), encoding="utf-8") as fh:
        assert json.load(fh) == {"ok": [], "failed": ["P1"]}


def test_a_project_read_to_no_package_row_keeps_its_earlier_rows(tmp_path, monkeypatch, capsys):
    from wbg_portfolio.shared import files
    data = str(tmp_path)
    proc = fp.where(data, "procurement")
    os.makedirs(proc)
    earlier = {c: "" for c in fp.RAW_PACKAGE_COLS}
    files.write_csv(os.path.join(proc, "packages_raw.csv"), fp.RAW_PACKAGE_COLS,
                    [dict(earlier, project_id="P1", plan_version="9", record_index="0")])
    cohort = tmp_path / "cohort.csv"
    cohort.write_text("project_id,included\nP1,true\n", encoding="utf-8")
    monkeypatch.setattr(fp, "collect_plans", lambda *a, **k: ([], [], [], [], [], [], [],
                        {"fetched": 0, "cached": 0, "no_pdf": [], "failed": [], "not_referenced": []}))
    monkeypatch.setattr(fp, "collect_notices", lambda *a, **k: ([], []))
    monkeypatch.setattr(fp, "collect_awards", lambda *a, **k: ([], []))
    monkeypatch.setattr(fp, "referenced_plan_docs", lambda data: set())
    monkeypatch.setattr("sys.argv", ["x", "--cohort", str(cohort), "--data", data])
    assert fp.main() == 0
    assert [r["project_id"] for r in files.read_csv(os.path.join(proc, "packages_raw.csv"))] == ["P1"]
    assert "KEPT" in capsys.readouterr().out
    with open(fp.where(data, "fetch_status", "procurement.json"), encoding="utf-8") as fh:
        assert json.load(fh) == {"ok": [], "failed": ["P1"]}


def test_a_failed_plan_listing_in_the_second_pass_is_recorded_as_not_fetched(tmp_path, monkeypatch):
    data = str(tmp_path)

    def listing(pid, log, delay):
        raise RuntimeError("down")
    monkeypatch.setattr(fp, "list_plans", listing)
    monkeypatch.setattr(fp, "referenced_plan_docs", lambda data: set())
    monkeypatch.setattr(fp, "fetch_plan_pdfs", lambda *a, **k: {
        "fetched": 0, "cached": 0, "no_pdf": [], "failed": [], "not_referenced": []})
    args = types.SimpleNamespace(data=data, delay=0, refresh=False, workers=1, all_plan_pdfs=False)
    fp.plan_pdfs_only([{"project_id": "P1"}], args, types.SimpleNamespace(write=lambda: None))
    with open(fp.where(data, "fetch_status", "procurement.json"), encoding="utf-8") as fh:
        assert json.load(fh) == {"ok": [], "failed": ["P1"]}


def _packages_on_disk(tmp_path, rows):
    from wbg_portfolio.shared import files
    path = str(tmp_path / "packages_raw.csv")
    files.write_csv(path, ["project_id", "plan_version"],
                    [{"project_id": p, "plan_version": v} for p, v in rows])
    return path


def test_a_plan_version_read_to_nothing_keeps_the_projects_earlier_rows(tmp_path):
    path = _packages_on_disk(tmp_path, [("P1", "1"), ("P1", "2")])
    new = [{"project_id": "P1", "plan_version": "1"}]
    assert fp.projects_emptied({"P1"}, new, path, [("2", "P1", True)]) == {"P1"}
    assert fp.projects_emptied({"P1"}, new, path) == set()


def test_a_project_read_to_nothing_new_is_emptied_only_when_rows_were_stored(tmp_path):
    path = _packages_on_disk(tmp_path, [("P1", "1")])
    assert fp.projects_emptied({"P1", "P2"}, [], path) == {"P1"}
    assert fp.projects_emptied({"P1"}, [], path, [("9", "P1", False)]) == {"P1"}


def test_the_run_report_holds_no_time_of_the_run(tmp_path):
    from wbg_portfolio.fetch import procurement_report
    out = str(tmp_path / "r.txt")
    kw = dict(projects=[{"project_id": "P1"}], prep=[], package_rows=[], notices=[], awards=[],
              seen_hash={}, section_columns={}, no_estimated_column=0, wrap_seams_total=0,
              free_chars=[], bundle_docs=[], no_plan=[], empty_docs=[], emptied=set(),
              listing_fail=[], pdf_report={"fetched": 0, "cached": 0, "no_pdf": [], "failed": [],
                                           "not_referenced": []},
              plan_fail=[], notice_fail=[], award_fail=[])
    procurement_report.write_report(out, **kw)
    first = open(out, encoding="utf-8").read()
    procurement_report.write_report(out, **kw)
    assert open(out, encoding="utf-8").read() == first and "run at" not in first
