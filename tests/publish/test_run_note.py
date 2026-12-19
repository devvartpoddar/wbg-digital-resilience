"""The run note's spend table: every ledger step must fold into a pipeline stage.

The note prints one row per pipeline stage and sums only those rows, so a ledger step
left under its own name (`asset_second`, `second:cra:chat`, `policy`) is dropped from
the table and the run's cost is understated."""
import json

import pytest

from wbg_portfolio.publish import run_note
from wbg_portfolio.publish.run_note import fold_spend
from wbg_portfolio.shared import db

from fixtures import publish_demo


# the step names the wbg_v2 full run wrote to wbg_store.spend
LEDGER = [
    ("classify", 1, 3, 0.03),
    ("asset_second", 1, 5_149, 1.61),
    ("asset_subtype", 1, 2_510, 0.32),
    ("measure:cra", 2, 1_742, 0.43),
    ("second:data_governance:chat", 2, 3_370, 0.19),
    ("policy", 1, 5_149, 0.41),
    ("digital", 1, 467, 0.19),
    ("types:generate", 1, 23, 0.05),
    ("link:assets", 1, 247, 0.12),
    ("package_asset_second", 1, 3_562, 0.19),
    ("package_measure:cra", 1, 30, 0.01),
]


def test_every_step_folds_into_a_stage_the_note_prints():
    got = {g: (c, k) for g, c, k in fold_spend(LEDGER)}
    assert set(got) == {"classify", "measure", "link"}, sorted(got)


def test_the_folded_figures_and_the_total():
    got = {g: (c, k) for g, c, k in fold_spend(LEDGER)}
    assert got["classify"][0] == 7_662                      # the asset map's own pass, second look and kinds
    assert round(got["classify"][1], 2) == 1.96
    assert got["measure"][0] == 10_751
    assert round(got["measure"][1], 2) == 1.27
    assert got["link"][0] == 3_839
    assert round(got["link"][1], 2) == 0.32
    # nothing is lost: the calls and the money of every row are in the table
    assert sum(c for c, _ in got.values()) == 22_252
    assert round(sum(k for _, k in got.values()), 2) == 3.55


def test_an_unknown_step_keeps_its_own_name_and_is_not_charged_to_a_stage():
    got = {g: (c, k) for g, c, k in fold_spend([("widget", 1, 2, 0.5)])}
    assert got == {"widget": (2, 0.5)}


def test_no_rows_is_no_table():
    assert fold_spend([]) == []
    assert fold_spend(None) == []


def test_a_database_that_cannot_be_read_stops_the_note(monkeypatch):
    """Not "No evaluation has been run" and US$0.00; and the address, which may carry a password, is not in the message."""
    monkeypatch.setattr(db, "DSN", "postgresql://nobody:s3cret-pw@127.0.0.1:1/none?connect_timeout=1")
    with pytest.raises(SystemExit, match="could not read Postgres") as stop:
        run_note.quality()
    assert "s3cret-pw" not in str(stop.value)


def test_a_missing_defects_report_is_not_read_as_no_defects(tmp_path, monkeypatch):
    monkeypatch.setattr(run_note, "quality", lambda: [])
    monkeypatch.setattr(run_note, "spend_by_stage", lambda run: [])
    note = run_note.build(str(tmp_path), "Test", "2026-12-19")
    assert "no defects report" in note and "None: every defect count is at zero" not in note


def test_spend_under_a_step_outside_the_table_is_still_shown():
    assert run_note._unlisted_spend({"widget": (2, 0.5), "link": (1, 0.1)}, ["link"]) == [
        "- Spend under steps outside the table: widget (2 calls, US$0.50)."]
    assert run_note._unlisted_spend({"link": (1, 0.1)}, ["link"]) == []


def test_the_note_quotes_the_sheet_the_measure_page_quotes(pg):
    publish_demo(pg)
    s = db.SCHEMA
    sets = [r[0] for r in db.rows(pg, f"SELECT DISTINCT label_set FROM {s}.measure_summary ORDER BY 1")][:2]
    for sheet, p in (("evaluation", 0.7), ("holdout", 0.9)):
        pg.execute(f"INSERT INTO {s}.measure_quality (label_set, question_sha256, sheet, graded_units, precision, "
                   f"recall, scope, evaluated_at) SELECT x, 'q', %s, 40, %s, 0.3, 'measure', '2026-12-01' "
                   f"FROM unnest(%s::text[]) x", (sheet, p, sets))
    pg.commit()
    got = {r[0]: (r[1], float(r[3])) for r in run_note.quality()}
    page = {r[0]: (r[1], float(r[2])) for r in db.rows(
        pg, f"SELECT label_set, graded_sheet, precision FROM {s}.measure_summary WHERE graded_sheet IS NOT NULL")}
    assert got == page and {x: got[x] for x in sets} == {x: ("holdout", 0.9) for x in sets}


def test_the_table_lists_the_stages_in_the_order_the_run_walked_them(tmp_path, monkeypatch):
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "run_stages.jsonl").write_text(json.dumps(
        {"started": "2026-12-19T01:00:00Z", "ended": "2026-12-19T02:00:00Z", "ended_early": False,
         "seconds": {"prepare": 5.0, "classify": 7.0, "publish": 1.0}}) + "\n", encoding="utf-8")
    monkeypatch.setattr(run_note, "quality", lambda: [])
    monkeypatch.setattr(run_note, "spend_by_stage", lambda run: [])
    note = run_note.build(str(tmp_path), "Test", "2026-12-19")
    rows = [line.split(" | ")[0][2:] for line in note.splitlines() if line.startswith("| ") and " s | " in line]
    assert rows == ["prepare", "classify", "publish", "all"]


def test_an_unreadable_line_of_the_run_log_is_counted_not_skipped_in_silence(tmp_path):
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "run_stages.jsonl").write_text('{"started": "2026-12-01T00:00:00"}\n{"started": "2026-12-0')
    got, unreadable = run_note.runs(str(tmp_path))
    assert len(got) == 1 and unreadable == 1
