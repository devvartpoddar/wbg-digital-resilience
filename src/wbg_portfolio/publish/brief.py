"""Where things stand: the session brief (what is true in the store right now, for a person or
an agent starting work; printed by ./wbg_portfolio status after the release lines)."""
import os

from wbg_portfolio.shared import db
from wbg_portfolio.shared import labels
from wbg_portfolio.shared import control_panel
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.shared.cohort import included_projects
from wbg_portfolio.shared.paths import main_checkout



def _n(conn, sql, params=()):
    """The row, or None when a table it reads is not made yet (a store never published); any other
    error is raised, so a broken query never reads as an empty store."""
    import psycopg
    try:
        return db.one(conn, sql, params)
    except psycopg.errors.UndefinedTable:
        conn.rollback()
        return None


def _rows(conn, sql):
    """The rows, or none when a table it reads is not made yet (as _n)."""
    import psycopg
    try:
        return db.rows(conn, sql)
    except psycopg.errors.UndefinedTable:
        conn.rollback()
        return []


def brief(data=None):
    lines = []
    try:
        conn = db.connect()
    except Exception as exc:                          # noqa: BLE001
        return [f"postgres: not reachable ({str(exc)[:80]})"]
    with conn:
        S, T = db.SCHEMA, db.STORE
        sets = [n for n in labels.label_sets() if n != Q.ASSETS]
        off = [n for n in labels.label_sets(include_inactive=True) if n not in sets and n != Q.ASSETS]
        try:
            lines.append(f"cohort:   {len(included_projects()):,} included project(s) (inputs/config/cohort.csv), "
                         f"the scope of fetching and of every paid question")
        except OSError:
            lines.append("cohort:   file not found")
        lines.append(f"measures: {len(sets)} active ({', '.join(sets)})" + (f"; off: {', '.join(off)}" if off else ""))
        for kind, n, n_sets in _rows(conn, f"SELECT kind, count(*), count(DISTINCT label_set) FROM {S}.scores "
                                           "GROUP BY kind ORDER BY kind"):
            lines.append(f"scores:   {kind:<14} {n:>9,} rows, {n_sets} set(s)")
        r = _n(conn, f"SELECT count(*) FILTER (WHERE kind = 'measure_ctx' AND score >= %s), "
                     f"count(*) FILTER (WHERE kind = 'measure_ctx') FROM {S}.scores",
               (float(control_panel.require("band.context")),))
        if r and r[1]:
            lines.append(f"band:     {r[1]:,} pair(s) given a second look, {r[0]:,} with a context score "
                         f"at band.context or more")
        r = _n(conn, f"SELECT count(*), count(DISTINCT model) FROM {T}.answers")
        if r:
            lines.append(f"answers:  {r[0]:,} stored, {r[1]} model(s)")
        rows = _n(conn, f"SELECT string_agg(kind || ' ' || n, ', ' ORDER BY kind) FROM "
                        f"(SELECT kind, count(*) n FROM {T}.grades GROUP BY kind) g")
        lines.append(f"grades:   {rows[0] if rows and rows[0] else 'none'}")
        r = _n(conn, f"SELECT count(*), max(fitted_at)::date FROM {T}.fits")
        if r:
            lines.append(f"fits:     {r[0]} layer(s) or gate(s)" + (f", latest {r[1]}" if r[1] else ""))
        r = _n(conn, f"SELECT coalesce(sum(cost_usd), 0), coalesce(sum(cost_usd) FILTER (WHERE at > now() - interval '7 days'), 0), "
                     f"count(*) FROM {T}.spend")
        if r:
            lines.append(f"spend:    US${float(r[0]):.2f} in all, US${float(r[1]):.2f} this week, {r[2]} step(s)")
        r = _n(conn, f"SELECT max(loaded_at) FROM {S}.loads WHERE table_name = 'measure_findings'")
        lines.append(f"publish:  {r[0].strftime('%Y-%m-%d %H:%M') if r and r[0] else 'never'}")
        r = _n(conn, f"SELECT count(*) FILTER (WHERE strength = 'strong'), count(*) FILTER (WHERE strength = 'asset') "
                     f"FROM {S}.commitment_package_links")
        if r and (r[0] or r[1]):
            lines.append(f"links:    {r[0]:,} strong, {r[1]:,} asset-level (sentence x package)")
        r = _n(conn, f"SELECT count(*) FILTER (WHERE component_matched_by = 'plan_pdf'), "
                     f"count(*) FILTER (WHERE amount_source = 'plan_pdf'), count(*) FROM {S}.packages")
        if r and r[2]:
            lines.append(f"plan pdf: {r[0]:,} of {r[2]:,} packages gained a component and {r[1]:,} an "
                         f"estimated amount from the plan PDF (docs/method/procurement.md 3.4)")
        r = _n(conn, f"SELECT (SELECT count(*) FROM {S}.commitments), (SELECT count(*) FROM {S}.commitment_summary)")
        if r and r[0] is not None:
            lines.append(f"commitments: {r[0]:,} made at publish ({S}.commitments), {r[1]:,} on the dashboards "
                         f"({S}.commitment_summary)")
        rows = _n(conn, f"SELECT string_agg(label_set, ', ' ORDER BY written_at DESC) FROM {S}.scratch_sets")
        if rows and rows[0]:
            lines.append(f"scratch:  {rows[0]} (./wbg_portfolio try --list)")
    try:                                              # openrouter.key() finds the key in the main checkout
        from wbg_portfolio.shared import openrouter
        key = "present" if openrouter.key() else (
            f"not found: set ${openrouter.KEY_VAR} or {os.path.join(main_checkout(), openrouter.KEY_FILE)}")
    except SystemExit as exc:                         # world-readable: say so, do not guess
        key = str(exc)
    lines.append(f"key:      {key}")
    lines.append("read:     docs/methodology.md, then the docs/method/ file for what you change; "
                 ".agents/skills/wbg/SKILL.md says how to explore")
    return lines
