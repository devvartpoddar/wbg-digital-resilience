"""The counts and settings the About page prints (docs/method/dashboards.md). The groups that count
the whole store are read from wbg.about_counts, which a publish writes (src/wbg_portfolio/publish/views.py
store_about); the cheap groups are counted live; the thresholds are the publish's copy of the control
panel (wbg.dashboard_settings). A value the store does not hold is None, never a stand-in. Read only."""
import pandas as pd

from wbg_portfolio.reader import lists
from wbg_portfolio.shared import db


# The cheap groups, counted live each time the page is read; the rest are a publish's (wbg.about_counts).
_LIVE = {
    "labels": """
        SELECT (SELECT count(DISTINCT label_set) FROM wbg.labels WHERE label_set <> 'assets' AND is_active) AS measures,
               (SELECT count(*) FROM wbg.labels WHERE label_set = 'assets' AND is_active) AS assets,
               (SELECT count(*) FROM wbg.measure_types WHERE type_name NOT LIKE 'OTH.%%') AS types_defined,
               (SELECT count(*) FROM wbg.measure_types WHERE type_name LIKE 'OTH.%%') AS types_proposed,
               (SELECT count(*) FROM wbg.measure_types) AS types""",
    "as_of": "SELECT loaded_at::date AS loaded FROM wbg.data_as_of LIMIT 1",
    # kept sentences by how many measures keep them: the About page's limitation on sentences under many
    "overlap": """
        WITH k AS (SELECT unit_id, count(DISTINCT label_set) AS n FROM wbg.commitment_units GROUP BY unit_id)
        SELECT count(*) FILTER (WHERE n >= 3) AS under_three_or_more, count(*) AS kept,
               round(100.0 * count(*) FILTER (WHERE n >= 3) / nullif(count(*), 0), 1) AS share_pct FROM k""",
    # the decision model's version the published findings were answered by (one row per model served)
    "models": """
        SELECT string_agg(DISTINCT model_served, ', ' ORDER BY model_served) AS decision
        FROM wbg.measure_findings WHERE coalesce(model_served, '') <> ''""",
}

# The sectors whose investment projects make up the sectoral set, by name (projects.sector, "a|b").
_SECTORS = """
    SELECT DISTINCT trim(s) AS sector
    FROM wbg.projects p, unnest(string_to_array(p.sector, '|')) AS s
    WHERE p.cohort_set = 'sectoral' AND trim(s) <> '' ORDER BY 1"""


# The thresholds the page quotes, read from the copy the last publish took (wbg.dashboard_settings), so
# they are the ones the published data was made with: {panel setting: column}. floor.default is only
# the cut the evaluation reads a first-pass score at; the commitment is the band rule, so band.low and
# band.context are given too.
FLOORS = {"floor.default": "floor_default", "floor.types": "floor_types", "asset.floor": "asset_floor",
          "link.asset_yes": "link_asset_yes", "link.strong_yes": "package_link_min_probability",
          "band.low": "band_low", "band.context": "band_context",
          "band.second_grade": "band_second_grade", "digital.floor": "digital_floor"}
# The models the publish names (wbg.dashboard_settings), beside the decision model the findings record:
# {name in about()["models"]: column}.
MODELS = {"embedding": "embedding_model", "embedding_dimensions": "embedding_dimensions", "chat": "chat_model"}


def about(q):
    """The counts and settings the About page prints, each group read by its own statement:
    {group: {name: value}}. A statement that fails raises: a page that silently leaves a count out
    reads as a count of zero. Every count is of the projects that count (wbg.counted_projects) and
    their documents. The thresholds and the embedding and chat models are the published copy's (FLOORS,
    MODELS); the decision model is the findings' own; sectors is the sectoral set's sectors by name."""
    row = q(lists.sql("SELECT " + ", ".join([*FLOORS.values(), *MODELS.values()]) + " FROM wbg.dashboard_settings"),
            None).iloc[0]
    out = {"floors": {key: float(row[col]) for key, col in FLOORS.items()}}
    named = {key: (None if pd.isna(row[col]) else row[col]) for key, col in MODELS.items()}
    out.update({g: dict(c or {}) for g, c in q(lists.sql("SELECT grp, counts FROM wbg.about_counts"), None)
                .itertuples(index=False)})
    for name, statement in _LIVE.items():
        df = q(lists.sql(statement), None)
        out[name] = {} if df.empty else {k: (None if pd.isna(v) else v) for k, v in df.iloc[0].items()}
    out["models"] = {**named, **out["models"]}
    g = q(f"SELECT count(*) AS graded_sentences FROM {db.STORE}.grades WHERE kind = 'measure'", None)
    out["grades"] = {"graded_sentences": int(g.iloc[0, 0])}
    out["sectors"] = q(lists.sql(_SECTORS), None)["sector"].tolist()
    p = out.get("projects") or {}
    parts = [p.get(k) for k in ("cohort", "with_document", "not_approved", "other_instrument")]
    # the cohort's projects with no document found: neither read, nor waiting for approval, nor another instrument
    p["no_document_found"] = None if None in parts else parts[0] - parts[1] - parts[2] - parts[3]
    return out


def strength_levels(floors):
    """How far a sentence's first-pass probability sits in the band rule, in the published thresholds
    (about()["floors"]): ((at or above, bars, words), ...), highest first. The strength marker beside a
    sentence reads this, so it moves with the panel at the next publish."""
    low, context = floors["band.low"], floors["band.context"]
    return ((context, 3, f"probability {context:.2f} or more"),
            (low, 2, f"probability {low:.2f} to {context:.2f}"),
            (0.0, 1, f"probability below {low:.2f}"))


def strength(p, levels):
    """(bars, words) for probability p under strength_levels; None when p is missing."""
    if p is None or pd.isna(p):
        return None
    return next((bars, words) for at, bars, words in levels if p >= at)
