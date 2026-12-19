"""A stage's file run as a process (src/wbg_portfolio/stage_processes.py): the command, the environment, one
file at a time or several side by side. The process itself is faked; nothing is started."""
import subprocess
import sys
import types

import pytest

from wbg_portfolio import stage_processes
from wbg_portfolio.shared import long_steps


def _fake_process(monkeypatch, code=0, out="", fail_on=()):
    """subprocess.run, recording each command; a command naming a script in fail_on exits 1."""
    seen = []

    def run(cmd, **kw):
        seen.append((cmd, kw))
        bad = any(f in " ".join(cmd) for f in fail_on)
        return types.SimpleNamespace(returncode=1 if bad else code, stdout=out, stderr="boom")
    monkeypatch.setattr(subprocess, "run", run)
    return seen


def test_every_stage_runs_with_unbuffered_output(tmp_path):
    assert stage_processes.stage_env(str(tmp_path))["PYTHONUNBUFFERED"] == "1"


def test_the_stage_gets_the_data_folder_and_the_package_on_its_import_path(tmp_path):
    env = stage_processes.stage_env(str(tmp_path))
    assert env["WBG_DATA"] == str(tmp_path)
    assert any(p.endswith("src") for p in env["PYTHONPATH"].split(":"))


def test_a_stage_file_runs_as_a_module_of_the_package(monkeypatch, tmp_path):
    seen = _fake_process(monkeypatch)
    assert stage_processes.run_file("prepare/paragraphs.py", "--x", data=str(tmp_path)) == 0
    assert seen[0][0] == [sys.executable, "-m", "wbg_portfolio.prepare.paragraphs", "--x"]


def test_a_stage_that_failed_raises_and_one_that_left_items_out_is_returned(monkeypatch, tmp_path):
    _fake_process(monkeypatch, code=1)
    with pytest.raises(subprocess.CalledProcessError):
        stage_processes.run_file("prepare/paragraphs.py", data=str(tmp_path))
    _fake_process(monkeypatch, code=long_steps.PARTIAL)
    assert stage_processes.run_file("prepare/paragraphs.py", data=str(tmp_path)) == long_steps.PARTIAL


def test_tail_shows_only_the_last_lines_of_a_stage_s_output(monkeypatch, tmp_path, capsys):
    _fake_process(monkeypatch, out="one\ntwo\nthree\nfour\n")
    stage_processes.run_file("prepare/defects.py", data=str(tmp_path), tail=2)
    shown = capsys.readouterr().out
    assert "three\nfour" in shown and "one" not in shown


def test_side_by_side_runs_name_the_names_that_failed_and_stop_a_name_at_its_first_failure(monkeypatch, tmp_path):
    seen = _fake_process(monkeypatch, fail_on=("search.first",))

    def commands(name):
        return [["search/first.py", name], ["search/second.py", name]] if name == "a" else [["search/second.py", name]]
    assert stage_processes.run_parallel(2, ["a", "b"], commands, str(tmp_path)) == ["a"]
    ran = sorted(" ".join(cmd[2:]) for cmd, _ in seen)
    assert ran == ["wbg_portfolio.search.first a", "wbg_portfolio.search.second b"]     # a's second file never started
