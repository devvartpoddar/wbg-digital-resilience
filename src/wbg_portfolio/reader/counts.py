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
    countries = df.loc[~df["is_regional"].fillna(False).astype(bool), "country_code"].dropna()
    buckets = int((df["commitment_key"] == "paragraph").sum())
    return {"commitments": len(df), "keyed_commitments": len(df) - buckets, "paragraph_groups": buckets,
            "projects": df["project_id"].nunique(),
            "countries": countries.nunique(), "measures": df["label_set"].nunique(),
            "linked_share": float((df["stage"] != "No package linked").mean())}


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
