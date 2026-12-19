"""One run (src/wbg_portfolio/run.py): what its stages share, the walk over them, and what a run that stops
early leaves in the run log. The stages are invented functions; nothing is asked."""
import argparse
import json
import subprocess

import pytest


from wbg_portfolio import run
from wbg_portfolio.pipeline import Stage
from wbg_portfolio.shared.paths import where


def _args(**kw):
    return argparse.Namespace(**{"dry_run": True, "measures": None, "workers": 1, "max_spend": None, **kw})


def _this(tmp_path, **kw):
    return run.Run(_args(**kw), str(tmp_path), lambda: None, [])


def _stage(name, ran, ok=True, paid=False):
    return Stage(name, lambda this: ran.append(name) or ok, paid=paid)


def _logged(tmp_path):
    with open(where(str(tmp_path), "reports", "run_stages.jsonl"), encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def test_a_dry_run_marks_every_asking_step_finished_even_when_it_returned_nothing(tmp_path):
    assert _this(tmp_path).did(None) is True and _this(tmp_path, dry_run=False).did(None) is False
    assert _this(tmp_path, dry_run=False).did(0) is True


def test_a_dry_run_hands_its_flag_on_and_a_real_one_does_not(tmp_path):
    assert _this(tmp_path).dry_flag == ["--dry-run"] and _this(tmp_path, dry_run=False).dry_flag == []


def test_the_measures_named_on_the_command_line_are_the_ones_the_run_takes(tmp_path):
    assert _this(tmp_path, measures=["cra"]).sets == ["cra"]
    this = _this(tmp_path)
    assert this.sets == this.every and "assets" not in this.sets


def test_the_stages_run_in_order_and_a_dry_run_leaves_no_log_line(tmp_path, capsys):
    ran = []
    assert run.walk(_this(tmp_path), [_stage("one", ran), _stage("two", ran)]) == 0
    assert ran == ["one", "two"]
    assert "everything" in capsys.readouterr().out
    assert not list(tmp_path.rglob("run_stages.jsonl"))


def test_a_stage_that_fails_stops_the_run_and_the_log_says_it_ended_early(tmp_path, capsys):
    ran = []
    assert run.walk(_this(tmp_path), [_stage("one", ran), _stage("two", ran, ok=False), _stage("three", ran)]) == 1
    assert ran == ["one", "two"]
    assert "run: two failed; stopped. Run again to resume." in capsys.readouterr().out
    (row,) = _logged(tmp_path)
    assert row["ended_early"] is True and list(row["seconds"]) == ["one", "two"]


def test_a_stage_whose_process_failed_stops_the_run_and_names_the_step(tmp_path, capsys):
    def broken(this):
        raise subprocess.CalledProcessError(3, ["python", "-m", "wbg_portfolio.prepare.paragraphs"])
    assert run.walk(_this(tmp_path), [Stage("one", broken, paid=False)]) == 1
    assert "wbg_portfolio.prepare.paragraphs stopped with status 3" in capsys.readouterr().out


def test_a_stage_that_stops_with_an_exit_is_logged_and_named_before_the_exit_goes_on(tmp_path, capsys):
    def capped(this):
        raise SystemExit("spend cap reached")
    ran = []
    with pytest.raises(SystemExit, match="spend cap reached"):
        run.walk(_this(tmp_path, dry_run=False), [_stage("one", ran), Stage("two", capped, paid=False)])
    assert "run: two failed; stopped. Run again to resume." in capsys.readouterr().out
    (row,) = _logged(tmp_path)
    assert row["ended_early"] is True and list(row["seconds"]) == ["one", "two"]
