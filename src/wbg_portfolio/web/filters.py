"""The visitor's filters as plain functions: the families in order, the cohort's words, the instrument filter.
They take what pages.py reads from the inputs and return a value, so they can be tested without a session."""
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


def by_instrument(df, instrument):
    """The rows of df of the instrument ('investment', 'policy'); all of them for None."""
    return df if not instrument else df[df["instrument"] == instrument]
