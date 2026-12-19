"""The counts the About page prints on its pipeline figure (docs/method/dashboards.md). The groups
that count the whole store are read from wbg.about_counts, which a publish writes
(src/wbg_portfolio/publish/views.py store_about); the cheap groups are counted live; the thresholds
are the publish's copy of the control panel (wbg.dashboard_settings). Read only."""
import pandas as pd

from wbg_portfolio.publish import views
from wbg_portfolio.reader import lists
from wbg_portfolio.shared import db


# The cheap groups, counted live each time the page is read; the rest are a publish's
# (views.ABOUT_COUNTS, read from wbg.about_counts).
_LIVE = {
    "labels": """
        SELECT (SELECT count(DISTINCT label_set) FROM wbg.labels WHERE label_set <> 'assets' AND is_active) AS measures,
               (SELECT count(*) FROM wbg.labels WHERE label_set = 'assets' AND is_active) AS assets,
               (SELECT count(*) FROM wbg.measure_types WHERE type_name NOT LIKE 'OTH.%%') AS types_defined,
               (SELECT count(*) FROM wbg.measure_types WHERE type_name LIKE 'OTH.%%') AS types_proposed""",
    "as_of": "SELECT loaded_at::date AS loaded FROM wbg.data_as_of LIMIT 1",
    "settings": """
        SELECT s.package_link_min_probability AS link_floor
        FROM wbg.dashboard_settings s""",
}


# The thresholds the page quotes, read from the copy the last publish took (wbg.dashboard_settings), so
# they are the ones the published data was made with: {panel setting: column}. floor.default is only
# the cut the evaluation reads a first-pass score at; the commitment is the band rule, so band.low and
# band.context are given too.
FLOORS = {"floor.default": "floor_default", "floor.types": "floor_types", "asset.floor": "asset_floor",
          "link.asset_yes": "link_asset_yes", "band.low": "band_low", "band.context": "band_context",
          "band.second_grade": "band_second_grade", "digital.floor": "digital_floor"}


def about(q):
    """The counts the About page prints on its pipeline figure, each group
    read by its own statement: {group: {name: value}}. A statement that fails
    raises: a page that silently leaves a count out reads as a count of zero.
    Every count is of the projects that count (wbg.counted_projects) and their
    documents. The thresholds the page quotes are the published copy's (FLOORS)."""
    out = {}
    row = q(lists.sql("SELECT " + ", ".join(FLOORS.values()) + " FROM wbg.dashboard_settings"), None).iloc[0]
    out["floors"] = {key: float(row[col]) for key, col in FLOORS.items()}
    stored = {}
    # a store published before the table existed counts every group live
    if q(lists.sql("SELECT to_regclass('wbg.about_counts') IS NOT NULL AS ok"), None).iloc[0, 0]:
        stored = {g: c for g, c in q(lists.sql("SELECT grp, counts FROM wbg.about_counts"), None).itertuples(index=False)}
    for name, sql in {**views.ABOUT_COUNTS, **_LIVE}.items():
        if name in stored and name in views.ABOUT_COUNTS:
            out[name] = dict(stored[name] or {})
            continue
        df = q(lists.sql(sql), None)
        out[name] = {} if df.empty else {k: (None if pd.isna(v) else v) for k, v in df.iloc[0].items()}
    g = q(f"SELECT count(*) AS graded_sentences FROM {db.STORE}.grades WHERE kind = 'measure'", None)
    out["grades"] = {"graded_sentences": int(g.iloc[0, 0])}
    return out
