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
    from wbg_portfolio.shared import files as common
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
    common.write_csv(cache, plan_pdf.ROW_COLS, [
        {"doc_id": "1", "pdf_sha256": sha1, "row_index": -1, "ref_printed": 0},
        {"doc_id": "1", "pdf_sha256": sha1, "row_index": 0, "borrower_ref": "A-1"}])
    monkeypatch.setattr(plan_pdf, "read_pdf", lambda p: (_ for _ in ()).throw(AssertionError("read")))
    said = []
    out = plan_pdf.read_all(data, log=said.append, read_new=False)
    assert set(out) == {"1"} and len(out["1"]["rows"]) == 1
    assert any("1 plans NOT read" in line for line in said)
    assert {r["doc_id"] for r in common.read_csv(cache)} == {"1"}
