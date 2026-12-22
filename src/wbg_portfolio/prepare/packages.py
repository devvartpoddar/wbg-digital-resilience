"""Clean the procurement tables: packages from the plans, notices and awards.

Reads  data/procurement/{packages_raw,notices_raw,awards_raw}.csv,
       data/appraisal/components.csv, data/appraisal/text/ (vocabulary for src/wbg_portfolio/prepare/spacing.py)
Writes data/procurement/{packages,notices,awards,superseded_packages}.csv,
       data/reports/clean_procurement.txt

Unlike appraisal prose, short rows are kept, codes and digits are kept, case is
folded only in a matching copy and boilerplate is flagged, never dropped.
Characters are folded as on the appraisal side (text_rules.fold_chars). Every
output is rebuilt from the raw tables in one pass.
"""
import argparse, os, sys
from collections import Counter, defaultdict

from wbg_portfolio.fetch import plan_table
from wbg_portfolio.prepare import notice_links, plan_pdf, spacing
from wbg_portfolio.prepare.component_match import Components, read_components
from wbg_portfolio.prepare.description_text import (
    collapse, count_replacement_chars, cut_stitched, detect_lang, is_placeholder, match_key,
    norm_ref, split_cells, split_markers)
from wbg_portfolio.prepare.package_status import resolve_status
from wbg_portfolio.prepare.plan_pdf_merge import PDF_KEYS, PDF_LINE, merge_plan_pdf
from wbg_portfolio.prepare.value_sets import (
    METHOD_NAMES, norm_approach, norm_category, norm_method, norm_status, resolve_method)
from wbg_portfolio.shared import control_panel, dates, files, long_steps
from wbg_portfolio.shared.paths import data_root, where


CLEAN_VERSION = "proc-clean-11"

PACKAGE_COLS = [
    "package_id", "project_id", "borrower_ref", "borrower_ref_norm", "description",
    "description_clean", "description_match", "description_sha256",
    "description_lang", "lot_or_phase", "component_number", "component",
    "component_source", "component_doc_id",
    "glue_repairs", "is_rebid", "is_placeholder", "clean_version",
    "category", "method", "method_name", "method_source", "method_raw",
    "market_approach", "status", "status_raw", "status_source", "status_as_of",
    "planned_date", "revised_date", "estimated_amount", "currency",
    "amount_source", "actual_amount",
    "plan_version", "plan_disclosure_date", "in_latest_plan", "fetched_at",
]


NOTICE_COLS = [
    "notice_id", "project_id", "notice_type", "notice_status", "publication_date",
    "deadline_date", "borrower_ref", "borrower_ref_norm", "description",
    "description_clean", "description_match", "description_sha256", "description_lang",
    "is_placeholder", "glue_repairs", "category", "method", "method_name",
    "country_name", "package_id", "package_link", "clean_version",
]


AWARD_COLS = [
    "contract_id", "project_id", "borrower_ref", "borrower_ref_norm", "description",
    "description_clean", "description_match", "description_sha256",
    "description_lang", "is_placeholder", "glue_repairs",
    "clean_version", "signed_date", "no_objection_date", "total_amount", "currency",
    "category", "method", "method_name", "review_type", "supplier_name",
    "supplier_country", "supplier_amount", "region", "sector",
    "package_id", "package_link", "notice_ids",
]


SUPERSEDED_COLS = ["package_id", "project_id", "plan_version", "borrower_ref",
                   "borrower_ref_norm", "description", "status", "estimated_amount",
                   "superseded_by", "clean_version"]


def read_csv(path):
    if not os.path.exists(path):
        raise SystemExit(f"clean_procurement: {path} is missing - run "
                         f"src/wbg_portfolio/fetch/procurement.py first")
    return files.read_csv(path)


write_csv = files.write_csv


def clean_description(text, vocab, names, lang, own_ref, counters, comps=None, pid=""):
    """The order matters: other cells out, words repaired, then the lot or
    phase read - a marker read before the repair takes a broken word's last
    letters for a lot number ('Phase s')."""
    text, cells = split_cells(collapse(text))
    if cells:
        counters["descriptions_with_other_cells_cut"] += 1
    text, repairs = spacing.repair(text, vocab, names, lang)
    marks = split_markers(text)
    text = cut_stitched(collapse(marks["description"]), own_ref, counters)
    comp = None
    if comps is not None:
        text, comp = comps.strip_tail(pid, text)
        if comp:
            counters["component_cut_from_description"] += 1
    return text, repairs, marks, cells, comp


def clean_packages(rows, counters, vocab=None, names=None, comps=None):
    vocab = vocab or {}
    comps = comps or Components()
    out = []
    for r in rows:
        raw_desc = collapse(r["description"])
        lang = r.get("description_lang") or detect_lang(raw_desc)
        pid = r["project_id"]
        clean, repairs, marks, cells, comp = clean_description(
            r["description"], vocab, names, lang, r.get("borrower_ref") or "",
            counters, comps, pid)
        counters["glue_repairs_packages"] += repairs
        if not comp:
            comp = comps.in_cells(pid, " ".join(
                x for x in (cells, r.get("cells_raw") or "") if x))
        number, comp_name, comp_source, comp_doc = comp or ("", "", "", "")
        counters[f"component_source_{comp_source or 'none'}"] += 1
        stored_amount = r.get("estimated_amount") or ""
        amount_source = "plan" if stored_amount else ""
        date_in_text = dates.date_in_text(raw_desc)
        planned = r.get("planned_date") or date_in_text
        if not r.get("planned_date") and date_in_text:
            counters["date_read_from_text"] += 1
        counters["packages_in"] += 1
        category = norm_category(r.get("category_raw") or "")
        method, method_source = resolve_method(dict(r, category=category))
        out.append({
            "package_version_id": r.get("package_version_id") or "",
            "project_id": pid,
            "borrower_ref": r["borrower_ref"],
            "borrower_ref_norm": norm_ref(r["borrower_ref"]),
            "description": raw_desc,
            "description_clean": clean,
            "description_match": match_key(clean),
            "description_sha256": files.sha_text(clean),
            "description_lang": lang,
            "lot_or_phase": marks["lot_or_phase"],
            "component_number": number,
            "component": comp_name,
            "component_source": comp_source, "component_doc_id": comp_doc,
            "glue_repairs": repairs,
            "is_rebid": str(marks["is_rebid"]).lower(),
            "is_placeholder": str(is_placeholder(clean)).lower(),
            "clean_version": CLEAN_VERSION,
            "category": category,
            "method": method,
            "method_name": METHOD_NAMES.get(method, ""),
            "method_source": method_source,
            "method_raw": r.get("method_raw") or "",
            "market_approach": norm_approach(r.get("market_approach") or ""),
            # Re-mapped here from the borrower's own word, so a change to STATUS_MAP needs a
            # re-clean, not a re-fetch.
            "status": norm_status(r.get("status_raw") or ""),
            "status_raw": r.get("status_raw") or "",
            "planned_date": planned,
            "revised_date": r.get("revised_date") or "",
            "estimated_amount": stored_amount,
            "currency": r.get("currency") or "USD",
            "amount_source": amount_source,
            "actual_amount": r.get("actual_amount") or "",
            "plan_version": r["plan_version"],
            "fetched_at": r["fetched_at"],
            "plan_disclosure_date": r.get("plan_disclosure_date") or "",
        })
    return out


def dedupe_packages(rows, counters):
    """One row per package: the newest plan version's row, whole."""
    # The key is the normalised reference ('EDGE- G13' and 'EDGE-G13' are one package).
    per_version = Counter((r["project_id"], r["plan_version"], r["borrower_ref_norm"])
                          for r in rows)
    shared = {(p, ref) for (p, _v, ref), n in per_version.items() if n > 1}
    # A plan that prints the same reference AND description twice with different figures,
    # status or dates lists two packages (EDGE-G1A at 13.0m and at 13.06m): the second and
    # later in a version are told apart by their order in it, so neither is lost behind the
    # other.
    occurrence = Counter()
    printed = set()
    groups = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r["project_id"], r["plan_version"],
                                         r.get("package_version_id") or "")):
        same = (r["project_id"], r["plan_version"], r["borrower_ref_norm"],
                r.get("description_match"), r.get("estimated_amount"), r.get("actual_amount"),
                r.get("status"), r.get("planned_date"), r.get("revised_date"),
                r.get("method"), r.get("market_approach"), r.get("category"),
                r.get("component_number"))
        if same in printed:
            counters["package_rows_printed_twice_in_a_version"] += 1
            continue
        printed.add(same)
        key = (r["project_id"], r["borrower_ref_norm"])
        suffix = ""
        if key in shared:
            key += (r["description_match"],)
            suffix = ":" + files.sha_text(key[2])[:8]
        occurrence[(r["plan_version"],) + key] += 1
        n = occurrence[(r["plan_version"],) + key]
        if n > 1:
            key += (f"#{n}",)
            suffix += f":{n}"
            counters["packages_repeated_within_a_version"] += 1
        r["package_id"] = ":".join(key[:2]) + suffix
        groups[key].append(r)
    # The project's latest plan: every plan version disclosed on its most recent disclosure
    # date.
    latest_date = {}
    for r in rows:
        d = r["plan_disclosure_date"]
        if d > latest_date.get(r["project_id"], ""):
            latest_date[r["project_id"]] = d
    for pid in {r["project_id"] for r in rows} - latest_date.keys():
        sys.exit(f"packages: project {pid} has plan versions but none has a disclosure date, "
                 "so its latest plan cannot be told; fix the plan rows in fetch (plan_disclosure_date).")
    kept, superseded = [], []
    for key, versions in groups.items():
        versions.sort(key=lambda x: (x["plan_disclosure_date"], x["plan_version"]))
        newest = dict(versions[-1])
        newest_version = newest.get("plan_version", "")
        newest["in_latest_plan"] = str(
            newest["plan_disclosure_date"] == latest_date[newest["project_id"]]).lower()
        kept.append(newest)

        for old in versions[:-1]:
            superseded.append({
                "package_id": old["package_id"], "project_id": old["project_id"],
                "plan_version": old["plan_version"], "borrower_ref": old["borrower_ref"],
                "borrower_ref_norm": old["borrower_ref_norm"],
                "description": old["description"], "status": old["status"],
                "estimated_amount": old["estimated_amount"],
                "superseded_by": newest_version, "clean_version": CLEAN_VERSION,
            })
        if len(versions) > 1:
            counters["packages_seen_in_more_than_one_version"] += 1
            counters["package_versions_superseded"] += len(versions) - 1
    kept.sort(key=lambda r: (r["project_id"], r["package_id"], r["plan_version"]))
    superseded.sort(key=lambda r: (r["project_id"], r["package_id"], r["plan_version"]))
    counters["packages_out"] = len(kept)
    return kept, superseded


def clean_notices(rows, counters, vocab=None, names=None):
    vocab = vocab or {}
    out = []
    for r in rows:
        raw = collapse(r["description"])
        lang = detect_lang(raw)
        clean, repairs, _, _, _ = clean_description(
            r["description"], vocab, names, lang, r.get("borrower_ref") or "", counters)
        counters["glue_repairs_notices"] += repairs
        counters["notices_in"] += 1
        counters["replacement_chars_removed"] += count_replacement_chars(r["description"])
        category = norm_category(r.get("category_raw") or "")
        # The notice interface gives the Bank's method code directly.
        method = r.get("method_code") or norm_method(r.get("method_raw") or "", category)
        out.append({
            "notice_id": r["notice_id"], "project_id": r["project_id"],
            "notice_type": r["notice_type"], "notice_status": r.get("notice_status") or "",
            "publication_date": r["publication_date"],
            "deadline_date": r["deadline_date"],
            "borrower_ref": r.get("borrower_ref") or "",
            "borrower_ref_norm": norm_ref(plan_table.chain_ref(r.get("borrower_ref"))),
            "description": raw, "description_clean": clean,
            "description_match": match_key(clean),
            "description_sha256": files.sha_text(clean),
            "description_lang": lang,
            "is_placeholder": str(is_placeholder(clean)).lower(),
            "glue_repairs": repairs,
            "category": category,
            "method": method or "unknown",
            "method_name": METHOD_NAMES.get(method, ""),
            "country_name": r.get("country_name") or "",
            "clean_version": CLEAN_VERSION,
        })
    return out


def clean_awards(rows, counters, vocab=None, names=None):
    vocab = vocab or {}
    out = []
    for r in rows:
        raw = collapse(r["description"])
        lang = detect_lang(raw)
        clean, repairs, _, _, _ = clean_description(
            r["description"], vocab, names, lang, r.get("borrower_ref") or "", counters)
        counters["glue_repairs_awards"] += repairs
        counters["awards_in"] += 1
        counters["replacement_chars_removed"] += count_replacement_chars(r["description"])
        category = norm_category(r.get("category_raw") or "")
        method = norm_method(r.get("method_raw") or "", category)
        out.append({
            "contract_id": r["contract_id"], "project_id": r["project_id"],
            "borrower_ref": r["borrower_ref"],
            "borrower_ref_norm": norm_ref(plan_table.chain_ref(r["borrower_ref"])),
            "description": raw, "description_clean": clean,
            "description_match": match_key(clean),
            "description_sha256": files.sha_text(clean),
            "description_lang": lang,
            "is_placeholder": str(is_placeholder(clean)).lower(),
            "glue_repairs": repairs,
            "clean_version": CLEAN_VERSION,
            "signed_date": r.get("signed_date") or "",
            "no_objection_date": r.get("no_objection_date") or "",
            "total_amount": r.get("total_amount") or "",
            "currency": r.get("currency") or "USD",
            "category": category,
            "method": method,
            "method_name": METHOD_NAMES.get(method, ""),
            "review_type": r.get("review_type") or "",
            "supplier_name": collapse(r.get("supplier_name")),
            "supplier_country": r.get("supplier_country") or "",
            "supplier_amount": r.get("supplier_amount") or "",
            "region": r.get("region") or "", "sector": r.get("sector") or "",
        })
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=data_root())
    args = ap.parse_args()

    proc = where(args.data, "procurement")
    pkg_raw = read_csv(os.path.join(proc, "packages_raw.csv"))
    notices_raw = read_csv(os.path.join(proc, "notices_raw.csv"))
    awards_raw = read_csv(os.path.join(proc, "awards_raw.csv"))

    counters = Counter()
    vocab, names = spacing.procurement_vocab([pkg_raw, notices_raw, awards_raw], args.data)
    comps = read_components(args.data)
    packages = clean_packages(pkg_raw, counters, vocab, names, comps)
    # The plan PDFs worth reading: the plan documents the published table draws on, one row
    # per package. A plan version the table never keeps can fill nothing. Found with the
    # dedupe's own grouping, on a copy, so this run's rows and counters are untouched.
    docs = {r["plan_version"] for r in
            dedupe_packages([dict(r) for r in packages], Counter())[0]}
    # The plan PDF's own columns fill what the text reading left blank (never overwrite).
    merge_plan_pdf(packages, plan_pdf.read_all(args.data, only=docs,
                                               read_new=control_panel.flag("plan_pdf.read_new")), comps,
                   float(control_panel.require("plan_pdf.min_match_share")), counters)
    kept, superseded = dedupe_packages(packages, counters)
    for r in kept:
        counters["packages_component_from_plan_pdf"] += r["component_source"] == "plan_pdf"
        counters["packages_amount_from_plan_pdf"] += r["amount_source"] == "plan_pdf"
        counters["packages_plan_pdf_component_disagrees"] += r.get("_plan_pdf_disagrees", 0)
        counters["packages_plan_pdf_amount_differs"] += r.get("_plan_pdf_amount_differs", 0)
    notices = clean_notices(notices_raw, counters, vocab, names)
    awards = clean_awards(awards_raw, counters, vocab, names)
    notice_links.link_all(notices, kept, counters, "notices")
    notice_links.link_all(awards, kept, counters, "awards")
    notice_links.link_awards_to_notices(awards, notices, counters)
    resolve_status(kept, awards, counters)
    # Coverage of the closed value sets, on the packages as written.
    for field in ("status", "method", "category"):
        c = Counter(r[field] for r in kept)
        counters[f"{field}_values"] = len(c)
        counters[f"{field}_unknown"] = c.get("unknown", 0)

    write_csv(os.path.join(proc, "packages.csv"), PACKAGE_COLS, kept)
    write_csv(os.path.join(proc, "notices.csv"), NOTICE_COLS, notices)
    write_csv(os.path.join(proc, "awards.csv"), AWARD_COLS, awards)
    write_csv(os.path.join(proc, "superseded_packages.csv"), SUPERSEDED_COLS, superseded)

    report = where(args.data, "reports", "clean_procurement.txt")
    os.makedirs(os.path.dirname(report), exist_ok=True)
    with open(report, "w", encoding="utf-8") as fh:
        fh.write(f"clean_version {CLEAN_VERSION}\n\n")
        fh.write(f"packages raw rows            {counters['packages_in']:,}\n")
        fh.write(f"packages (one row each)      {counters['packages_out']:,}\n")
        fh.write(f"package versions superseded  {counters['package_versions_superseded']:,}\n")
        fh.write(f"packages in >1 plan version  "
                 f"{counters['packages_seen_in_more_than_one_version']:,}\n")
        fh.write(f"notices rows                 {counters['notices_in']:,}\n")
        fh.write(f"awards rows                  {counters['awards_in']:,}\n")
        fh.write(f"dates read out of the description text:   "
                 f"{counters['date_read_from_text']:,}\n")
        fh.write(PDF_LINE.format(**{k: counters[k] for k in PDF_KEYS}))
        fh.write("\nvalue coverage on the packages written:\n")
        for field in ("category", "method", "status"):
            fh.write(f"  {field:<10} distinct={counters[f'{field}_values']:<5}"
                     f" unmapped={counters[f'{field}_unknown']:,}\n")
        fh.write("\nall counters:\n")
        for key in sorted(counters):
            if key.endswith("_values"):
                continue
            fh.write(f"  {key:<44}{counters[key]:,}\n")

    print(f"packages {counters['packages_out']:,} (from {counters['packages_in']:,} "
          f"rows), superseded {counters['package_versions_superseded']:,}")
    print(f"notices {counters['notices_in']:,}  awards {counters['awards_in']:,}")
    print(PDF_LINE.format(**{k: counters[k] for k in PDF_KEYS}), end="")
    print(f"wrote {proc}/{{packages,notices,awards,superseded_packages}}.csv")
    return 0


if __name__ == "__main__":
    sys.exit(long_steps.exit_status(main()))
