"""Fill what the text reading of a plan left blank from the plan PDF's own columns (the PDF is
read by plan_pdf.py)."""
from collections import Counter, defaultdict

from wbg_portfolio.prepare import plan_pdf
from wbg_portfolio.prepare.component_match import flat_name
from wbg_portfolio.prepare.description_text import norm_ref


PDF_KEYS = ("plan_pdf_plans_read", "plan_pdf_plans_accepted", "plan_pdf_plans_rejected_by_guard",
            "packages_component_from_plan_pdf", "packages_amount_from_plan_pdf",
            "packages_plan_pdf_component_disagrees")


PDF_LINE = ("plan PDF: {plan_pdf_plans_read} plans read, {plan_pdf_plans_accepted} accepted, "
            "{plan_pdf_plans_rejected_by_guard} rejected by the guard; packages that gained a component "
            "{packages_component_from_plan_pdf}, an amount {packages_amount_from_plan_pdf}; "
            "component disagreements kept as the text reading had them "
            "{packages_plan_pdf_component_disagrees}\n")


def _components_differ(today_number, today_name, found):
    """Whether the PDF's component (number, name, ...) names another component than the text
    reading's: by number when both have one, else by name."""
    if today_number and found[0]:
        return today_number != found[0]
    if today_name and found[1]:
        return flat_name(today_name) != flat_name(found[1])
    return False


def merge_plan_pdf(packages, pdf, comps, min_share, counters):
    """Fill what the text reading left blank from the plan PDF's own columns.

    packages: the cleaned rows of every plan version (before dedupe); pdf: {plan document id:
    {"rows": [...], "unread": n}} from plan_pdf.read_all. A package is matched to a PDF row
    by plan document and normalised borrower reference. Per plan document:

    - Guard: the PDF's table is used only when at least min_share of its data rows carry a
      reference that is one of this plan's packages (rows whose reference could not be read
      count against it). A plan whose cell text is scrambled reads no reference and is
      rejected.
    - A reference printed twice in the PDF, or by two packages of the plan, is not matched
      (nothing is linked on a guess).
    - Component: only where the text reading found none. The PDF's cell goes through
      Components.in_cells, the matcher the text reading uses; component_source is "plan_pdf".
      Where the text reading has one and the PDF names another, the text reading stays and
      the disagreement is counted.
    - Estimated amount: only where the plan's Estimated Amount cell is blank; amount_source is
      "plan_pdf". A different amount is counted.
    Nothing the text reading produced is overwritten."""
    by_doc = defaultdict(list)
    for r in packages:
        by_doc[r["plan_version"]].append(r)
    for doc in sorted(pdf):
        rows = by_doc.get(doc)
        if not rows:
            counters["plan_pdf_not_in_any_plan"] += 1
            continue
        counters["plan_pdf_plans_read"] += 1
        data_rows = pdf[doc]["rows"]
        keys = Counter(plan_pdf.ref_key(norm_ref(r["borrower_ref"])) for r in rows)
        total = len(data_rows) + int(pdf[doc].get("unread") or 0)
        hit = sum(1 for d in data_rows if d["ref_key"] in keys)
        counters["plan_pdf_rows_read"] += total
        counters[f"plan_pdf_plan {doc}: rows read"] = total
        counters[f"plan_pdf_plan {doc}: rows matched"] = hit
        counters[f"plan_pdf_plan {doc}: packages"] = len(rows)
        if not total or hit / total < min_share:
            counters[f"plan_pdf_plan {doc}: rejected by the guard"] = 1
            counters["plan_pdf_plans_rejected_by_guard"] += 1
            counters["plan_pdf_rows_in_rejected_plans"] += total
            continue
        counters["plan_pdf_plans_accepted"] += 1
        counters["plan_pdf_rows_matched"] += hit
        printed = Counter(d["ref_key"] for d in data_rows)
        by_key = {d["ref_key"]: d for d in data_rows if printed[d["ref_key"]] == 1}
        for r in rows:
            key = plan_pdf.ref_key(norm_ref(r["borrower_ref"]))
            d = by_key.get(key)
            if d is None or keys[key] != 1:
                if key in printed:
                    counters["plan_pdf_rows_ambiguous_reference"] += 1
                continue
            cell = d["component_cell"]
            found = comps.in_cells(r["project_id"], cell) if cell else None
            if r["component_number"] or r["component"]:
                if found and _components_differ(r["component_number"], r["component"], found):
                    r["_plan_pdf_disagrees"] = 1
                    counters[f"plan_pdf_plan {doc}: component disagreements"] += 1
            elif found:
                r["component_number"], r["component"] = found[0], found[1]
                r["component_source"], r["component_doc_id"] = "plan_pdf", found[3]
                counters[f"plan_pdf_plan {doc}: components filled"] += 1
            if d["amount"]:
                if not r["estimated_amount"]:
                    r["estimated_amount"] = d["amount"]
                    r["amount_source"] = "plan_pdf"
                    counters[f"plan_pdf_plan {doc}: amounts filled"] += 1
                elif float(r["estimated_amount"]) != float(d["amount"]):
                    r["_plan_pdf_amount_differs"] = 1
