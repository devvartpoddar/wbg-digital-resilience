"""The cohort's scope rule, read in one place: a project is in scope when its row in
inputs/config/cohort.csv (kept by people, only read here) has `included` on (true, on, yes or 1, as every on/off value is read: control_panel.read_flag)."""
import csv

from wbg_portfolio.shared import control_panel
from wbg_portfolio.shared.paths import cohort_path


def included_rows(path=None):
    """The cohort file's included rows, as dicts, in file order."""
    with open(path or cohort_path(), newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh)
                if control_panel.read_flag(f"cohort: project {r['project_id'].strip()!r}, column included", r["included"])]
    for r in rows:
        r["project_id"] = r["project_id"].strip()
    return rows


def included_projects(path=None):
    """The ids of the included rows: the one scope of fetching and of every paid question."""
    return {r["project_id"] for r in included_rows(path)}
