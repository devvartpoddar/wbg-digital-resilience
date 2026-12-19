"""Components of a project: headings read from the text, rows numbered by name, the reader's cache
key and the report (prepare/components.py). The tables' own reading is in test_component_tables.py."""
import json
import sys
import time

from wbg_portfolio.prepare import component_tables, components
from wbg_portfolio.shared import files, long_steps


def _rows(text, block="heading"):
    rows, pos = [], 0
    for line in text.splitlines(keepends=True):
        rows.append({"char_start": pos, "char_end": pos + len(line.rstrip("\n")),
                     "block": block, "page_from": 1})
        pos += len(line)
    return rows


def test_an_exchange_rate_line_is_not_a_subcomponent():
    text = "5.72 BRL = US$1\nComponent 2: Rural Radio Masts"
    rows = [{"block": "heading", "char_start": "0", "char_end": "15", "page_from": "2"},
            {"block": "heading", "char_start": "16", "char_end": str(len(text)), "page_from": "9"}]
    got = components.read_headings(rows, text)
    assert [(c["level"], c["number"]) for c in got] == [("component", "2")]


def test_a_title_leading_in_a_list_is_read_as_a_heading():
    text = ("Component 3: Shared Data Hosting. The proposed changes include:\n(a) a new "
            "site;\n(b) backup power.\n\nComponent 4 will finance the remaining works.\n"
            "(a) roads.")
    cut = text.index("\n\n")
    rows = [{"block": "narrative", "char_start": "0", "char_end": str(cut), "page_from": "5"},
            {"block": "narrative", "char_start": str(cut + 2), "char_end": str(len(text)),
             "page_from": "5"}]
    got = components.read_headings(rows, text)
    assert [(c["level"], c["number"]) for c in got] == [("component", "3")]
    assert got[0]["name"].startswith("Shared Data Hosting")


def test_read_headings_takes_a_bare_decimal_heading_only_under_its_component():
    text = "1.2 Sectoral Context\nComponent 1: Connectivity\n1.2 Last-mile access\n"
    rows, pos = [], 0
    for line in text.splitlines(keepends=True):
        rows.append({"char_start": pos, "char_end": pos + len(line.rstrip("\n")),
                     "block": "heading", "page_from": 1})
        pos += len(line)
    found = components.read_headings(rows, text)
    assert [(r["level"], r["number"]) for r in found] == [("component", "1"),
                                                          ("subcomponent", "1.2")]
    assert found[1]["name"] == "Last-mile access"


def test_a_table_without_numbers_takes_them_from_the_names():
    """A restructuring table that prints no numbers and lists component 2
    first is numbered by name from the headings, not by row order (invented
    names)."""
    from wbg_portfolio.shared.join_keys import name_key

    def row(source, number, name, printed=None, doc="D2"):
        r = {"doc_id": doc, "project_ids": "P1", "source": source, "level": "component",
             "number": number, "name": name, "name_key": name_key(name)}
        if printed is not None:
            r["number_printed"] = printed
        return r
    rows = [row("heading", "1", "Building the Backbone Network", doc="D1"),
            row("heading", "2", "Digital Services for Citizens", doc="D1"),
            row("heading", "3", "Project Management and Coordination", doc="D1"),
            row("restructuring", "1", "Digital Services for Citizens", False),
            row("restructuring", "2", "Building the Backbone Network", False),
            row("restructuring", "3", "Project Management", False),
            row("restructuring", "4", "Contingent Emergency Response", False),
            row("datasheet", "7", "Printed Seven", True)]
    components.number_by_name(rows)
    got = {r["name"]: r["number"] for r in rows if r["source"] != "heading"}
    assert got == {"Digital Services for Citizens": "2", "Building the Backbone Network": "1",
                   "Project Management": "3", "Contingent Emergency Response": "4",
                   "Printed Seven": "7"}


def test_read_headings_finds_lettered_components_and_subcomponents():
    text = ("Component A: Rules and Institutions (US$5.5 million)\n"
            "Subcomponent A.1: Spectrum Rules\n"
            "Component B: Shared Masts\n"
            "B.1 Tower Sites\n"
            "Component B.2: Backup Power\n"
            "Component C1: Training\n")
    found = components.read_headings(_rows(text), text)
    assert [(r["level"], r["number"]) for r in found] == [
        ("component", "A"), ("subcomponent", "A.1"), ("component", "B"),
        ("subcomponent", "B.1"), ("subcomponent", "B.2"), ("subcomponent", "C.1")]
    assert found[0]["cost_usd_m"] == "5.50"
    assert found[1]["name"] == "Spectrum Rules"


def _heading_cost(heading):
    return components.heading_cost(components.component_tags.COST_IN_TEXT.search(heading))


def test_a_heading_cost_is_read_in_millions_as_a_table_cost_is():
    assert _heading_cost("Component 1: Roads (US$58,000,000)") == "58.00"
    assert _heading_cost("Component 1: Roads (US$5.5 million)") == "5.50"
    assert _heading_cost("Component 1: Roads (USD 2m equivalent)") == "2.00"
    assert _heading_cost("Component 1: Roads (US$1.2 billion)") == "1200.00"
    assert _heading_cost("Component 1: Roads (US$45)") == "45.00"
    assert _heading_cost("Component 1: Roads") == ""


def test_a_heading_cost_in_another_currency_is_left_blank():
    assert _heading_cost("Component 2: Masts (EUR 10 million)") == ""
    assert _heading_cost("Component 2: Masts (SDR 4.5 million)") == ""
    assert _heading_cost("Component 2: Masts (€ 10 million)") == ""


def test_read_headings_stores_the_converted_cost_and_strips_it_from_the_name():
    text = "Component 1: Roads (US$58,000,000)\nComponent 2: Masts (EUR 10 million)\n"
    found = components.read_headings(_rows(text), text)
    assert [(r["name"], r["cost_usd_m"]) for r in found] == [("Roads", "58.00"), ("Masts", "")]


def test_the_table_cache_key_follows_the_dollars_setting(monkeypatch):
    before = components._reader_version()
    monkeypatch.setattr(component_tables, "DOLLARS_FROM", component_tables.DOLLARS_FROM + 1)
    assert components._reader_version() != before


def test_the_report_names_a_table_that_could_not_be_read(tmp_path, monkeypatch):
    data = tmp_path / "data"
    text = "Component name and cost of the work.\n\nMore words follow here for the record."
    (data / "raw" / "pdf").mkdir(parents=True)
    (data / "raw" / "pdf" / "D1.pdf").write_bytes(b"%PDF")
    (data / "appraisal" / "text").mkdir(parents=True)
    (data / "appraisal" / "text" / "D1.txt").write_text(text, encoding="utf-8")
    doc = {"doc_id": "D1", "project_ids": "P1", "doc_kind": "pad",
           "disclosure_date": "2024-01-01", "pdf_sha256": "shaD1"}
    para = {"paragraph_id": "D1:p1", "doc_id": "D1", "char_start": 0, "char_end": 36,
            "page_from": 3, "block": "narrative"}
    files.write_csv(str(data / "raw" / "documents.csv"), list(doc), [doc])
    files.write_csv(str(data / "appraisal" / "paragraphs.csv"), list(para), [para])
    (data / "reports").mkdir()

    def hang(path, pages):
        time.sleep(60)
    monkeypatch.setattr(components, "read_table_pages", hang)
    monkeypatch.setattr(long_steps, "pdf_seconds", lambda p: 1)
    monkeypatch.setattr(sys, "argv", ["components.py", "--data", str(data)])
    components.main()
    report = (data / "reports" / "components.txt").read_text()
    assert "tables not read this run (tried again next run): 1" in report
    assert "  D1  " in report
    assert json.loads((data / "appraisal" / "cache" / "components_cache.json").read_text()) == {}
    long_steps.SKIPPED.clear()
