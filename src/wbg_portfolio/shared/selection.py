"""Which projects a command covers: the included rows of the cohort (inputs/config/cohort.csv,
kept by people and only read here), cut by the filters a person gave (--project, --country,
--region, --fy, --practice, --unit, --set)."""
import csv, hashlib, os, re

from wbg_portfolio.shared.cohort import included_rows
from wbg_portfolio.shared.paths import data_root, where


class Selection:
    """A set of cohort projects, with a name for its outputs."""

    def __init__(self, rows, name):
        self.rows = rows
        self.name = name
        self.ids = [r["project_id"] for r in rows]
        self._ids = set(self.ids)

    def __len__(self):
        return len(self.ids)

    def __contains__(self, pid):
        return pid in self._ids

    def __repr__(self):
        return f"Selection({self.name!r}, {len(self)} projects)"


# The cohort's own sets (the cohort_set column of inputs/config/cohort.csv): the name the app shows and what
# the set holds. Written once here; the command line, the published column's comment, the About counts and
# the reader read it. A set the file names that is missing here stops the publish's counts, not silently.
COHORT_SETS = {
    "digital": ("Digital-led projects", "its object is a digital asset"),
    "digital_contributor": ("Digital contributor projects", "a digital asset contributes to another sector's object"),
    "sectoral": ("Sectoral projects", "an investment project of a sector read in full, whatever it says about digital"),
}
SECTORAL = "sectoral"


def _as_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        return [x.strip() for x in v.split(",") if x.strip()]
    return [str(x).strip() for x in v if str(x).strip()]


# Columns a selection row takes from data/projects/projects.csv. Region,
# country and approval year come from the cohort, and from the projects
# interface only where the cohort is blank.
PROJECT_COLS = ("project_name", "status", "closing_date", "practice", "practice_code",
                "managing_unit", "unit_code")
FALLBACK = ("region", "country_code", "approval_fy")


def _projects(data):
    path = where(data or data_root(), "projects")
    if not os.path.exists(path):
        return None
    with open(path, newline="", encoding="utf-8") as fh:
        return {r["project_id"]: r for r in csv.DictReader(fh)}


def _has(values, *fields):
    """Does any value occur, without regard to case, in any of the fields?"""
    text = " | ".join(f.lower() for f in fields)
    return any(v in text for v in values)


def select(project=None, country=None, region=None, fy=None, practice=None, unit=None,
           cohort_set=None, path=None, data=None):
    """Cohort projects matching every filter given; all of them when none is.

    cohort_set  the cohort's own set (COHORT_SETS: digital, digital_contributor or sectoral)
    project   project ids, a list or comma-separated ('P171528,P176932')
    country   country codes ('KE', '3W')
    region    region names, or part of one, without regard to case ('western')
    fy        approval fiscal years ('2024')
    practice  Global Practice name or code, or part of one ('digital', 'transport')
    unit      managing unit or its code, or part of one ('IDD04', 'AFR EAST')

    Region, country and year are the cohort's, or the projects interface's
    where the cohort records none. Practice and unit come from the projects
    table (src/wbg_portfolio/prepare/projects.py), so they need a prepared store. A project with no
    value for a filter is not matched by it."""
    rows = included_rows(path)
    info = _projects(data)
    for r in rows:
        p = (info or {}).get(r["project_id"], {})
        for col in FALLBACK:
            r[col] = r.get(col) or p.get(col, "")
        for col in PROJECT_COLS:
            r[col] = p.get(col, "")
    given = {"project": project, "country": country, "region": region, "fy": fy,
             "practice": practice, "unit": unit, "set": cohort_set}
    blank = [k for k, v in given.items() if v is not None and not _as_list(v)]
    if blank:
        raise SystemExit(f"empty filter: --{', --'.join(blank)}")
    projects = [p.upper() for p in _as_list(project)]
    countries = [c.upper() for c in _as_list(country)]
    regions = [r.lower() for r in _as_list(region)]
    years = [re.sub(r"(?i)^fy\s*", "", y) for y in _as_list(fy)]
    years = [f"20{y}" if len(y) == 2 and y.isdigit() else y for y in years]
    pracs, units = [x.lower() for x in _as_list(practice)], [x.lower() for x in _as_list(unit)]
    sets = [x.lower() for x in _as_list(cohort_set)]
    known_sets = {r.get("cohort_set", "").lower() for r in rows}
    if sets and not set(sets) <= known_sets:
        raise SystemExit(f"no such cohort set: {', '.join(sorted(set(sets) - known_sets))} "
                         f"(the cohort has {', '.join(sorted(known_sets))})")
    if (pracs or units) and info is None:
        raise SystemExit("no projects table yet: run ./wbg_portfolio prepare first")
    unknown = sorted(set(projects) - {r["project_id"] for r in rows})
    if unknown:
        raise SystemExit(f"not in the cohort (or not included): {', '.join(unknown)}")
    out = [r for r in rows
           if (not projects or r["project_id"] in projects)
           and (not countries or any(c in countries for c in r["country_code"].upper().split("|")))
           and (not regions or _has(regions, r["region"]))
           and (not years or r["approval_fy"] in years)
           and (not sets or r.get("cohort_set", "").lower() in sets)
           and (not pracs or _has(pracs, r["practice"], r["practice_code"]))
           and (not units or _has(units, r["managing_unit"], r["unit_code"]))]
    # Each value carries its filter's name, so '--practice digital' and
    # '--unit digital' do not share a folder; a long name keeps a hash of
    # the whole.
    parts = [*[f"project-{x}" for x in projects], *[f"country-{x}" for x in countries],
             *[f"region-{x}" for x in regions], *[f"fy{y}" for y in years],
             *[f"practice-{x}" for x in pracs], *[f"unit-{x}" for x in units],
             *[f"set-{x}" for x in sets]]
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", "-".join(parts)).strip("-").lower() or "all"
    if len(name) > 80:
        name = name[:71].rstrip("-") + "-" + hashlib.sha256(name.encode()).hexdigest()[:8]
    return Selection(out, name)
