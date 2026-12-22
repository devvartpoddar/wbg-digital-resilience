"""The summary: one row per selected project from the cleaned tables, with the procurement stage of each
package by the rule the published views hold (./wbg_portfolio summary)."""
import datetime
from collections import Counter, defaultdict

from wbg_portfolio.publish import views
from wbg_portfolio.shared import db
from wbg_portfolio.shared.files import read_csv, read_csv_required
from wbg_portfolio.shared.paths import data_root, where
from wbg_portfolio.shared.selection import select


def _in(sel, ids):
    want = set(sel.ids)
    return any(p in want for p in (ids or "").split("|"))


def document_owners(data):
    """{doc_id: [project ids]}: a document belongs to the projects its parts belong to
    (document_parts.csv): its listing, or, for a combined appraisal document, the operations its data
    sheets name. Required: without it every combined document would lose its other owners, silently.
    The publish of the documents table reads it here too."""
    owners = defaultdict(list)
    for r in read_csv_required(where(data, "appraisal", "document_parts.csv"), "the document parts table"):
        for p in (r.get("project_ids") or "").split("|"):
            if p and p not in owners[r["doc_id"]]:
                owners[r["doc_id"]].append(p)
    return owners


def cleaned_tables(sel=None, data=None, text=False):
    """The cleaned tables, cut to the selection, as lists of rows (dicts).

    projects, documents, paragraphs, sentences, components, packages,
    superseded_packages, notices, awards. With text=True each paragraph also carries its text (the
    tables themselves store offsets, not text)."""
    data = data or data_root()
    sel = sel if sel is not None else select()
    owners = document_owners(data)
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
    """An amount as a number; a blank or unparseable one is counted as 0 in a sum (assumption A4:
    the summary prints how many were blank beside each total)."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _blank(rows, key):
    """How many rows have no amount under key (they add 0 to the sum beside it)."""
    count = 0
    for r in rows:
        try:
            float(r[key])
        except (TypeError, ValueError):
            count += 1
    return count


def _latest(rows, date_col, id_col):
    """{package_id: the row} of each package's latest linked row by date_col (ties: the larger id), as
    wbg.package_status picks a package's notice and contract. Kept in Python because the summary reads the
    cleaned tables of any selection and day, before or without a publish; a test holds it to the view."""
    out = {}
    for r in rows:
        k = r.get("package_id")
        if k and r.get(date_col) is not None and (k not in out or (r[date_col] or "", r[id_col])
                                                   > (out[k][date_col] or "", out[k][id_col])):
            out[k] = r
    return out


def package_stages(packages, notices, awards, today, conn=None):
    """{package_id: (package_status, stage, still_ahead, next_date)} for the cleaned rows, by the rule the
    published views hold (wbg.package_status_on, wbg.next_date_on, wbg.package_stage, wbg.is_still_ahead
    in sql/views/03_procurement_links.sql), so the summary and the app say the same of a package."""
    if not packages:
        return {}
    blank = lambda v: v or None                                           # noqa: E731
    notice = _latest(notices, "publication_date", "notice_id")
    award = _latest([a for a in awards if a.get("signed_date")], "signed_date", "contract_id")
    cols = list(zip(*[(r["package_id"], blank(r.get("status")),
                       {"true": True, "false": False}.get(r.get("in_latest_plan") or ""),
                       blank(r.get("planned_date")), blank(r.get("revised_date")),
                       r["package_id"] in notice, blank((notice.get(r["package_id"]) or {}).get("deadline_date")),
                       blank((award.get(r["package_id"]) or {}).get("signed_date"))) for r in packages]))
    S = db.SCHEMA
    sql = (f"SELECT id, st, {S}.package_stage(st), {S}.is_still_ahead(st, nd), nd::text FROM ("
           f"SELECT id, {S}.package_status_on(ps, il, {S}.due_date(pd, rd), hn, sd, %s::date) AS st, "
           f"{S}.next_date_on(ps, il, {S}.due_date(pd, rd), hn, dl, sd, %s::date) AS nd "
           "FROM unnest(%s::text[], %s::text[], %s::boolean[], %s::date[], %s::date[], %s::boolean[], "
           "%s::date[], %s::date[]) AS t(id, ps, il, pd, rd, hn, dl, sd)) x")
    own = conn is None
    conn = conn or db.connect()
    try:
        rows = db.rows(conn, sql, (today, today, *[list(c) for c in cols]))
    except Exception as exc:                          # noqa: BLE001  said plainly, then stop
        raise SystemExit(f"summary: could not apply the package rule in schema {S} ({str(exc).splitlines()[0]}); "
                         "the views must be published first (./wbg_portfolio run --to publish)") from exc
    finally:
        if own:
            conn.close()
    return {r[0]: r[1:] for r in rows}


def summary(sel=None, data=None, today=None, t=None, conn=None):
    """One row per selected project: what the store holds and where it stands.

    Documents and the latest appraisal-side disclosure; components and their
    cost; the latest procurement plan; packages by the plan's own status; the
    packages Coming up (the app's stage: Overdue, Planned or Tendered, by the
    published rule, package_stages) with their estimated value, how many of
    them are Overdue, how many have no estimate (counted as 0 in the total), how many are still ahead (Planned or Tendered with a next
    date) and the soonest next date; notices, and those still open
    (deadline today or later); signed contracts and their value. Dates are
    ISO; amounts are US dollars as the plans and the awards interface give
    them. A project with no procurement plan has blank plan columns."""
    data = data or data_root()
    sel = sel if sel is not None else select()
    today = today or datetime.date.today().isoformat()
    t = t or cleaned_tables(sel, data)
    stage = package_stages(t["packages"], t["notices"], t["awards"], today, conn)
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
        up = [r for r in pk if stage[r["package_id"]][1] == views.COMING_UP]
        ahead = [stage[r["package_id"]] for r in pk if stage[r["package_id"]][2]]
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
            "coming_up_packages": len(up),
            "coming_up_estimated_usd": f"{sum(_amount(r['estimated_amount']) for r in up):.2f}",
            "coming_up_without_estimate": _blank(up, "estimated_amount"),
            # Coming up, but due on a date already past with nothing linked: the plan has
            # not been updated, or the package is late. Either is worth a question.
            "overdue_packages": sum(1 for r in up if stage[r["package_id"]][0] == views.STATUSES["overdue"][0]),
            "still_ahead_packages": len(ahead),
            "next_date": min((s[3] for s in ahead), default=""),
            "notices": len(g["notices"]),
            "open_notices": len(open_n),
            "latest_notice_date": max((n["publication_date"] for n in g["notices"]), default=""),
            "contracts_signed": len(g["awards"]),
            "contracts_value_usd": f"{sum(_amount(a['total_amount']) for a in g['awards']):.2f}",
            "contracts_without_value": _blank(g["awards"], "total_amount"),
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
