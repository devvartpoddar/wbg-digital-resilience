#!/usr/bin/env python3
"""Fetch each cohort project's record from the World Bank projects interface.

Reads  inputs/config/cohort.csv  (hand-maintained; included=true rows only)
Writes data/raw/projects/{project_id}.json   the record, the fields in FIELDS
       data/reports/fetch_projects.txt       what was found and what was not
       data/reports/fetch_status/projects.json  which requests succeeded

Only the fields in FIELDS are requested. The interface also publishes the
team's names and e-mail addresses; they are not requested and never stored.
A record that changes between runs keeps its old copy beside the new one
(stored_files.store_keeping_old). src/wbg_portfolio/prepare/projects.py builds the table.
"""
import argparse, json, os, sys, time
import urllib.parse

from wbg_portfolio.shared.paths import cohort_path, data_root, where, write_fetch_status  # noqa: E402
from wbg_portfolio.shared.http import get  # noqa: E402
from wbg_portfolio.shared import control_panel
from wbg_portfolio.shared.cohort import included_rows
from wbg_portfolio.fetch.stored_files import store_keeping_old

PROJECTS = control_panel.require("fetch.projects_url")

# What a project is, where, when, how large, and which Global Practice leads it
# (project_gp_info).
FIELDS = ("id", "project_name", "status", "boardapprovaldate", "approvalfy",
          "closingdate", "regionname", "countrycode", "countryshortname",
          "lendinginstr", "curr_total_commitment", "project_gp_info", "sector1",
          "sector2", "sector3")


# The interface's v3 form holds records v2 lacks and is the more current: it carries a
# closing date revised by an extension and the commitment after cancellations.
PROJECTS_V3 = control_panel.require("fetch.projects_v3_url")
V3_FIRST = ("project_name", "status", "boardapprovaldate", "closingdate", "regionname",
            "countrycode", "countryshortname")


def _record(url, project_id):
    q = urllib.parse.urlencode({"format": "json", "id": project_id, "fl": ",".join(FIELDS)})
    data = get(f"{url}?{q}", timeout=control_panel.require("fetch.list_timeout_seconds")).json()
    # A reply with no `projects` key is an error object, not "no such project": raise, so the
    # project is fetched again later instead of stored empty for good.
    if not isinstance(data, dict) or "projects" not in data:
        raise RuntimeError(f"{project_id}: the projects interface answered without a "
                           f"'projects' entry; not stored as an empty record")
    rec = (data.get("projects") or {}).get(project_id) or {}
    return {k: rec[k] for k in FIELDS if k in rec}


def merge(v2, v3):
    """One record from both forms: v3 first for the fields in V3_FIRST and
    for the commitment (v3 gives it in US$, v2 in US$ millions; stored in
    millions), v2 for the rest. record_source says which forms answered."""
    rec = dict(v2)
    for k in V3_FIRST:
        if v3.get(k):
            rec[k] = v3[k]
    # Both forms' figures are kept: they disagree after additional financing or a
    # cancellation, and neither is always right.
    if v2.get("curr_total_commitment"):
        rec["commitment_v2"] = str(v2["curr_total_commitment"]).replace(",", "")
    try:
        rec["commitment_v3"] = f"{float(v3['curr_total_commitment']) / 1e6:g}"
    except (KeyError, TypeError, ValueError):
        pass
    try:
        rec["curr_total_commitment"] = f"{float(v3['curr_total_commitment']) / 1e6:g}"
        rec["commitment_source"] = "v3"
    except (KeyError, TypeError, ValueError):
        if v2.get("curr_total_commitment"):
            rec["commitment_source"] = "v2"
    present = [n for n, r in (("v2", v2), ("v3", v3)) if set(r) - {"id"}]
    if present:
        rec["record_source"] = "+".join(present)
    return rec


def fetch_record(project_id):
    """The project's record from both forms of the interface, or {} when
    neither has one."""
    return merge(_record(PROJECTS, project_id), _record(PROJECTS_V3, project_id))


def fetch(project_ids, data, delay):
    """Fetch and store each project's record. Returns (found, missing, failed)."""
    found, missing, failed = [], [], []
    for pid in project_ids:
        try:
            rec = fetch_record(pid)
        except Exception as exc:    # noqa: BLE001  one project that fails is noted and the rest go on
            failed.append((pid, str(exc)))
            continue
        # An empty record is stored too: "the interface has no such project" is an answer,
        # and prepare/projects.py reports it.
        blob = (json.dumps(rec, sort_keys=True, indent=1, ensure_ascii=False) + "\n").encode()
        store_keeping_old(where(data, "projects_json", f"{pid}.json"), blob)
        (found if set(rec) - {"id"} else missing).append(pid)
        time.sleep(delay)
    return found, missing, failed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cohort", default=cohort_path())
    ap.add_argument("--out", default=data_root())
    ap.add_argument("--projects", default="",
                    help="comma-separated project ids: fetch only these")
    ap.add_argument("--delay", type=float, default=control_panel.require("fetch.delay_seconds"))
    args = ap.parse_args()

    ids = [r["project_id"] for r in included_rows(args.cohort)]
    if args.projects:
        wanted = {p.strip() for p in args.projects.split(",") if p.strip()}
        ids = [p for p in ids if p in wanted]
    found, missing, failed = fetch(ids, args.out, args.delay)
    write_fetch_status(args.out, "projects", found + missing, [p for p, _ in failed])

    report = where(args.out, "reports", "fetch_projects.txt")
    os.makedirs(os.path.dirname(report), exist_ok=True)
    with open(report, "w", encoding="utf-8") as fh:
        fh.write(f"projects asked for: {len(ids)}\n")
        fh.write(f"records found:      {len(found)}\n")
        fh.write(f"no record:          {len(missing)}\n")
        for p in missing:
            fh.write(f"  {p}\n")
        fh.write(f"request failed:     {len(failed)}\n")
        for p, err in failed:
            fh.write(f"  {p}\t{err}\n")
    print(f"projects: {len(found)} found, {len(missing)} with no record, "
          f"{len(failed)} failed", flush=True)
    # Failures are reported and retried on the next run, never fatal: one project's failed
    # request must not stop the others' stages.
    return 0


if __name__ == "__main__":
    sys.exit(main())
