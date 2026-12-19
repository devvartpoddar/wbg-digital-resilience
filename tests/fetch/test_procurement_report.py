"""The run report of the procurement fetch (src/wbg_portfolio/fetch/procurement_report.py)."""
from wbg_portfolio.fetch import procurement_report


def test_the_run_report_holds_no_time_of_the_run(tmp_path):
    out = str(tmp_path / "r.txt")
    kw = dict(projects=[{"project_id": "P1"}], prep=[], package_rows=[], notices=[], awards=[],
              seen_hash={}, section_columns={}, no_estimated_column=0, wrap_seams_total=0,
              free_chars=[], bundle_docs=[], no_plan=[], empty_docs=[], emptied=set(),
              listing_fail=[], pdf_report={"fetched": 0, "cached": 0, "no_pdf": [], "failed": [],
                                           "not_referenced": []},
              plan_fail=[], notice_fail=[], award_fail=[])
    procurement_report.write_report(out, **kw)
    first = open(out, encoding="utf-8").read()
    procurement_report.write_report(out, **kw)
    assert open(out, encoding="utf-8").read() == first and "run at" not in first


def _report(tmp_path, **over):
    kw = dict(projects=[{"project_id": "P1"}, {"project_id": "P2"}],
              prep=[{"project_id": "P1", "plan_version": "d1", "content_sha256": "a"},
                    {"project_id": "P1", "plan_version": "d2", "content_sha256": "a"}],
              package_rows=[{"project_id": "P1"}], notices=[{}], awards=[{}, {}], seen_hash={"d1": "a", "d2": "a"},
              section_columns={("GOODS", "ref|loan"): 5}, no_estimated_column=1, wrap_seams_total=0,
              free_chars=[3, 4], bundle_docs=[("d1", "cut"), ("d9", "not_found")], no_plan=[], empty_docs=[],
              emptied=set(), listing_fail=[("P2", "timed out")],
              pdf_report={"fetched": 1, "cached": 2, "no_pdf": [], "failed": [("P1", "d2", "bad body")],
                          "not_referenced": []},
              plan_fail=[], notice_fail=[], award_fail=[])
    kw.update(over)
    out = str(tmp_path / "reports" / "r.txt")
    procurement_report.write_report(out, **kw)
    with open(out, encoding="utf-8") as fh:
        return fh.read()


def test_the_report_counts_what_was_read_and_names_what_failed(tmp_path):
    text = _report(tmp_path)
    assert "projects included 2\nprojects with plans 1\n" in text
    assert "distinct content hashes 1" in text and "distinct (project, plan document) pairs: 2" in text
    assert "preamble characters outside the plan tables: 7" in text
    assert "plan listing failures (1):\n  P2\ttimed out" in text
    assert "1 could not be fetched" in text and "  P1\td2\tbad body" in text


def test_a_project_with_a_plan_that_gave_no_package_row_is_named(tmp_path):
    text = _report(tmp_path)
    assert "projects whose parse yielded no package row (1): P2" in text
    assert "projects whose parse yielded no package row (0): \n" in _report(tmp_path, no_plan=["P2"])


def test_an_empty_rendition_with_a_reference_in_it_is_called_a_parse_failure(tmp_path):
    text = _report(tmp_path, empty_docs=[("d3", "P1", True), ("d4", "P1", False)])
    assert "(2): 1 carry no reference-shaped token anywhere (an empty package table - not a failure), 1 carry one" in text
    assert "d3/P1" in text and "d4/P1" not in text
