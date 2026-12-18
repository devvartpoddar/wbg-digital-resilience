"""Where things stand: the session brief (what is true in the store right now, for a person or
an agent starting work; printed by ./wbg_portfolio status after the release lines), and the
summary (one row per selected project from the cleaned tables; ./wbg_portfolio summary)."""
import datetime, os
from collections import Counter, defaultdict

from wbg_portfolio.shared import db
from wbg_portfolio.shared import labels
from wbg_portfolio.shared import control_panel
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.decide.corpus import included_projects
from wbg_portfolio.shared.files import read_csv
from wbg_portfolio.shared.paths import data_root, main_checkout, where
from wbg_portfolio.shared.selection import select

# The plan statuses the summary counts as still to come.
UPCOMING = ("Pending", "Pending Implementation", "Under Review", "Planned")


def _n(conn, sql, params=()):
    try:
        return db.one(conn, sql, params)
    except Exception:                                 # noqa: BLE001  a table not yet made
        conn.rollback()
        return None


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
        for kind in ("asset", "asset_second", "asset_subtype", "measure", "measure_ctx", "measure_second",
                     "digital", "policy", "type", "package_asset", "package_asset_second",
                     "package_asset_subtype", "package_measure", "scratch"):
            r = _n(conn, f"SELECT count(*), count(DISTINCT label_set) FROM {S}.scores WHERE kind = %s", (kind,))
            if r and r[0]:
                lines.append(f"scores:   {kind:<14} {r[0]:>9,} rows, {r[1]} set(s)")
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
        r = _n(conn, f"SELECT count(*) FILTER (WHERE strength = 'strong'), count(*) FILTER (WHERE strength = 'asset'), "
                     f"(SELECT count(*) FROM {S}.commitments) FROM {S}.commitment_package_links")
        if r and (r[0] or r[1] or r[2]):
            lines.append(f"links:    {r[0]:,} strong, {r[1]:,} asset-level (sentence x package); {r[2]:,} commitments")
        r = _n(conn, f"SELECT count(*) FILTER (WHERE component_matched_by = 'plan_pdf'), "
                     f"count(*) FILTER (WHERE amount_source = 'plan_pdf'), count(*) FROM {S}.packages")
        if r and r[2]:
            lines.append(f"plan pdf: {r[0]:,} of {r[2]:,} packages gained a component and {r[1]:,} an "
                         f"estimated amount from the plan PDF (docs/method/procurement.md 3.4)")
        r = _n(conn, f"SELECT count(*) FROM {S}.commitments")
        if r and r[0] is not None:
            lines.append(f"dashboards: {r[0]:,} commitments")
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


# ------------------------------------------------------------------ the summary

def _in(sel, ids):
    want = set(sel.ids)
    return any(p in want for p in (ids or "").split("|"))


def tables(sel=None, data=None, text=False):
    """The cleaned tables, cut to the selection, as lists of rows (dicts).

    projects, documents, paragraphs, sentences, components, packages,
    superseded_packages, notices, awards. With text=True each paragraph also carries its text (the
    tables themselves store offsets, not text)."""
    data = data or data_root()
    sel = sel if sel is not None else select()
    # A document belongs to the projects its parts belong to
    # (document_parts.csv): its listing, or, for a combined appraisal
    # document, the operations its data sheets name.
    owners = defaultdict(list)
    for r in read_csv(where(data, "appraisal", "document_parts.csv")):
        for p in r["project_ids"].split("|"):
            if p not in owners[r["doc_id"]]:
                owners[r["doc_id"]].append(p)
    docs = [dict(r, listed_project_ids=r["project_ids"],
                 project_ids="|".join(sorted(owners[r["doc_id"]])) if owners.get(r["doc_id"])
                 else r["project_ids"])
            for r in read_csv(where(data, "documents"))]
    out = {
        "projects": [r for r in read_csv(where(data, "projects")) if r["project_id"] in sel],
        "documents": [r for r in docs if _in(sel, r["project_ids"])],
        "paragraphs": [r for r in read_csv(where(data, "appraisal", "paragraphs.csv"))
                       if _in(sel, r["project_ids"])],
        "components": [r for r in read_csv(where(data, "appraisal", "components.csv"))
                       if _in(sel, r["project_ids"])],
    }
    # By paragraph, not document: a shared document's other parts belong to
    # other projects.
    paras = {r["paragraph_id"] for r in out["paragraphs"]}
    out["sentences"] = [r for r in read_csv(where(data, "appraisal", "sentences.csv"))
                        if r["paragraph_id"] in paras]
    for name in ("packages", "superseded_packages", "notices", "awards"):
        out[name] = [r for r in read_csv(where(data, "procurement", f"{name}.csv"))
                     if r["project_id"] in sel]
    if text:
        cache = {}
        for r in out["paragraphs"]:
            d = r["doc_id"]
            if d not in cache:
                with open(where(data, "text", f"{d}.txt"), encoding="utf-8") as fh:
                    cache[d] = fh.read()
            r["text"] = cache[d][int(r["char_start"]):int(r["char_end"])]
    return out


def _amount(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def summary(sel=None, data=None, today=None, t=None):
    """One row per selected project: what the store holds and where it stands.

    Documents and the latest appraisal-side disclosure; components and their
    cost; the latest procurement plan; packages by STEP status; what is still
    to come (Pending, Pending Implementation, Under Review, Planned) with its
    estimated value, how many are planned for a date already past, and the
    next planned date; notices, and those still open
    (deadline today or later); signed contracts and their value. Dates are
    ISO; amounts are US dollars as the plans and the awards interface give
    them. A project with no procurement plan has blank plan columns."""
    data = data or data_root()
    sel = sel if sel is not None else select()
    today = today or datetime.date.today().isoformat()
    t = t or tables(sel, data)
    by = defaultdict(lambda: defaultdict(list))
    for name in ("documents", "components"):
        for r in t[name]:
            for p in r["project_ids"].split("|"):
                by[p][name].append(r)
    for name in ("packages", "notices", "awards"):
        for r in t[name]:
            by[r["project_id"]][name].append(r)
    rows = []
    for c in sel.rows:
        p = c["project_id"]
        g = by[p]
        docs = g["documents"]
        kinds = Counter(d["doc_kind"] for d in docs)
        comps = _latest_components(g["components"])
        pk = g["packages"]
        statuses = Counter(r["status"] for r in pk)
        up = [r for r in pk if r["status"] in UPCOMING]
        next_dates = sorted(r["planned_date"] for r in up if r["planned_date"] >= today)
        open_n = [n for n in g["notices"] if n["deadline_date"] and n["deadline_date"] >= today]
        rows.append({
            "project_id": p, "project_name": c.get("project_name", ""),
            "country_code": c["country_code"], "region": c["region"],
            "approval_fy": c["approval_fy"], "status": c.get("status", ""),
            "closing_date": c.get("closing_date", ""), "practice": c.get("practice", ""),
            "managing_unit": c.get("managing_unit", ""),
            "documents": len(docs),
            "documents_by_kind": "; ".join(f"{k} {v}" for k, v in sorted(kinds.items())),
            "latest_document_date": max((d["disclosure_date"] for d in docs), default=""),
            "components": "; ".join(f"{n}. {name}" + (f" (US${cost}m)" if cost else "")
                                    for n, name, cost in comps),
            "components_cost_usd_m": f"{sum(_amount(x[2]) for x in comps):.2f}" if comps else "",
            "latest_plan_date": max((r["plan_disclosure_date"] for r in pk), default=""),
            "packages": len(pk),
            "packages_by_status": "; ".join(f"{k} {v}" for k, v in statuses.most_common()),
            "upcoming_packages": len(up),
            # Of those, how many the project's latest plan no longer lists:
            # their status is from an older plan (packages.in_latest_plan).
            "upcoming_not_in_latest_plan": sum(1 for r in up
                                               if r.get("in_latest_plan") == "false"),
            "upcoming_estimated_usd": f"{sum(_amount(r['estimated_amount']) for r in up):.2f}",
            # Still to come, but planned for a date already past: the plan has
            # not been updated, or the package is late. Either is worth a question.
            "upcoming_planned_date_passed": sum(1 for r in up if r["planned_date"]
                                                and r["planned_date"] < today),
            "next_planned_date": next_dates[0] if next_dates else "",
            "notices": len(g["notices"]),
            "open_notices": len(open_n),
            "latest_notice_date": max((n["publication_date"] for n in g["notices"]), default=""),
            "contracts_signed": len(g["awards"]),
            "contracts_value_usd": f"{sum(_amount(a['total_amount']) for a in g['awards']):.2f}",
            "latest_contract_date": max((a["signed_date"] for a in g["awards"]), default=""),
        })
    return rows


def _latest_components(rows):
    """(number, name, cost) of top-level components, from the most recent
    document that lists them; the data sheet's list where it has one."""
    tops = [r for r in rows if r["level"] == "component" and r["number"]]
    if not tops:
        return []
    latest = max(r["disclosure_date"] for r in tops)
    pick = [r for r in tops if r["disclosure_date"] == latest]
    pref = [r for r in pick if r["source"] in ("datasheet", "restructuring")] or pick
    seen, out = set(), []
    from wbg_portfolio.shared.join_keys import number_key, uses_roman
    roman = uses_roman(r["number"] for r in pref)
    for r in sorted(pref, key=lambda r: number_key(r["number"], roman)):
        if r["number"] not in seen:
            seen.add(r["number"])
            out.append((r["number"], r["name"], r["cost_usd_m"]))
    return out
