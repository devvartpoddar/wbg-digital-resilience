"""The work behind the commands that are not a stage or a check (src/wbg_portfolio/commands.py): what
they print, and the file of the pipeline they run. The files are not run."""
from wbg_portfolio import commands, stage_processes


class _Selection:
    def __init__(self, rows):
        self.rows = rows

    def __len__(self):
        return len(self.rows)


def test_the_project_list_prints_a_table_and_its_count(capsys):
    commands.list_projects(_Selection([{"project_id": "P000001", "country_code": "AA", "region": "R"},
                                       {"project_id": "P000002", "country_code": "BB", "region": "S"}]))
    out = capsys.readouterr().out.splitlines()
    assert out[0].split()[:3] == ["project_id", "country_code", "region"]
    assert out[1].split()[:2] == ["P000001", "AA"] and out[2].split()[:2] == ["P000002", "BB"]
    assert out[-1] == "2 projects"


def test_a_list_with_no_rows_says_none(capsys):
    commands._print_rows([], ["project_id"])
    assert capsys.readouterr().out == "(none)\n"


def test_a_long_cell_is_cut_at_forty_characters(capsys):
    commands._print_rows([{"project_id": "x" * 60}], ["project_id"])
    assert capsys.readouterr().out.splitlines()[1] == "x" * 40


def test_sensitivity_and_release_run_their_own_file_of_the_pipeline(monkeypatch):
    ran = []
    monkeypatch.setattr(stage_processes, "run_file", lambda script, *args, data: ran.append((script, args, data)))
    commands.record_release("d")
    commands.sensitivity("d", 7)
    assert ran == [("publish/release.py", (), "d"), ("prepare/sensitivity.py", ("--docs", "7"), "d")]


def test_publish_on_a_connection_it_is_given_publishes_on_it_and_opens_none(monkeypatch):
    from wbg_portfolio.publish import decision_tables
    got = []
    monkeypatch.setattr(decision_tables, "publish", lambda conn, data, corpus=None: got.append((conn, data, corpus)))
    commands.publish("d", conn="c", corpus="k")
    assert got == [("c", "d", "k")]


def test_the_defects_command_shows_only_the_last_two_lines_of_the_report(monkeypatch):
    ran = []
    monkeypatch.setattr(stage_processes, "run_file", lambda script, *a, data, tail: ran.append((script, tail)))
    commands.count_defects("d")
    assert ran == [("prepare/defects.py", 2)]
