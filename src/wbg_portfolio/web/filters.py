"""The visitor's filters as plain functions: the families in order, the cohort's words, the rows a lens, a stage or
a project picks. They take what pages.py reads from the inputs and return a value, so they can be tested without a session."""
from wbg_portfolio.reader import lists
from wbg_portfolio.web import format


def family_order(family_table):
    """The families a lists.families frame holds, those named in format.FAMILIES first, in its order."""
    found = list(dict.fromkeys(family_table["family"].dropna().tolist()))
    return [f for f in format.FAMILIES if f in found] + [f for f in found if f not in format.FAMILIES]


def cohort_label(value, cohort_table):
    """The words of a cohort value (None or "" for every project) from the lists.cohorts frame."""
    if not value:
        return "All projects"
    known = dict(zip(cohort_table["value"], cohort_table["label"]))
    return known.get(value) or lists.COHORT_NAMES.get(value) or str(value)


def cohort_noun(value, cohort_table):
    """The cohort as a noun in a sentence ("digital-led projects"), "projects" for every project."""
    if not value:
        return "projects"
    label = cohort_label(value, cohort_table)
    return label[:1].lower() + label[1:]


def package_rows(pk, cohort_projects, *, stage=None, project=None):
    """The linked packages pk narrowed to the cohort's projects (cohort_projects: their ids, None for every
    project), to one stage ('Coming up') and to one project when asked."""
    if cohort_projects is not None:
        pk = pk[pk["project_id"].isin(cohort_projects)]
    if stage:
        pk = pk[pk["stage"] == stage]
    if project:
        pk = pk[pk["project_id"] == project]
    return pk


def lens_rows(df, lens, value):
    """The commitments of df of what is picked (a country, project, asset or measure); none when nothing is."""
    return df[df[format.LENS_COLUMN[lens]] == value] if value else df.iloc[0:0]


def lens_projects(base, rows, lens, value):
    """The projects a share inside a lens is taken of: a country's or one project's own (with or without a
    commitment); for an asset or a measure, the projects of rows (the lens's commitments), so a type's share
    is of the measure's projects."""
    if lens in ("country", "project"):
        return base[base[format.LENS_COLUMN[lens]] == value]
    return base[base["project_id"].isin(rows["project_id"])]
