"""The run log (src/wbg_portfolio/run_log.py): one line a run of how long each stage took."""
import json

from wbg_portfolio import run_log
from wbg_portfolio.shared.paths import where


def _lines(data):
    with open(where(data, "reports", "run_stages.jsonl"), encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def test_a_run_adds_one_line_with_each_stage_s_seconds(tmp_path):
    run_log.stage_times(str(tmp_path), 0, [("fetch", 1.26), ("prepare", 30.0)])
    (row,) = _lines(str(tmp_path))
    assert row["seconds"] == {"fetch": 1.3, "prepare": 30.0} and row["ended_early"] is False
    assert row["started"] and row["ended"]


def test_a_second_run_is_added_after_the_first_not_over_it(tmp_path):
    run_log.stage_times(str(tmp_path), 0, [("fetch", 1.0)])
    run_log.stage_times(str(tmp_path), 0, [("fetch", 2.0), ("prepare", 3.0)], ended_early=True)
    first, second = _lines(str(tmp_path))
    assert first["seconds"] == {"fetch": 1.0}
    assert second["seconds"] == {"fetch": 2.0, "prepare": 3.0} and second["ended_early"] is True
