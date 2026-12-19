"""The stages that use the long-step limits, and the spend guard a restarted run relies on (the limits
themselves are tested in tests/shared/test_long_steps.py). Everything is invented; no model is called."""
import json
import os
import time
import pytest

from wbg_portfolio.shared.spend import CapReached, Spend, cap_left, close_window, open_window
from wbg_portfolio import cli, corpus_update, stage_processes
from wbg_portfolio.prepare import state
from wbg_portfolio.shared import selection
from wbg_portfolio.shared import files
from wbg_portfolio.shared import long_steps


@pytest.fixture(autouse=True)
def no_skips_left(monkeypatch):
    monkeypatch.setattr(long_steps, "SKIPPED", [])


# ------------------------------------------------------------ the prepare stages

def test_a_stage_that_left_items_out_runs_again_next_time(tmp_path, monkeypatch):
    """A stage that exits PARTIAL (it read what it could and named what it could not) lets the
    run go on, and is not recorded as up to date, so the next run tries those items again."""
    data = str(tmp_path)
    ran = []
    out = os.path.join(data, "appraisal", "o.csv")

    def fake_run(script, *a, data, tail=0):
        ran.append(script)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w") as fh:
            fh.write("x")
        return long_steps.PARTIAL if script == "s.py" and ran.count("s.py") == 1 else 0
    monkeypatch.setattr(stage_processes, "run_file", fake_run)
    monkeypatch.setattr(state, "TABLE_BUILDS", [("s", "s.py", [], [], [("appraisal", "o.csv")])])
    corpus_update.bring_up_to_date(selection.Selection([], "t"), data=data, fetch=False)
    corpus_update.bring_up_to_date(selection.Selection([], "t"), data=data, fetch=False)
    corpus_update.bring_up_to_date(selection.Selection([], "t"), data=data, fetch=False)
    assert ran.count("s.py") == 2            # again after the partial run, not after the whole one


# ------------------------------------------------------------ the spend guard

def test_a_paid_stage_does_not_start_without_a_cap(tmp_path, capsys):
    for stages in (["--from", "classify"], ["--only", "embed"], ["--only", "search"]):
        with pytest.raises(SystemExit) as stop:
            cli.main(["--data", str(tmp_path), "run", *stages])
        assert "--max-spend" in str(stop.value)
    with pytest.raises(SystemExit) as stop:
        cli.main(["--data", str(tmp_path), "try", "x"])
    assert "--max-spend" in str(stop.value)


def test_the_cap_window_is_kept_across_a_restart_and_closes_when_the_run_ends(tmp_path, monkeypatch):
    monkeypatch.delenv("WBG_SPEND_CAP_USD", raising=False)
    monkeypatch.delenv("WBG_SPEND_SINCE", raising=False)
    cmd = {"stages": ["classify"], "projects": None}
    first = open_window(str(tmp_path), cmd, 5)
    since = os.environ["WBG_SPEND_SINCE"]
    assert "did not end" not in first
    time.sleep(1.1)
    again = open_window(str(tmp_path), cmd, 7)           # the restart, with a higher cap
    assert os.environ["WBG_SPEND_SINCE"] == since and "did not end" in again
    assert os.environ["WBG_SPEND_CAP_USD"] == "7.0000"
    other = {"stages": ["link"], "projects": None}
    open_window(str(tmp_path), other, 1)
    assert os.environ["WBG_SPEND_SINCE"] >= since
    close_window(str(tmp_path), cmd)
    time.sleep(1.1)
    open_window(str(tmp_path), cmd, 5)
    assert os.environ["WBG_SPEND_SINCE"] > since               # a new run, a new window
    with open(tmp_path / "reports" / "spend_windows.json") as fh:
        assert len(json.load(fh)) == 2


def test_the_ledger_holds_each_call_as_it_is_paid_so_a_kill_keeps_the_record(pg, monkeypatch):
    """A step killed part way (no __exit__) has its calls in the ledger already, and a restarted
    run's cap counts them."""
    from wbg_portfolio.shared import db
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "1")
    monkeypatch.setenv("WBG_SPEND_SINCE", "2000-01-01")
    s = Spend(pg, "measure", "cra", "m")
    s.add(0.25)
    s.add(0.25, calls=2)
    # killed here: nothing more runs in this step
    calls, cost = db.one(pg, f"SELECT calls, cost_usd FROM {db.STORE}.spend")
    assert (calls, float(cost)) == (3, 0.5)
    assert cap_left(pg) == pytest.approx(0.5)
    with pytest.raises(CapReached):
        Spend(pg, "measure", "cra", "m").check(0.6)
    t = Spend(pg, "link", "", "m")
    with pytest.raises(CapReached):
        t.add(0.6)
    assert float(db.one(pg, f"SELECT sum(cost_usd) FROM {db.STORE}.spend")[0]) == pytest.approx(1.1)


def test_components_reads_each_table_with_a_limit_and_keeps_what_it_read(tmp_path, monkeypatch):
    """A component table read that never finishes is stopped and named; the documents read are
    in the cache before the stage ends, and the next run reads only the one left out."""
    import sys
    from wbg_portfolio.prepare import components
    data = tmp_path / "data"
    text = "Component name and cost of the work.\n\nMore words follow here for the record."
    docs, paras = [], []
    for d in ("D1", "D2"):
        (data / "raw" / "pdf").mkdir(parents=True, exist_ok=True)
        (data / "raw" / "pdf" / f"{d}.pdf").write_bytes(b"%PDF")
        (data / "appraisal" / "text").mkdir(parents=True, exist_ok=True)
        (data / "appraisal" / "text" / f"{d}.txt").write_text(text, encoding="utf-8")
        docs.append({"doc_id": d, "project_ids": "P1", "doc_kind": "project_paper_other",
                     "disclosure_date": "2024-01-01", "pdf_sha256": "sha" + d})
        paras.append({"paragraph_id": f"{d}:p1", "doc_id": d, "char_start": 0, "char_end": 36,
                      "page_from": 3, "block": "narrative"})
    files.write_csv(str(data / "raw" / "documents.csv"), list(docs[0]), docs)
    files.write_csv(str(data / "appraisal" / "paragraphs.csv"), list(paras[0]), paras)
    (data / "reports").mkdir()

    def hang_on_d2(path, pages):
        if path.endswith("D2.pdf"):
            time.sleep(60)
        return [{"number": "1", "name": "Roads", "cost_usd_m": "",
                 "action": "", "page": 3, "source": "datasheet"}]
    monkeypatch.setattr(components, "read_table_pages", hang_on_d2)
    monkeypatch.setattr(long_steps, "pdf_seconds", lambda p: 1)
    monkeypatch.setattr(sys, "argv", ["components.py", "--data", str(data)])
    assert long_steps.exit_status(components.main()) == long_steps.PARTIAL
    with open(data / "appraisal" / "cache" / "components_cache.json") as fh:
        assert [k[:5] for k in json.load(fh)] == ["shaD1"]
    rows = files.read_csv(str(data / "appraisal" / "components.csv"))
    assert {r["doc_id"] for r in rows if r["source"] == "datasheet"} == {"D1"}

    monkeypatch.setattr(long_steps, "SKIPPED", [])

    def only_d2(path, pages):
        assert path.endswith("D2.pdf"), path
        return hang_on_d2("D1.pdf", pages)
    monkeypatch.setattr(components, "read_table_pages", only_d2)
    assert long_steps.exit_status(components.main()) == 0
    rows = files.read_csv(str(data / "appraisal" / "components.csv"))
    assert {r["doc_id"] for r in rows if r["source"] == "datasheet"} == {"D1", "D2"}

