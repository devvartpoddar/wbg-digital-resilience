"""The grading cycle's command (src/wbg_portfolio/check.py): what ./wbg_portfolio check hands to each step.
The steps are faked; nothing is read or asked."""
import pytest

from wbg_portfolio import check, cli


def test_check_tune_passes_replace_partly_graded_to_the_tune(monkeypatch):
    from wbg_portfolio.evaluate import tune
    got = []
    monkeypatch.setattr(tune, "tune", lambda *a, **k: got.append(k["replace_partly_graded"]))
    monkeypatch.setattr("wbg_portfolio.shared.db.ensure", lambda conn: None)
    for flags in ([], ["--replace-partly-graded"]):
        args = cli._parser().parse_args(["check", "tune", *flags])
        assert check._check(args, "data", None) == 0
    assert got == [False, True]



def _args(*words):
    return cli._parser().parse_args(["check", *words])


def test_a_grading_or_tuning_run_needs_three_different_graders(monkeypatch):
    monkeypatch.setattr("wbg_portfolio.shared.db.ensure", lambda conn: None)
    with pytest.raises(SystemExit) as stop:
        check._check(_args("tune", "--graders", "a", "a", "b"), "data", None)
    assert "three different models" in str(stop.value)


def test_check_sample_draws_the_sample_for_the_seed_and_passes_the_dry_flag(monkeypatch):
    from wbg_portfolio.evaluate import sample
    got = []
    monkeypatch.setattr(sample, "draw", lambda conn, data, seed, dry_run: got.append((data, seed, dry_run)))
    monkeypatch.setattr("wbg_portfolio.shared.db.ensure", lambda conn: None)
    assert check._check(_args("sample", "--seed", "4", "--dry-run"), "data", None) == 0
    assert got == [("data", 4, True)]


def test_check_import_exits_1_when_the_file_grades_could_not_be_imported(monkeypatch):
    from wbg_portfolio.evaluate import person_grades
    monkeypatch.setattr("wbg_portfolio.shared.db.ensure", lambda conn: None)
    for n, code in ((3, 0), (-1, 1)):
        monkeypatch.setattr(person_grades, "import_file_grades", lambda conn, data, n=n: n)
        assert check._check(_args("import"), "data", None) == code
