"""The lists the pages show, read from the views of schema wbg (sql/views/,
docs/method/dashboards.md). Read only: every function takes `q`, a function
(sql, params) -> pandas.DataFrame (kit.query_df in the app); nothing here
writes, asks a model or embeds.

The app reads one frame of commitments and filters it in memory (a few
thousand rows), so every chart, board and drill on a page agrees with the
others. The sentences behind a drill are read only for the rows shown. The
detail lists (commitment_detail, commitment_sentences_detail, packages_detail)
take the page's filters and are what a download writes."""
import re

import pandas as pd

from wbg_portfolio.shared import db


# Where a commitment's procurement stands, from its most pressing linked
# package (wbg.commitment_summary.status, docs/method/dashboards.md "A commitment's
# status"). Package links are found for only part of the commitments
# (docs/method/links.md), so "No package linked" is common and not a finding.
DROPPED = "Package dropped"


STAGES = ("Completed", "Under way", "Coming up", DROPPED, "No package linked")


STAGE_OF_STATUS = {
    "Contract completed": "Completed",
    "Under implementation": "Under way", "Contract signed": "Under way",
    "Overdue": "Coming up", "Planned": "Coming up", "Tendered": "Coming up",
    "Not in latest plan": DROPPED, "Cancelled": DROPPED,
    "No package found": "No package linked",
}


# Which stage a commitment or sentence is shown under when its packages are at several: the first here.
STAGE_URGENCY = ("Coming up", "Under way", "Completed", DROPPED, "No package linked")


# How a package was matched to a commitment, in the words the app shows (link_strength).
LINK_WORDS = {"strong": "Package names the measure", "asset": "Package for the same asset"}


# The cohort's sets in the words the app shows (cohorts() adds them as `label`).
COHORT_NAMES = {"digital": "Digital-led projects", "digital_contributor": "Digital contributor projects",
                "sectoral": "Sectoral projects"}


NO_ASSET = "(no asset)"


NO_TYPE = "(no type)"


def numbers(df):
    """Postgres numeric arrives as Decimal; the app does arithmetic and plots,
    so a column of Decimals becomes float (None becomes NaN)."""
    from decimal import Decimal
    for col in df.columns:
        if df[col].dtype == object and df[col].map(lambda v: isinstance(v, Decimal)).any():
            df[col] = pd.to_numeric(df[col].map(lambda v: float(v) if isinstance(v, Decimal) else v), errors="coerce")
    return df


# The one cohort test, written once: every query says "<alias>.cohort_set = %(cohort)s" and _sql
# widens it here, so a cohort argument is a set (digital, digital_contributor, sectoral) or a
# sector list whatever the set ("sector:energy", "sector:health", ...; projects.sector, read by name
# like family, so a store published before the column existed still loads: it has no sector lists).
_COHORT = re.compile(r"(\w+)\.cohort_set = %\(cohort\)s(?:::text)?")


_COHORT_SQL = (r"(\1.cohort_set = %(cohort)s::text OR \1.project_id IN ("
               r"SELECT cp.project_id FROM wbg.projects cp, "
               r"unnest(string_to_array(to_jsonb(cp)->>'sector', '|')) AS cs "
               r"WHERE 'sector:' || cs = %(cohort)s::text))")


def sql(text):
    """A statement as it is run: the cohort test widened, in the store's own schema."""
    return db.in_schema(_COHORT.sub(_COHORT_SQL, text))


def cohorts(q):
    """What the cohort argument may be, with how many projects each holds: the sets, then the sector
    lists (value "sector:<name>"). Empty ones are left out. label is the name to show."""
    df = numbers(q(sql("""
        SELECT cohort_set AS value, 'set' AS kind, count(*) AS projects
        FROM wbg.projects WHERE cohort_set <> '' GROUP BY 1
        UNION ALL
        SELECT 'sector:' || s, 'sector', count(*)
        FROM wbg.projects p, unnest(string_to_array(to_jsonb(p)->>'sector', '|')) AS s WHERE s <> '' GROUP BY 1
        ORDER BY 2 DESC, 1""")))
    if "label" not in df:
        df["label"] = [COHORT_NAMES.get(v, v.replace("_", " ").capitalize()) if k == "set"
                       else v.removeprefix("sector:").replace("_", " ").capitalize() + " sector projects"
                       for v, k in zip(df.get("value", []), df.get("kind", []))]
    return df


def stage(status):
    return STAGE_OF_STATUS.get(status, "No package linked")


def commitments(q, cohort=None):
    """One row per commitment that counts (wbg.commitment_summary: the commitment rule's project x
    measure x instrument x key) with its place, the project's approval year and its procurement
    stage. cohort:
    None for every project, else a cohort_set ('digital', 'digital_contributor', 'sectoral') or a
    sector list ('sector:energy'; see cohorts()).
    family is the measure's family (climate, cloud_data), read by name so a
    store published before families existed still loads (the column is then
    empty and the app shows everything as one family)."""
    df = numbers(q(sql("""
        SELECT c.commitment_id, c.project_id, c.project_name, c.cohort_set, c.country_name,
               c.country_code, c.region, c.is_regional, to_jsonb(c)->>'family' AS family,
               c.label_set, c.measure_name,
               c.instrument, c.commitment_key, c.commitment_label,
               c.asset_id, c.asset_name, c.subtype_id, c.subtype_name, c.type_id, c.type_name,
               c.status, c.next_date, c.sentences, c.strongest_p, c.linked_packages,
               c.best_link_level, c.best_link_rank, h.approval_fiscal_year
        FROM wbg.commitment_summary c
        LEFT JOIN wbg.project_header h USING (project_id)
        WHERE %(cohort)s::text IS NULL OR c.cohort_set = %(cohort)s
        ORDER BY c.project_name, c.measure_name, c.commitment_key, c.commitment_label, c.commitment_id"""),
        {"cohort": cohort}))
    if df.empty:
        return df.assign(stage=pd.Series(dtype=str), place=pd.Series(dtype=str))
    df["asset_name"] = df["asset_name"].fillna(NO_ASSET)
    df["type_name"] = df["type_name"].fillna(NO_TYPE)
    df["stage"] = df["status"].map(stage)
    # A regional project has no country: its region stands in for it.
    df["place"] = df["country_name"].where(~df["is_regional"].fillna(False).astype(bool), df["region"])
    return df


def projects(q, cohort=None):
    """One row per project the commitments can come from: a project with at
    least one document read, of the instruments the dashboards count
    (dashboard.ipf_only), whether or not it has a commitment. The base a
    share of projects is taken of. cohort as in commitments()."""
    df = numbers(q(sql("""
        SELECT h.project_id, h.project_name, h.cohort_set, h.country_name, h.country_code,
               h.region, h.is_regional, h.approval_fiscal_year
        FROM wbg.project_header h
        JOIN wbg.project_info i USING (project_id)
        CROSS JOIN wbg.dashboard_settings s
        WHERE h.documents_read > 0 AND (i.is_ipf OR NOT s.ipf_only)
          AND (%(cohort)s::text IS NULL OR h.cohort_set = %(cohort)s)
        ORDER BY h.project_name"""), {"cohort": cohort}))
    if df.empty:
        return df.assign(place=pd.Series(dtype=str))
    df["place"] = df["country_name"].where(~df["is_regional"].fillna(False).astype(bool), df["region"])
    return df


def sentences(q, commitment_ids=None):
    """Every distinct sentence of each commitment asked for, strongest first:
    its text, page, PDF link, probability, firmness and document kind.
    commitment_ids=None reads every commitment's, in the same order, for an
    app that reads them once a publish and narrows them itself."""
    ids = None if commitment_ids is None else list(dict.fromkeys(commitment_ids))
    cols = ["commitment_id", "unit_id", "text", "page_number", "pdf_url", "posterior_probability",
            "firmness", "document_kind", "document_date"]
    if ids == []:
        return pd.DataFrame(columns=cols)
    return numbers(q(sql("""
        SELECT commitment_id, unit_id, text, page_number, pdf_url, posterior_probability,
               firmness, document_kind, document_date
        FROM wbg.commitment_sentences
        WHERE %(ids)s::text[] IS NULL OR commitment_id = ANY(%(ids)s::text[])
        ORDER BY commitment_id, posterior_probability DESC, length(text), unit_id"""), {"ids": ids}))


def publish_stamp(q):
    """When the store was last published (wbg.data_as_of's load time) and
    the database's date today, as one text, or None when the store has no
    row. Every read of the published store is the same until this changes,
    so an app can keep its reads until then. The day is in it because a
    package's status and next date turn on it (wbg.package_status): a read
    kept past midnight would show yesterday's."""
    rows = q(sql("SELECT loaded_at::text || ' on ' || current_date::text AS stamp FROM wbg.data_as_of LIMIT 1"),
             None)
    return rows["stamp"].iloc[0] if len(rows) else None


def measures(q):
    """One row per measure: its definition, counts and the graded sheet's
    precision (graded_sheet says whether it is the holdout sample, an evaluation or a training
    draw; a training draw's figure is provisional; graded_scope 'overall' means the precision is
    over every measure, because this one has too few graded rows, and the page must say so).
    commitments counts every commitment, paragraph groups included: keyed_commitments (grouped by
    an asset type or a measure type) plus paragraph_groups (buckets)."""
    return numbers(q(sql("""
        SELECT label_set, measure_name, to_jsonb(m)->>'family' AS family, definition, commitments,
               keyed_commitments, paragraph_groups,
               projects, countries, types, graded_sheet, graded_units, precision, graded_scope
        FROM wbg.measure_summary m ORDER BY commitments DESC NULLS LAST, measure_name"""), None))


def measure_types(q, label_set=None):
    """Each listed type of each measure (or of one: a person's list, else the proposed one), with its
    definition."""
    return numbers(q(sql("""
        SELECT DISTINCT label_set, type_id, type_name, definition
        FROM wbg.measure_types
        WHERE %(set)s::text IS NULL OR label_set = %(set)s
        ORDER BY label_set, type_name"""), {"set": label_set}))


def assets(q):
    """The digital assets (inputs/taxonomy/assets.csv as loaded): id, name, definition."""
    return numbers(q(sql("""
        SELECT label_id AS asset_id, label_name AS asset_name, definition
        FROM wbg.labels WHERE label_set = 'assets' AND is_active
        ORDER BY label_name"""), None))


def project(q, project_id):
    """Everything the project view shows beside its commitments: the header
    (one row), the assets its sentences name, its components with cost, the
    documents read, and its linked packages with their stage."""
    p = {"pid": project_id}
    return {
        "header": numbers(q(sql("SELECT * FROM wbg.project_header WHERE project_id = %(pid)s"), p)),
        "assets": numbers(q(sql("""
            SELECT asset_id, asset_name, sentences_naming_it, sentences_from_paragraph, best_probability
            FROM wbg.project_assets WHERE project_id = %(pid)s
            ORDER BY sentences_naming_it DESC NULLS LAST, asset_name"""), p)),
        "components": numbers(q(sql("""
            SELECT component_level, component_number, component_name, cost_usd_millions, cost_covers
            FROM wbg.project_components WHERE project_id = %(pid)s
            ORDER BY component_number"""), p)),
        "documents": q(sql("""
            SELECT document_id, document_kind, document_date, title, pdf_url
            FROM wbg.project_documents WHERE project_id = %(pid)s ORDER BY document_date"""), p),
        "packages": packages(q, project_id),
    }


def packages(q, project_id):
    """The packages linked to a project's commitments, once each, with the
    date that matters (next date while still to come, else the due date)."""
    df = numbers(q(sql("""
        SELECT DISTINCT ON (package_id) package_id, description_clean AS description, category,
               method_code, estimated_amount_usd, package_status, next_date, due_date, signed_date
        FROM wbg.commitment_package_status WHERE project_id = %(pid)s
        ORDER BY package_id, link_probability DESC NULLS LAST"""), {"pid": project_id}))
    if df.empty:
        return df.assign(stage=pd.Series(dtype=str), date=pd.Series(dtype="datetime64[ns]"),
                         date_kind=pd.Series(dtype=str))
    df["stage"] = df["package_status"].map(stage)
    df["date"] = df["next_date"].fillna(df["signed_date"]).fillna(df["due_date"])
    # Which date it is, so a chart that mixes them can say so.
    df["date_kind"] = "planned"
    df.loc[df["next_date"].isna() & df["signed_date"].notna(), "date_kind"] = "signed"
    df.loc[df["next_date"].isna() & df["signed_date"].isna(), "date_kind"] = "was due"
    df.loc[df["date"].isna(), "date_kind"] = None
    return df.sort_values(["date", "package_id"], na_position="last").reset_index(drop=True)


# ---------------------------------------------------------------- the redesigned dashboard
#
# One row per commitment (the commitment rule's grouping of a project's kept sentences for a
# measure: src/wbg_portfolio/decide/commitments.py commitment_rows), per sentence of a commitment, per linked
# package; the download frames and their notes. Each function is one
# query (package() and download_notes() read a few small parts). Filters are keyword
# arguments, each a value or a list of values; a name the function does not know raises
# TypeError, so a misspelt filter never silently shows everything.
#
# What is read: `commitments`, `commitment_members` and the sentences of `measure_findings` they
# group; `unit_assets` (asset, asset type); `commitment_package_links` (with its levels) and
# `package_status` (procurement);
# `labels`, `measure_types`, `asset_subtypes`. Only operations the dashboards count are
# read (dashboard.ipf_only), as everywhere else in this module.

COMMITMENT_FILTERS = ("project", "country", "region", "measure", "type", "asset", "asset_type",
                      "instrument", "key", "commitment_id")


PACKAGE_FILTERS = ("project", "country", "region", "measure", "asset", "status", "strength",
                   "package_id", "type", "asset_type", "instrument")


def _list(value):
    """A filter value as a list of text, or None for no filter."""
    if value is None:
        return None
    values = [value] if isinstance(value, str) else list(value)
    values = [str(v) for v in values]
    return values or None


def _filters(allowed, filters):
    bad = sorted(set(filters) - set(allowed))
    if bad:
        raise TypeError(f"unknown filter {', '.join(bad)}; known: {', '.join(allowed)}")
    return {k: _list(filters.get(k)) for k in allowed}


def _statuses(values):
    """A package filter takes a status ('Planned') or a stage ('Coming up'): both become statuses."""
    if values is None:
        return None
    out = []
    for v in values:
        out += [s for s, g in STAGE_OF_STATUS.items() if g == v] or [v]
    return out


# Everything about a commitment, read by commitment_detail(), commitment_sentences_detail() and
# download(). cm is the published summary, wbg.commitment_summary (16_commitments.sql): every count,
# date and link figure of a commitment comes from there and nowhere else, so every page and download
# shows the same numbers. u: its sentences that count (wbg.commitment_units); the rest only gather
# what the summary does not hold (its assets ranked, its type names, its component's name, its
# packages' ids). {{filters}} is _COMMITMENT_WHERE below.
COMMITMENT_CTES = """
cm AS (
  SELECT c.commitment_id, c.project_id, c.label_set, c.commitment_label, c.sentences AS n_sentences,
         c.paragraphs AS n_paragraphs, c.documents AS n_documents, c.first_seen_date AS first_document_date,
         c.linked_packages, c.strong_packages, c.next_date AS next_package_date,
         nullif(c.instrument, '') AS instrument,
         c.commitment_key, nullif(c.asset_id, '(no asset)') AS key_asset_id, c.best_link_level, c.best_link_rank,
         coalesce(c.type_ids, '{}') AS type_ids
  FROM wbg.commitment_summary c
  WHERE (%(project)s::text[] IS NULL OR c.project_id = ANY (%(project)s::text[]))
    AND (%(commitment_id)s::text[] IS NULL OR c.commitment_id = ANY (%(commitment_id)s::text[]))
    AND (%(key)s::text[] IS NULL OR c.commitment_key = ANY (%(key)s::text[]))
    AND (%(cohort)s::text IS NULL OR c.cohort_set = %(cohort)s::text)),
u AS (
  SELECT DISTINCT ON (a.commitment_id, a.unit_id)
         a.commitment_id, a.project_id, a.label_set, a.unit_id, a.component_number, pa.component_name
  FROM wbg.commitment_units a
  JOIN cm ON cm.commitment_id = a.commitment_id
  LEFT JOIN wbg.paragraphs pa ON pa.paragraph_id = a.paragraph_id
  ORDER BY a.commitment_id, a.unit_id),
fnd AS (
  SELECT u.commitment_id,
         mode() WITHIN GROUP (ORDER BY u.component_number)
           FILTER (WHERE coalesce(u.component_number, '') <> '') AS component_number,
         mode() WITHIN GROUP (ORDER BY u.component_name)
           FILTER (WHERE coalesce(u.component_name, '') <> '') AS paragraph_component_name
  FROM u GROUP BY u.commitment_id),
typ AS (
  SELECT t.commitment_id, array_agg(t.type_id ORDER BY t.type_id) AS type_arr,
         array_agg(coalesce(mt.type_name, t.type_id) ORDER BY t.type_id) AS type_name_arr,
         bool_or(starts_with(t.type_id, 'OTH.')) AS has_proposed_type
  FROM (SELECT DISTINCT cm.commitment_id, cm.label_set, x.type_id
        FROM cm CROSS JOIN LATERAL unnest(cm.type_ids) AS x(type_id)) t
  LEFT JOIN (SELECT DISTINCT ON (label_set, type_id) label_set, type_id, type_name
             FROM wbg.measure_types ORDER BY label_set, type_id, label_id) mt
         ON mt.label_set = t.label_set AND mt.type_id = t.type_id
  GROUP BY t.commitment_id),
ua AS (
  SELECT u.commitment_id, a.unit_id, a.asset_id, nullif(a.subtype_id, '') AS subtype_id
  FROM u JOIN wbg.unit_assets a ON a.unit_id = u.unit_id
  WHERE a.asset_level <> 'none' AND coalesce(a.asset_id, '') <> ''),
ranked AS (
  -- the commitment's own asset (its key) first, then by how many of its sentences name one
  SELECT r.*, row_number() OVER (PARTITION BY r.commitment_id
                                 ORDER BY (r.asset_id = cm.key_asset_id) DESC NULLS LAST, r.n DESC, r.asset_id) AS rk
  FROM (SELECT commitment_id, asset_id, count(DISTINCT unit_id) AS n,
               mode() WITHIN GROUP (ORDER BY subtype_id) FILTER (WHERE subtype_id IS NOT NULL)
                 AS subtype_id
        FROM ua GROUP BY commitment_id, asset_id) r
  JOIN cm ON cm.commitment_id = r.commitment_id),
allx AS (
  SELECT commitment_id, array_agg(DISTINCT asset_id) AS asset_arr, count(DISTINCT asset_id) AS n_assets,
         coalesce(array_agg(DISTINCT subtype_id) FILTER (WHERE subtype_id IS NOT NULL), '{}')
           AS subtype_arr
  FROM ua GROUP BY commitment_id),
prc AS (
  SELECT ps.commitment_id, array_agg(ps.package_id ORDER BY ps.package_id) AS package_arr
  FROM wbg.commitment_package_status ps JOIN cm ON cm.commitment_id = ps.commitment_id
  GROUP BY ps.commitment_id),
comp AS (
  SELECT project_id, component_number, min(component_name) AS component_name
  FROM wbg.project_components WHERE component_level = 'component' GROUP BY project_id, component_number),
x AS (
  SELECT cm.commitment_id, cm.project_id, h.project_name, h.country_name, h.country_code, h.region,
         h.is_regional, CASE WHEN h.is_regional THEN h.region ELSE h.country_name END AS place,
         h.approval_fiscal_year, cm.label_set, l.label_name AS measure_name, l.family,
         cm.commitment_label, cm.commitment_key,
         coalesce(typ.type_arr, '{}') AS type_arr, coalesce(typ.type_name_arr, '{}') AS type_name_arr,
         coalesce(typ.has_proposed_type, false) AS has_proposed_type,
         r1.asset_id, coalesce(al1.label_name, r1.asset_id) AS asset_name,
         r1.subtype_id, st1.subtype_name,
         r2.asset_id AS asset2_id, coalesce(al2.label_name, r2.asset_id) AS asset2_name,
         r2.subtype_id AS subtype2_id, st2.subtype_name AS subtype2_name,
         coalesce(allx.n_assets, 0) AS n_assets, coalesce(allx.asset_arr, '{}') AS asset_arr,
         coalesce(allx.subtype_arr, '{}') AS subtype_arr,
         cm.instrument,
         CASE WHEN r1.asset_id IS NOT NULL
                THEN coalesce(al1.label_name, r1.asset_id)
                     || CASE WHEN r2.asset_id IS NOT NULL
                             THEN ' + ' || coalesce(al2.label_name, r2.asset_id) ELSE '' END
              ELSE 'none' END AS asset_column,
         fnd.component_number, coalesce(comp.component_name, fnd.paragraph_component_name) AS component_name,
         cm.n_sentences, cm.n_paragraphs, cm.n_documents, cm.first_document_date,
         cm.linked_packages, coalesce(cm.strong_packages, 0) AS strong_packages, cm.next_package_date,
         nullif(cm.best_link_level, '') AS best_link_level, cm.best_link_rank,
         coalesce(prc.package_arr, '{}') AS package_arr
  FROM cm
  JOIN wbg.project_header h ON h.project_id = cm.project_id
  LEFT JOIN (SELECT DISTINCT ON (label_set) label_set, label_name, family FROM wbg.labels
             WHERE label_set <> 'assets' ORDER BY label_set, label_id) l ON l.label_set = cm.label_set
  LEFT JOIN fnd ON fnd.commitment_id = cm.commitment_id
  LEFT JOIN typ ON typ.commitment_id = cm.commitment_id
  LEFT JOIN allx ON allx.commitment_id = cm.commitment_id
  LEFT JOIN ranked r1 ON r1.commitment_id = cm.commitment_id AND r1.rk = 1
  LEFT JOIN wbg.labels al1 ON al1.label_set = 'assets' AND al1.label_id = r1.asset_id
  LEFT JOIN wbg.asset_subtypes st1 ON st1.asset_id = r1.asset_id AND st1.subtype_id = r1.subtype_id
  LEFT JOIN ranked r2 ON r2.commitment_id = cm.commitment_id AND r2.rk = 2
  LEFT JOIN wbg.labels al2 ON al2.label_set = 'assets' AND al2.label_id = r2.asset_id
  LEFT JOIN wbg.asset_subtypes st2 ON st2.asset_id = r2.asset_id AND st2.subtype_id = r2.subtype_id
  LEFT JOIN prc ON prc.commitment_id = cm.commitment_id
  LEFT JOIN comp ON comp.project_id = cm.project_id AND comp.component_number = fnd.component_number)"""


COMMITMENT_WHERE = """
  (%(country)s::text[] IS NULL OR x.country_name = ANY (%(country)s::text[])
     OR x.country_code = ANY (%(country)s::text[]))
  AND (%(region)s::text[] IS NULL OR x.region = ANY (%(region)s::text[]))
  AND (%(measure)s::text[] IS NULL OR x.label_set = ANY (%(measure)s::text[])
       OR x.measure_name = ANY (%(measure)s::text[]))
  AND (%(type)s::text[] IS NULL OR x.type_arr && %(type)s::text[]
       OR ('(no type)' = ANY (%(type)s::text[]) AND cardinality(x.type_arr) = 0))
  AND (%(asset)s::text[] IS NULL OR x.asset_arr && %(asset)s::text[]
       OR ('(no asset)' = ANY (%(asset)s::text[]) AND x.n_assets = 0))
  AND (%(asset_type)s::text[] IS NULL OR x.subtype_arr && %(asset_type)s::text[])
  AND (%(instrument)s::text[] IS NULL OR x.instrument = ANY (%(instrument)s::text[]))
  AND (%(family)s::text IS NULL OR %(family)s::text = ANY (string_to_array(x.family, '|')))"""


def commitment_params(family, filters, cohort=None):
    return dict(_filters(COMMITMENT_FILTERS, filters), family=family, cohort=cohort)


def families(q, cohort=None):
    """The families of measures that exist (climate, cloud_data, ...) and, under each, its
    measures with counts of projects and commitments (wbg.commitment_summary; paragraph groups
    included). A measure whose family is "a|b" has a row
    under both. One row per family and measure: family, label_set (the measure's id),
    measure_name, definition, measure_projects, measure_commitments (the projects with at least
    one commitment of the measure, and the commitments), family_projects, family_commitments (the
    same, over every measure of the family, each project and commitment counted once),
    family_measures (how many measures the family has). A measure with no family reads
    "(no family)". Largest family first, then by measure name."""
    return numbers(q(sql("""
        WITH m AS (
          SELECT DISTINCT ON (label_set) label_set, label_name, definition, family
          FROM wbg.labels WHERE label_set <> 'assets' AND is_active ORDER BY label_set, label_id),
        fam AS (
          SELECT trim(f.family) AS family, m.label_set, m.label_name, m.definition
          FROM m CROSS JOIN LATERAL unnest(string_to_array(
                 CASE WHEN coalesce(m.family, '') = '' THEN '(no family)' ELSE m.family END, '|'))
                 AS f(family)),
        a AS (
          SELECT DISTINCT a.label_set, a.commitment_id, a.project_id FROM wbg.commitment_summary a
          WHERE %(cohort)s::text IS NULL OR a.cohort_set = %(cohort)s::text)
        SELECT fam.family, fam.label_set, fam.label_name AS measure_name, fam.definition,
               (SELECT count(DISTINCT project_id) FROM a WHERE a.label_set = fam.label_set)
                 AS measure_projects,
               (SELECT count(DISTINCT commitment_id) FROM a WHERE a.label_set = fam.label_set)
                 AS measure_commitments,
               (SELECT count(DISTINCT project_id) FROM a JOIN fam f2 ON f2.label_set = a.label_set
                 WHERE f2.family = fam.family) AS family_projects,
               (SELECT count(DISTINCT commitment_id) FROM a JOIN fam f2 ON f2.label_set = a.label_set
                 WHERE f2.family = fam.family) AS family_commitments,
               count(*) OVER (PARTITION BY fam.family) AS family_measures
        FROM fam
        ORDER BY family_measures DESC, fam.family, fam.label_name"""), {"cohort": cohort}))


_COMMITMENT_COLUMNS = """
        x.commitment_id, x.project_id, x.project_name, x.country_name, x.country_code, x.region,
        x.is_regional, x.place, x.approval_fiscal_year, x.label_set, x.measure_name, x.family,
        x.commitment_label, x.commitment_key,
        array_to_string(x.type_arr, '; ') AS type_ids, array_to_string(x.type_name_arr, '; ') AS type_names,
        cardinality(x.type_arr) AS n_types, x.has_proposed_type,
        x.asset_id, x.asset_name, x.subtype_id, x.subtype_name,
        x.asset2_id, x.asset2_name, x.subtype2_id, x.subtype2_name, x.n_assets,
        x.instrument, x.asset_column,
        x.component_number, x.component_name, x.n_sentences, x.n_paragraphs, x.n_documents,
        x.first_document_date, x.linked_packages, x.strong_packages, x.next_package_date,
        x.best_link_level, x.best_link_rank"""


def commitment_detail(q, family=None, *, cohort=None, **filters):
    """One row per commitment (the commitment rule's grouping of a project's kept sentences for a
    measure: by asset type for an investment, by measure type for a policy or an investment with no
    asset, else by paragraph).

    Columns: commitment_id, project_id, project_name, country_name, country_code, region,
    is_regional, place (the country, or the region for a regional project), approval_fiscal_year,
    label_set (the measure's id), measure_name, family (may hold "a|b"), commitment_label (the asset
    and its type, the measure type, or 'Sentences of one paragraph'), commitment_key ('asset_type',
    'type' or 'paragraph': which key grouped it; 'paragraph' is a bucket, not a finding),
    type_ids / type_names (its tags: every type of its sentences, joined with "; "; empty when none),
    n_types, has_proposed_type (a type is a proposed "OTH." type), asset_id, asset_name,
    subtype_id, subtype_name (its main asset: its key's asset, else the one most of its sentences
    name), asset2_id, asset2_name, subtype2_id, subtype2_name (a second asset of its sentences, if
    any), n_assets (how many its sentences name in all), instrument ('investment', 'policy' or empty
    while not asked), asset_column (the asset's name, "A + B" for two; else 'none'; policy is not an asset,
    but a policy sentence can be about an asset and then carries it), component_number, component_name (the component most of its
    sentences sit under), n_sentences, n_paragraphs, n_documents, first_document_date,
    linked_packages (distinct packages linked to its sentences), strong_packages, next_package_date
    (the soonest next date of a linked package still to come), best_link_level ('strong',
    'type_and_component', 'type', 'component', 'asset' or empty), best_link_rank (1 to 5).

    family: only measures of that family. Filters (a value or a list): project, country (name or
    ISO code), region, measure (id or name), type (id; '(no type)' for none), asset (id;
    '(no asset)' for none), asset_type (an asset type's id), instrument, key, commitment_id."""
    p = commitment_params(family, filters, cohort)
    return numbers(q(sql("WITH" + COMMITMENT_CTES + "\nSELECT" + _COMMITMENT_COLUMNS + """
        FROM x WHERE""" + COMMITMENT_WHERE + """
        ORDER BY x.project_name, x.measure_name, x.commitment_key, x.commitment_label, x.commitment_id"""), p))


def commitment_sentences_detail(q, commitment_ids=None, family=None, *, cohort=None, **filters):
    """The sentences of commitments: those of `commitment_ids`, or, with none given, of the
    commitments the filters choose (the same family and filters as commitment_detail()). One row per
    commitment and sentence, in reading order (document date, page).

    Columns: commitment_id, project_id, project_name, country_name, region, place, label_set,
    measure_name, commitment_label, commitment_key, instrument and asset_column (the commitment's,
    as in commitment_detail()), unit_id (the sentence), paragraph_id, text, document_id,
    document_kind, document_title, document_date, page_number, pdf_url (the document with #page=,
    the link sentences() gives), section_title, component_number, component_name,
    sentence_instrument (this sentence's reading), asset_id, asset_name, subtype_id, subtype_name
    (its own best asset), type_ids, type_names (its own, joined with "; "), score_first,
    score_context, second_grade,
    posterior_probability, firmness."""
    if commitment_ids is not None:
        filters["commitment_id"] = list(dict.fromkeys(commitment_ids)) or ["-"]   # none asked: no rows
    p = commitment_params(family, filters, cohort)
    return numbers(q(sql("WITH" + COMMITMENT_CTES + """
        SELECT x.commitment_id, x.project_id, x.project_name, x.country_name, x.region, x.place,
               x.label_set, x.measure_name, x.commitment_label, x.commitment_key, x.instrument,
               x.asset_column,
               f.unit_id, f.paragraph_id, f.text, f.document_id, d.document_kind,
               d.title AS document_title, d.disclosure_date AS document_date,
               pa.page_from AS page_number,
               wbg.https(d.pdf_url) || CASE WHEN pa.page_from IS NOT NULL
                                            THEN '#page=' || pa.page_from ELSE '' END AS pdf_url,
               pa.section_title, f.component_number, pa.component_name,
               f.instrument AS sentence_instrument,
               ua.asset_id, coalesce(al.label_name, ua.asset_id) AS asset_name,
               ua.subtype_id, st.subtype_name,
               coalesce(array_to_string(f.type_ids_above_threshold, '; '), '') AS type_ids,
               coalesce((SELECT string_agg(coalesce(mt.type_name, t.id), '; ' ORDER BY t.id)
                         FROM unnest(f.type_ids_above_threshold) AS t(id)
                         LEFT JOIN wbg.measure_types mt ON mt.label_set = f.label_set
                              AND mt.label_id = f.label_id AND mt.type_id = t.id), '') AS type_names,
               f.score_first, f.score_context, f.second_grade,
               f.posterior_probability, f.firmness
        FROM x
        JOIN wbg.commitment_members a ON a.commitment_id = x.commitment_id
        JOIN wbg.measure_findings f ON f.label_set = a.label_set AND f.unit_id = a.unit_id
        LEFT JOIN wbg.paragraphs pa ON pa.paragraph_id = f.paragraph_id
        LEFT JOIN wbg.documents d ON d.document_id = f.document_id
        LEFT JOIN LATERAL (
          SELECT u.asset_id, nullif(u.subtype_id, '') AS subtype_id FROM wbg.unit_assets u
          WHERE u.unit_id = f.unit_id AND u.asset_level <> 'none' AND coalesce(u.asset_id, '') <> ''
          ORDER BY u.asset_rank LIMIT 1) ua ON true
        LEFT JOIN wbg.labels al ON al.label_set = 'assets' AND al.label_id = ua.asset_id
        LEFT JOIN wbg.asset_subtypes st ON st.asset_id = ua.asset_id AND st.subtype_id = ua.subtype_id
        WHERE""" + COMMITMENT_WHERE + """
        ORDER BY x.project_name, x.measure_name, x.commitment_key, x.commitment_label, x.commitment_id,
                 d.disclosure_date, pa.page_from, f.unit_id"""), p))


_SERVES = """
          AND (EXISTS (
                 SELECT 1 FROM x WHERE x.commitment_id = ANY (ac.commitment_arr)
                   AND (%(type)s::text[] IS NULL OR x.type_arr && %(type)s::text[]
                        OR ('(no type)' = ANY (%(type)s::text[]) AND cardinality(x.type_arr) = 0))
                   AND (%(asset_type)s::text[] IS NULL OR x.subtype_arr && %(asset_type)s::text[])
                   AND (%(instrument)s::text[] IS NULL OR x.instrument = ANY (%(instrument)s::text[]))))
"""


def _packages(q, family, linked_only, filters, cohort=None):
    p = _filters(PACKAGE_FILTERS, filters)
    p["cohort"] = cohort
    p["status"] = _statuses(p["status"])
    p["family"] = family
    p["commitment_id"] = p["key"] = None
    # A package's links are read inside the family, measure and instrument asked for (lk, ac): its
    # strength, level, sentences, commitments and measures are those of the links in view, so a package
    # that names one measure and only shares an asset with another is never shown as naming the other.
    # type, asset_type and instrument are of the commitments a package serves: it counts when it
    # serves one that meets them all (the commitments' own reading, built only when asked for). An
    # instrument alone needs no reading: lk and ac already keep only the links and commitments of that
    # instrument, so a package serves one exactly when ac holds one (building every commitment's
    # profile for that made the Overview's instrument filter take 9 to 11 s on 2026-12-02).
    by_commitment = any(p[k] for k in ("type", "asset_type"))
    serves = _SERVES if by_commitment else ("          AND ac.package_id IS NOT NULL\n" if p["instrument"] else "")
    df = numbers(q(sql("WITH" + (COMMITMENT_CTES + ",\n" if by_commitment else "") + """
        ml AS (
          SELECT DISTINCT ON (label_set) label_set, label_name, family FROM wbg.labels
          WHERE label_set <> 'assets' ORDER BY label_set, label_id),
        lk AS (
          SELECT cl.package_id, bool_or(cl.strength = 'strong') AS has_strong,
                 min(cl.level_rank) AS best_link_rank, bool_or(cl.package_cancelled) AS cancelled,
                 bool_or(cl.package_generic) AS generic,
                 max(cl.strong_p) FILTER (WHERE cl.strength = 'strong') AS strong_p,
                 count(DISTINCT cl.unit_id) AS n_sentences,
                 array_agg(DISTINCT cl.label_set) AS label_sets,
                 coalesce(array_agg(DISTINCT cl.label_set) FILTER (WHERE cl.strength = 'strong'), '{}')
                   AS strong_label_sets,
                 coalesce(array_agg(DISTINCT sa.a) FILTER (WHERE coalesce(sa.a, '') <> ''), '{}')
                   AS shared_arr
          FROM wbg.commitment_package_links cl
          LEFT JOIN LATERAL unnest(cl.shared_asset_ids) AS sa(a) ON true
          WHERE (%(family)s::text IS NULL OR EXISTS (
                   SELECT 1 FROM ml WHERE ml.label_set = cl.label_set
                     AND %(family)s::text = ANY (string_to_array(ml.family, '|'))))
            AND (%(measure)s::text[] IS NULL OR cl.label_set = ANY (%(measure)s::text[]))
            AND (%(instrument)s::text[] IS NULL OR EXISTS (
                   SELECT 1 FROM wbg.commitment_members sm JOIN wbg.commitments sc USING (commitment_id)
                   WHERE sm.project_id = cl.project_id AND sm.label_set = cl.label_set
                     AND sm.unit_id = cl.unit_id AND sc.instrument = ANY (%(instrument)s::text[])))
          GROUP BY cl.package_id),
        ac AS (
          SELECT y.package_id, array_agg(y.commitment_id ORDER BY y.commitment_id) AS commitment_arr,
                 array_agg(y.commitment_label ORDER BY y.commitment_id) AS label_arr
          FROM (SELECT DISTINCT cl.package_id, a.commitment_id, c.commitment_label
                FROM wbg.commitment_package_links cl
                JOIN wbg.commitment_members a ON a.project_id = cl.project_id AND a.label_set = cl.label_set
                                             AND a.unit_id = cl.unit_id
                JOIN wbg.commitments c ON c.commitment_id = a.commitment_id
                WHERE (%(family)s::text IS NULL OR EXISTS (
                         SELECT 1 FROM ml WHERE ml.label_set = cl.label_set
                           AND %(family)s::text = ANY (string_to_array(ml.family, '|'))))
                  AND (%(measure)s::text[] IS NULL OR cl.label_set = ANY (%(measure)s::text[]))
                  AND (%(instrument)s::text[] IS NULL OR c.instrument = ANY (%(instrument)s::text[]))) y
          GROUP BY y.package_id),
        pas AS (
          SELECT pa.package_id,
                 array_agg(pa.label_id ORDER BY coalesce(pa.posterior_probability, pa.probability) DESC,
                           pa.label_id) AS asset_arr,
                 array_agg(coalesce(l.label_name, pa.label_id)
                           ORDER BY coalesce(pa.posterior_probability, pa.probability) DESC, pa.label_id)
                   AS asset_name_arr
                 , coalesce(array_agg(pa.subtype_id) FILTER (WHERE coalesce(pa.subtype_id, '') <> ''), '{}')
                   AS subtype_arr
          FROM wbg.package_assets pa
          LEFT JOIN wbg.labels l ON l.label_set = 'assets' AND l.label_id = pa.label_id
          WHERE pa.has_asset
          GROUP BY pa.package_id)
        SELECT ps.package_id, pk.borrower_reference AS package_number, ps.project_id, h.project_name,
               h.country_name, h.country_code, h.region, h.is_regional,
               CASE WHEN h.is_regional THEN h.region ELSE h.country_name END AS place,
               ps.description_clean AS description, ps.component_number, ps.component_name,
               ps.category, ps.method_code, pk.method_name, pk.market_approach,
               ps.estimated_amount_usd, pk.actual_amount_usd, ps.contract_amount_usd,
               ps.planned_date, ps.revised_date, ps.due_date, ps.notice_date, ps.notice_deadline,
               ps.signed_date, ps.supplier, aw.supplier_country,
               pk.plan_document_id, pk.plan_disclosure_date, ps.in_latest_plan, ps.plan_status,
               ps.package_status, ps.next_date,
               CASE WHEN lk.has_strong THEN 'strong' WHEN lk.package_id IS NOT NULL THEN 'asset' END
                 AS link_strength,
               (ARRAY['strong', 'type_and_component', 'type', 'component', 'asset'])[lk.best_link_rank]
                 AS link_level, lk.best_link_rank AS link_rank,
               coalesce(lk.cancelled, false) AS is_cancelled, coalesce(lk.generic, false) AS is_generic,
               lk.strong_p, coalesce(lk.n_sentences, 0) AS n_sentences_linked,
               coalesce(cardinality(ac.commitment_arr), 0) AS n_commitments,
               coalesce(array_to_string(ac.commitment_arr, '; '), '') AS commitment_ids,
               coalesce(array_to_string(ac.label_arr, '; '), '') AS commitment_labels,
               coalesce(array_to_string(lk.strong_label_sets, '; '), '') AS measure_ids,
               coalesce((SELECT string_agg(ml.label_name, '; ' ORDER BY ml.label_name) FROM ml
                          WHERE ml.label_set = ANY (lk.strong_label_sets)), '') AS measure_names,
               coalesce(array_to_string(lk.label_sets, '; '), '') AS linked_measure_ids,
               coalesce((SELECT string_agg(ml.label_name, '; ' ORDER BY ml.label_name) FROM ml
                          WHERE ml.label_set = ANY (lk.label_sets)), '') AS linked_measure_names,
               pas.asset_arr[1] AS asset_id, pas.asset_name_arr[1] AS asset_name,
               coalesce(array_to_string(pas.asset_arr, '; '), '') AS asset_ids,
               coalesce(array_to_string(pas.asset_name_arr, '; '), '') AS asset_names,
               coalesce(array_to_string(pas.subtype_arr, '; '), '') AS asset_type_ids,
               coalesce(array_to_string(lk.shared_arr, '; '), '') AS shared_asset_ids
        FROM wbg.package_status ps
        JOIN wbg.packages pk ON pk.package_id = ps.package_id
        JOIN wbg.project_info i ON i.project_id = ps.project_id
        JOIN wbg.project_header h ON h.project_id = ps.project_id
        CROSS JOIN wbg.dashboard_settings s
        """ + ("JOIN" if linked_only else "LEFT JOIN") + """ lk ON lk.package_id = ps.package_id
        LEFT JOIN ac ON ac.package_id = ps.package_id
        LEFT JOIN pas ON pas.package_id = ps.package_id
        LEFT JOIN LATERAL (
          SELECT a.supplier_country FROM wbg.awards a
          WHERE a.package_id = ps.package_id AND a.signed_date IS NOT NULL
          ORDER BY a.signed_date DESC, a.award_id DESC LIMIT 1) aw ON true
        WHERE (i.is_ipf OR NOT s.ipf_only)
          AND (%(cohort)s::text IS NULL OR i.cohort_set = %(cohort)s::text)
          AND (%(project)s::text[] IS NULL OR ps.project_id = ANY (%(project)s::text[]))
          AND (%(package_id)s::text[] IS NULL OR ps.package_id = ANY (%(package_id)s::text[]))
          AND (%(country)s::text[] IS NULL OR h.country_name = ANY (%(country)s::text[])
               OR h.country_code = ANY (%(country)s::text[]))
          AND (%(region)s::text[] IS NULL OR h.region = ANY (%(region)s::text[]))
          AND (%(measure)s::text[] IS NULL OR lk.label_sets && %(measure)s::text[])
          AND (%(asset)s::text[] IS NULL OR pas.asset_arr && %(asset)s::text[]
               OR lk.shared_arr && %(asset)s::text[])
          AND (%(status)s::text[] IS NULL OR ps.package_status = ANY (%(status)s::text[]))
          AND (%(strength)s::text[] IS NULL OR
               (CASE WHEN lk.has_strong THEN 'strong' WHEN lk.package_id IS NOT NULL THEN 'asset' END)
                 = ANY (%(strength)s::text[]))
          AND (%(family)s::text IS NULL OR EXISTS (
                 SELECT 1 FROM ml WHERE ml.label_set = ANY (lk.label_sets)
                   AND %(family)s::text = ANY (string_to_array(ml.family, '|'))))
""" + serves + """
        ORDER BY lk.best_link_rank NULLS LAST, coalesce(ps.next_date, ps.due_date) NULLS LAST, h.project_name,
                 ps.package_id"""),
        p))
    df["stage"] = df["package_status"].map(stage)
    return df


def packages_detail(q, family=None, *, cohort=None, **filters):
    """One row per package linked to a commitment, with every procurement field the published
    tables hold, its project, its asset(s), its link, the measures it names and the commitments
    it serves; by its best link level, then soonest first (next date, else due date).

    Columns: package_id, package_number (the borrower's reference), project_id, project_name,
    country_name, country_code, region, is_regional, place, description, component_number,
    component_name, category, method_code, method_name, market_approach, estimated_amount_usd,
    actual_amount_usd, contract_amount_usd, planned_date, revised_date, due_date (the revised
    date where the plan prints one, else the planned), notice_date, notice_deadline, signed_date,
    supplier, supplier_country, plan_document_id, plan_disclosure_date, in_latest_plan,
    plan_status (the plan's own word), package_status (Planned, Overdue, Tendered, ...), next_date
    (set only while the package is still to come), link_strength ('strong': the package, asked
    alone, is about a measure; 'asset': only a shared asset; strong if any link is strong),
    link_level, link_rank (the best level of its links: strong 1, type_and_component 2, type 3,
    component 4, asset 5), is_cancelled (its plan status says cancelled), is_generic (its
    description is about running the project: project management, audit, vehicles and the like),
    strong_p (best strong-link probability), n_sentences_linked, n_commitments, commitment_ids,
    commitment_labels (joined with "; ", in the same order), measure_ids, measure_names (the
    measures its strong links name, "; " joined), asset_id, asset_name (an asset the package has,
    best first), asset_ids, asset_names ("; " joined, every asset it has), asset_type_ids (their
    types), shared_asset_ids (assets it shares with a linked sentence), stage (as packages()).

    family: only packages linked to a measure of that family. Filters (a value or a list):
    project, country (name or ISO code), region, measure (id; any link), asset (id; the package's
    or a shared one), status (a package status or a stage such as 'Coming up'), strength
    ('strong', 'asset'), package_id, and, of the commitments it serves (it counts when one meets all
    that are given), type, asset_type, instrument."""
    return _packages(q, family, True, filters, cohort)
