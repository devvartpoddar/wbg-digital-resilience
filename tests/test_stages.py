"""The stages' bodies (src/wbg_portfolio/stages.py): what each hands to the code that does the work. The
work is faked; the run is an invented object holding the arguments."""
import types


from wbg_portfolio import stage_processes, stages
from wbg_portfolio.publish import decision_tables


class _Run:
    """What a stage reads of a run."""

    def __init__(self, dry=False, projects=(), jobs=2):
        self.args = types.SimpleNamespace(update=False, refresh_projects=False, jobs=jobs)
        self.data, self.dry, self.projects = "d", dry, list(projects)
        self.dry_flag = ["--dry-run"] if dry else []
        self.sets = ["cra", "tech"]
        self.conn = self.corpus = object()
        self.opened = []

    def selected(self):
        return "selection"

    def open_store(self, asks=False):
        self.opened.append(asks)


def test_the_embedding_stage_runs_its_file_with_the_dry_flag_when_the_run_is_dry(monkeypatch):
    ran = []
    monkeypatch.setattr(stage_processes, "run_file", lambda script, *a, data: ran.append((script, a)))
    assert stages.embed(_Run(dry=True)) is True
    assert ran == [("search/embed.py", ("--dry-run", "--context", "none"))]
    assert stages.EMBED_CONTEXT == "none"


def test_the_search_stage_searches_the_assets_and_every_measure_and_fails_if_one_failed(monkeypatch):
    got = {}

    def parallel(jobs, names, commands, data):
        got.update(jobs=jobs, names=names, commands=[commands(n) for n in names])
        return ["tech"]
    monkeypatch.setattr(stage_processes, "run_parallel", parallel)
    assert stages.search(_Run(jobs=3)) is False
    assert got["jobs"] == 3 and got["names"] == ["assets", "cra", "tech"]
    assert got["commands"][1] == [["search/score.py", "cra"]]


def test_a_run_over_named_projects_writes_nothing_to_postgres_unless_the_scratch_switch_is_set(monkeypatch, capsys):
    written = []
    monkeypatch.setattr(decision_tables, "publish", lambda conn, data, corpus: written.append(data))
    monkeypatch.delenv("WBG_PUBLISH_SCOPED", raising=False)
    assert stages.publish(_Run(projects=["P1"])) is True
    assert written == [] and "not written" in capsys.readouterr().out
    monkeypatch.setenv("WBG_PUBLISH_SCOPED", "1")
    stages.publish(_Run(projects=["P1"]))
    assert written == ["d"]


def test_a_whole_cohort_run_publishes_and_a_dry_run_does_not(monkeypatch):
    written = []
    monkeypatch.setattr(decision_tables, "publish", lambda conn, data, corpus: written.append(data))
    monkeypatch.delenv("WBG_PUBLISH_SCOPED", raising=False)
    assert stages.publish(_Run(dry=True)) is True and written == []
    stages.publish(_Run())
    assert written == ["d"]


def test_the_defects_stage_shows_only_the_last_two_lines_of_the_report(monkeypatch):
    ran = []
    monkeypatch.setattr(stage_processes, "run_file", lambda script, *a, data, tail: ran.append((script, tail)))
    assert stages.defects(_Run()) is True
    assert ran == [("prepare/defects.py", 2)]
