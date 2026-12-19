"""The little the app computes on top of the lists it has read: the headline, the counts behind a
chart and the board, all in memory on the one frame of commitments, so every number on a page
agrees with the others (docs/method/dashboards.md). No query."""
import pandas as pd

from wbg_portfolio.reader import lists


# ---------------------------------------------------------------- on the frame

def headline(df):
    """The numbers at the top of a page, from a frame of commitments. commitments counts every row,
    paragraph groups included; keyed_commitments those grouped by an asset type or a measure type,
    paragraph_groups the buckets of sentences with nothing else to group them by."""
    if df.empty:
        return {"commitments": 0, "keyed_commitments": 0, "paragraph_groups": 0, "projects": 0, "countries": 0,
                "measures": 0, "linked_share": None}
    buckets = int((df["commitment_key"] == "paragraph").sum())
    return {"commitments": len(df), "keyed_commitments": len(df) - buckets, "paragraph_groups": buckets,
            "projects": df["project_id"].nunique(),
            "countries": countries(df), "measures": df["label_set"].nunique(),
            "linked_share": linked_share(df, "commitments")}


def countries(df):
    """The countries of a frame of commitments or projects; a regional project has none."""
    return int(df.loc[~df["is_regional"].fillna(False).astype(bool), "country_code"].dropna().nunique())


def n_in_unit(df, unit):
    """How many df holds in the unit the page counts in: its commitments (rows), or its projects once each."""
    return int(df["project_id"].nunique()) if unit == "projects" else len(df)


def n_projects(frame):
    """How many projects a frame holds, each once: the N of "of N projects read" (frame: lists.projects, or
    part of it, or counts.by_project's)."""
    return int(frame["project_id"].nunique())


def n_commitments(df):
    """How many commitments a frame of commitments holds (one row each)."""
    return len(df)


def n_sentences(sent):
    """How many sentences a frame of drill_sentences holds (one row per project and sentence)."""
    return len(sent)


def n_packages(pk):
    """How many packages a frame of packages_detail holds (one row each)."""
    return len(pk)


def n_distinct(names):
    """How many different names a list holds (the measures of a project, the types of a card)."""
    return len(set(names))


def places(df):
    """How many places (countries, or the region of a regional project) a frame of commitments is in."""
    return int(df["place"].nunique())


def regional(df, unit):
    """What df holds, in the unit, in regional projects (no single country, so not on the map)."""
    return n_in_unit(df[df["is_regional"].fillna(False).astype(bool)], unit)


def without_approval_year(df, unit):
    """What df holds, in the unit, with no approval year."""
    return n_in_unit(df[df["approval_fiscal_year"].isna()], unit)


def measures_in(family_table, family=None):
    """How many measures a family holds (every family's when family is None), from lists.families: each
    measure once, whichever families it is in."""
    rows = family_table if not family else family_table[family_table["family"] == family]
    return int(rows["label_set"].nunique())


def instrument_n(df, instrument, unit):
    """What df holds, in the unit, made for one instrument ('investment' or 'policy')."""
    return n_in_unit(lists.of_instrument(df, instrument), unit)


def undated(pk):
    """How many linked packages of pk have no date (lists.package_dates)."""
    return int(pk["date"].isna().sum())


def instruments(df):
    """(investment, policy): the commitments of df made for each instrument."""
    return tuple(int((df["instrument"] == i).sum()) for i in (lists.INVESTMENT, lists.POLICY))


def linked_share(df, unit):
    """The one definition of the share with a linked package: of the commitments, or of the projects with a
    commitment (a project counts when any of its commitments has a package). None for an empty frame."""
    linked, total = linked_count(df, unit)
    return None if not total else linked / total


def linked_count(df, unit):
    """(with a linked package, of all) in the unit: commitments, or projects with a commitment (a project
    counts as linked when any of its commitments has a package)."""
    linked = df["stage"] != lists.NO_LINK
    if unit == "projects":
        return int(df.loc[linked, "project_id"].nunique()), int(df["project_id"].nunique())
    return int(linked.sum()), len(df)


def split_counts(df, by, unit):
    """Investment and policy per value of the column by, in the unit given: {value: (investment, policy)}.
    Counting projects, a project with both counts in both."""
    if df.empty:
        return {}
    t = tally(df, by, "instrument", unit=unit)
    out = {}
    for r in t.itertuples(index=False):
        inv, pol = out.get(getattr(r, by), (0, 0))
        n = int(r.n)
        out[getattr(r, by)] = (inv + n, pol) if r.instrument == lists.INVESTMENT else (inv, pol + n)
    return out


def project_names(df):
    """{project_id: its name}, with the place added where two projects share a name."""
    d = df.drop_duplicates("project_id")
    twice = d["project_name"].duplicated(keep=False)
    return {r.project_id: (f"{r.project_name} · {r.place}" if t else r.project_name)
            for r, t in zip(d.itertuples(), twice)}


def by_project(df):
    """One row per project of a frame of commitments: project_id, project_name, place, commitments,
    investment, policy, measures (sorted names); most commitments first, then by name."""
    cols = ["project_id", "project_name", "place", "commitments", "investment", "policy", "measures"]
    if df.empty:
        return pd.DataFrame(columns=cols)
    g = (df.assign(_inv=df["instrument"] == lists.INVESTMENT, _pol=df["instrument"] == lists.POLICY)
           .groupby(["project_id", "project_name", "place"], dropna=False)
           .agg(commitments=("commitment_id", "size"), investment=("_inv", "sum"), policy=("_pol", "sum"),
                measures=("measure_name", lambda v: sorted(set(v))))
           .reset_index())
    return g.sort_values(["commitments", "project_name"], ascending=[False, True]).reset_index(drop=True)[cols]


def by_type(df):
    """Commitments and projects per type of a frame of commitments: type_name, commitments, projects."""
    return (df.groupby("type_name").agg(commitments=("commitment_id", "size"), projects=("project_id", "nunique"))
              .reset_index())


def drill_sentences(sent):
    """One row per project and sentence of the sentences behind a click (sentences() merged with the
    commitments' project_id, measure_name, type_name, asset_name, stage, instrument), strongest first: a
    sentence behind several commitments is shown once with every measure, type, asset and instrument it
    carries, under its most pressing stage (lists.STAGE_URGENCY)."""
    order = {s: i for i, s in enumerate(lists.STAGE_URGENCY)}
    return (sent.sort_values("posterior_probability", ascending=False)
                .groupby(["project_id", "text"], sort=False)
                .agg(measures=("measure_name", lambda v: sorted(set(v))),
                     types=("type_name", lambda v: sorted(set(v))),
                     assets=("asset_name", lambda v: sorted(set(v))),
                     instruments=("instrument", lambda v: sorted({x for x in v if pd.notna(x) and x})),
                     stage=("stage", lambda v: min(v, key=lambda s: order.get(s, len(order)))),
                     p=("posterior_probability", "max"), page_number=("page_number", "first"),
                     pdf_url=("pdf_url", "first"), document_kind=("document_kind", "first"),
                     document_date=("document_date", "first"))
                .reset_index().sort_values("p", ascending=False).reset_index(drop=True))


def strongest_by(evidence, col):
    """The strongest sentence for each value of col (evidence: sentences merged with col), one row each."""
    return evidence.sort_values("posterior_probability", ascending=False).drop_duplicates(col)


# ---------------------------------------------------------------- linked packages

def coming_up(pk):
    """The linked packages still ahead (the reader's is_still_ahead: Planned or Tendered with a next date),
    soonest first. pk is packages_detail's frame with package_dates."""
    return pk[pk["is_still_ahead"].fillna(False).astype(bool)].sort_values(["date", "project_name"]).reset_index(drop=True)


def coming_counts(pk):
    """Of the linked packages at the stage Coming up: those still ahead, those not ahead that carry a date
    (past their planned date or bid deadline with no contract recorded) and those with no date."""
    c = pk[pk["stage"] == lists.COMING_UP]
    ahead = c["is_still_ahead"].fillna(False).astype(bool)
    return {"ahead": int(ahead.sum()), "past": int((~ahead & c["date"].notna()).sum()),
            "undated": int((~ahead & c["date"].isna()).sum())}


def count(df, *by):
    """Commitments per value of the columns given, largest first (every row of the frame: paragraph
    groups included unless the frame was filtered on commitment_key)."""
    if df.empty:
        return pd.DataFrame(columns=[*by, "commitments"])
    return (df.groupby(list(by), dropna=False).size().rename("commitments").reset_index()
              .sort_values(["commitments", *by], ascending=[False, *[True] * len(by)])
              .reset_index(drop=True))


def sentences_by(df, sentences, col):
    """Distinct sentences behind a frame of commitments, per value of col, most first: columns col,
    sentences. A sentence that sits in two of a value's commitments (two measures, two types) counts
    once, which a sum of the commitments' own `sentences` column does not do. sentences is
    sentences()'s frame; a sentence is told apart by its project and its text."""
    if df.empty or sentences.empty:
        return pd.DataFrame(columns=[col, "sentences"])
    s = sentences[["commitment_id", "text"]].merge(df[["commitment_id", "project_id", col]], on="commitment_id")
    return (s.drop_duplicates(["project_id", "text", col]).groupby(col, dropna=False).size()
             .rename("sentences").reset_index()
             .sort_values(["sentences", col], ascending=[False, True]).reset_index(drop=True))


def sentence_total(df, sentences):
    """Distinct sentences behind a frame of commitments, each counted once (told apart by project and text):
    the base of sentences_by's counts."""
    if df.empty or sentences.empty:
        return 0
    s = sentences[["commitment_id", "text"]].merge(df[["commitment_id", "project_id"]], on="commitment_id")
    return len(s.drop_duplicates(["project_id", "text"]))


UNITS = ("commitments", "projects")
# Columns that say something about a project, not about one commitment: a
# share of projects grouped by one of these is taken of the projects with
# the same value.
PROJECT_COLUMNS = ("place", "region", "country_code", "country_name", "approval_fiscal_year",
                   "cohort_set")


def tally(df, *by, unit="commitments", base=None):
    """Commitments, or projects, per value of the columns given, largest
    first: columns *by, n, of, share.

    unit 'commitments' counts rows; 'projects' counts each project once per
    group however many commitments it has there, so the groups do not add
    up to the number of projects. base is a frame of projects (projects(),
    or part of it): with it, `of` is how many base projects the group could
    have held (those sharing the group's project columns, e.g. its region;
    every base project when the group is by measure, asset, type or stage)
    and share is n / of. Without a base, or when counting commitments, of
    and share are empty."""
    cols = [*by, "n", "of", "share"]
    if df.empty:
        return pd.DataFrame(columns=cols)
    g = df.groupby(list(by), dropna=False)
    out = (g["project_id"].nunique() if unit == "projects" else g.size()).rename("n").reset_index()
    out["of"], out["share"] = float("nan"), float("nan")
    if unit == "projects" and base is not None and len(base):
        keys = [c for c in by if c in PROJECT_COLUMNS and c in base.columns]
        if keys:
            size = (base.groupby(keys, dropna=False)["project_id"].nunique().rename("_of").reset_index())
            out = out.merge(size, on=keys, how="left")
            out["of"] = out.pop("_of")
        else:
            out["of"] = base["project_id"].nunique()
        out["share"] = out["n"] / out["of"]
    return (out.sort_values(["n", *by], ascending=[False, *[True] * len(by)])
               .reset_index(drop=True)[cols])


def board(df):
    """The board of where each project stands: one row per stage and project,
    with its commitments and types, in STAGES order then most commitments."""
    if df.empty:
        return pd.DataFrame(columns=["stage", "project_id", "project_name", "place", "commitments", "types"])
    g = (df.groupby(["stage", "project_id", "project_name", "place"], dropna=False)
           .agg(commitments=("commitment_id", "size"),
                types=("type_name", lambda t: sorted({x for x in t if x != lists.NO_TYPE})))
           .reset_index())
    g["order"] = g["stage"].map({s: i for i, s in enumerate(lists.STAGES)})
    return (g.sort_values(["order", "commitments", "project_name"], ascending=[True, False, True])
             .drop(columns="order").reset_index(drop=True))
