"""Filling what the text reading of a plan left blank from the plan PDF's own columns
(src/wbg_portfolio/prepare/plan_pdf_merge.py): invented packages and PDF rows; a value the text reading
produced is never overwritten."""
from collections import Counter

from wbg_portfolio.prepare import component_match
from wbg_portfolio.prepare import plan_pdf
from wbg_portfolio.prepare import plan_pdf_merge


COMPONENTS = [
    {"project_ids": "P1", "disclosure_date": "2020-01-01", "number": "1",
     "name": "Rules and Institutions for Rural Radio"},
    {"project_ids": "P1", "disclosure_date": "2020-01-01", "number": "2",
     "name": "Shared Weather Stations, Masts and Relays"},
]


def package(ref, doc="D1", component_number="", component="", amount="", amount_source="", project="P1"):
    return {"project_id": project, "plan_version": doc, "borrower_ref": ref,
            "component_number": component_number, "component": component,
            "component_source": "name_match" if component else "", "component_doc_id": "",
            "estimated_amount": amount, "amount_source": amount_source}


def pdf_of(*cells, unread=0):
    """{doc: {...}} from (ref, component cell, amount) triples, as plan_pdf.read_all returns."""
    rows = [{"ref_key": plan_pdf.ref_key(ref), "component_cell": comp, "amount": amount}
            for ref, comp, amount in cells]
    return {"D1": {"rows": rows, "unread": unread}}


def merge(packages, pdf, share=0.5):
    counters = Counter()
    plan_pdf_merge.merge_plan_pdf(packages, pdf, component_match.Components(COMPONENTS), share, counters)
    return counters


def test_a_missing_component_and_amount_are_filled_and_the_source_is_recorded():
    pk = [package("AA-X-100001-GO-RFB")]
    c = merge(pk, pdf_of(("AA-X-100001-GO-RFB", "2 – Shared Weather Stations, Masts and Relays", "5000.00")))
    r = pk[0]
    assert (r["component_number"], r["component"], r["component_source"]) == \
        ("2", "Shared Weather Stations, Masts and Relays", "plan_pdf")
    assert (r["estimated_amount"], r["amount_source"]) == ("5000.00", "plan_pdf")
    assert c["plan_pdf_plans_accepted"] == 1


def test_a_component_given_as_a_number_alone_is_kept_as_the_plans_number():
    pk = [package("AA-X-100001-GO-RFB")]
    merge(pk, pdf_of(("AA-X-100001-GO-RFB", "Component A: Something else", "")))
    assert (pk[0]["component_number"], pk[0]["component_source"]) == ("A", "plan_pdf")


def test_nothing_the_text_reading_produced_is_overwritten_and_a_disagreement_is_counted():
    pk = [package("AA-X-100001-GO-RFB", component_number="1", component="Rules and Institutions for Rural Radio",
                  amount="10.00", amount_source="plan"),
          package("AA-X-100002-GO-RFB", amount="3.00", amount_source="plan")]
    c = merge(pk, pdf_of(("AA-X-100001-GO-RFB", "Component 2: Shared Weather Stations", "99.00"),
                         ("AA-X-100002-GO-RFB", "", "4.00")))
    a, b = pk
    assert (a["component_number"], a["component"], a["estimated_amount"], a["amount_source"]) == \
        ("1", "Rules and Institutions for Rural Radio", "10.00", "plan")
    assert (b["estimated_amount"], b["amount_source"]) == ("3.00", "plan")
    assert a["_plan_pdf_disagrees"] == 1 and a["_plan_pdf_amount_differs"] == 1
    assert c["plan_pdf_plans_accepted"] == 1


def test_a_plan_whose_rows_do_not_match_its_packages_is_rejected():
    pk = [package(f"AA-X-10000{i}-GO-RFB") for i in range(1, 5)]
    # four packages; the PDF read one matching row and five other references or none
    pdf = pdf_of(("AA-X-100001-GO-RFB", "Component 1", "1.00"), ("ZZ-Q-500001-GO-RFB", "Component 1", "1.00"),
                 ("ZZ-Q-500002-GO-RFB", "Component 1", "1.00"), unread=3)
    c = merge(pk, pdf)
    assert c["plan_pdf_plans_rejected_by_guard"] == 1 and c["plan_pdf_plans_accepted"] == 0
    assert all(not r["component_number"] and not r["estimated_amount"] for r in pk)


def test_a_scrambled_plan_reads_no_reference_and_is_rejected():
    pk = [package("AA-X-100001-GO-RFB")]
    c = merge(pk, pdf_of(unread=30))
    assert c["plan_pdf_plans_rejected_by_guard"] == 1 and pk[0]["component_number"] == ""


def test_the_share_is_the_control_panels_and_a_lower_one_accepts_the_same_table():
    pk = [package("AA-X-100001-GO-RFB")]
    pdf = pdf_of(("AA-X-100001-GO-RFB", "Component 1", "1.00"), unread=3)      # 1 of 4
    assert merge([dict(p) for p in pk], pdf, 0.5)["plan_pdf_plans_accepted"] == 0
    assert merge([dict(p) for p in pk], pdf, 0.25)["plan_pdf_plans_accepted"] == 1


def test_a_reference_printed_twice_is_not_matched_on_a_guess():
    pk = [package("AA-X-100001-GO-RFB")]
    c = merge(pk, pdf_of(("AA-X-100001-GO-RFB", "Component 1", "1.00"), ("AA-X-100001-GO-RFB", "Component 2", "2.00")))
    assert pk[0]["component_number"] == "" and pk[0]["estimated_amount"] == ""
    assert c["plan_pdf_rows_ambiguous_reference"] == 1


def test_a_pdf_of_another_plan_document_does_not_touch_this_plans_packages():
    pk = [package("AA-X-100001-GO-RFB", doc="D2")]
    merge(pk, pdf_of(("AA-X-100001-GO-RFB", "Component 1", "1.00")))
    assert pk[0]["component_number"] == ""
