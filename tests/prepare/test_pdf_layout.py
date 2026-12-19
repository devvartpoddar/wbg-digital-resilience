"""The PDF reader's rules and the sentence splitter, on invented line text and
character records shaped like pdfplumber's; no PDF needed.

Layout features that hid a heading in real documents, reproduced with invented text:
a bold component title ending in a full stop, section titles set in the body font, and a
run-in title whose first full stop sits behind 'Component 1'."""
import os
import pytest

from wbg_portfolio.prepare import pdf_layout as PL
from wbg_portfolio.prepare import component_tags


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _chars(spec, font="Calibri"):
    """[(text, size, bottom)] -> character records laid left to right."""
    out, x = [], 0.0
    for text, size, bottom in spec:
        out.append({"text": text, "size": size, "bottom": bottom, "x0": x,
                    "x1": x + size * 0.5, "fontname": font, "upright": True})
        x += size * 0.5
    return out


def _line(chars):
    return {"text": "".join(c["text"] for c in chars), "chars": chars}


def test_a_raised_small_digit_is_a_footnote_marker_and_goes():
    chars = _chars([(c, 11, 100) for c in "process"] + [("1", 7, 96), ("2", 7, 96)]
                   + [(" ", 11, 100)] + [(c, 11, 100) for c in "next"])
    assert PL._line_text(_line(chars), chars, 11) == "process next"


def test_a_lowered_small_digit_is_a_subscript_and_stays():
    chars = _chars([("C", 11, 100), ("O", 11, 100), ("2", 7, 102)])
    assert PL._line_text(_line(chars), chars, 11) == "CO2"


def test_a_footnote_keeps_its_whole_opening_number():
    chars = _chars([("4", 6, 96), ("3", 6, 96), (" ", 9, 100)] + [(c, 9, 100) for c in "ITU"])
    assert PL._line_text(_line(chars), chars, 9).startswith("43")


def test_a_symbol_font_bullet_becomes_a_bullet():
    chars = _chars([("y", 11, 100)], font="Wingdings") + \
        _chars([(" ", 11, 100)] + [(c, 11, 100) for c in "Item"])
    assert PL._line_text(_line(chars), chars, 11) == "• Item"


@pytest.mark.parametrize("line,expected", [
    ("V. KEY RISKS 25", True),
    ("ANNEX 3: Climate Risks and Proposed Actions 48", True),
    ("V. KEY RISKS", False),
    ("The project will connect 25", False),
])
def test_a_contents_entry_without_leaders_is_recognised(line, expected):
    assert PL._contents_entry(line) is expected


@pytest.mark.parametrize("line,before,expected", [
    ("• Inclusion of women", "the following:", True),
    ("(ii) above; and support for", "as described in sub-part", False),
    # The next item of a list the paragraph began inline continues it.
    ("(ii) establishment of a centre", "support for (i) a study;", False),
    ("23. The project will", "as a result.", True),
    ("23. The project will", "reaching about", False),
])
def test_an_enumerator_only_opens_a_block_after_a_stopping_point(line, before, expected):
    assert PL._opens_block(line, before) is expected


def test_dehyphenation_follows_the_document():
    vocab = {"infrastructure"}
    assert PL._dehyphenate("national infra-", "structure plan", vocab) == \
        "national infrastructure plan"
    assert PL._dehyphenate("climate-", "resilient towers", vocab) == \
        "climate-resilient towers"
    assert PL._dehyphenate("national", "plan", vocab) == "national plan"


@pytest.mark.parametrize("text,expected", [
    ("See https://www.example.org/report.pdf for details.", "See [link] for details."),
    ("Source: www.example.org/en/ country/overview. More.", "Source: [link] More."),
    ("Data from the agency (2021).", "Data from the agency (2021)."),
])
def test_a_web_address_becomes_a_link_marker(text, expected):
    assert PL.URL.sub("[link]", text) == expected


def test_a_rotated_character_is_dropped_and_a_level_one_kept():
    assert PL._not_rotated({"object_type": "char", "matrix": (1, 0, 0, 1, 5, 5)})
    assert not PL._not_rotated({"object_type": "char", "matrix": (0, 1, -1, 0, 5, 5)})
    assert PL._not_rotated({"object_type": "rect"})


def test_a_list_begun_inline_carries_on_across_a_line_break():
    before = "57. The Project draws on best practices on: (a) civil registration systems;"
    assert PL._opens_block("(b) national identification systems; (c) legal", before) is False
    # A paragraph that is itself a list item: the next item is its own.
    assert PL._opens_block("(b) next item", "(a) first item of a bulleted list;") is True
    # Only the next marker in sequence continues the list.
    assert PL._opens_block("(c) a later item", "on: (a) civil registration;") is True


def test_a_character_drawn_off_the_page_is_dropped():
    keep = PL._on_page((0, 0, 600, 800))
    char = {"object_type": "char", "x0": 10, "x1": 15, "top": 100, "bottom": 110}
    assert keep(char)
    assert not keep(dict(char, x0=-110, x1=-105))     # the stamp left of the page
    assert keep(dict(char, x0=-2, x1=3))              # half on the page stays
    assert keep({"object_type": "rect", "x0": -50, "x1": -40, "top": 0, "bottom": 5})


def test_a_component_title_is_neither_a_lead_in_nor_a_list_item():
    assert PL._title_line("Component 2: Public Sector Support for Digital Economy")
    assert PL._title_line("Sub-component 2.3: Building a National Data Center (US$5.5 million)")
    assert not PL._title_line("Component 2 will finance the following activities.")
    assert not PL._title_line("Component 2: Public Sector Support\nIntegrated platforms")


def test_a_title_set_as_a_bullet_is_still_a_title():
    assert PL._title_line("• Sub-component 2.3: Building a National Data Center")


def test_a_glued_footnote_number_goes_but_a_version_number_stays():
    from collections import Counter
    from wbg_portfolio.prepare import pdf_layout as P
    stats = Counter()
    defined = {6, 44}
    assert P.strip_inline_marks("as hoped44 for", defined, stats) == "as hoped for"
    assert P.strip_inline_marks("routed over IPv6 and Wi-Fi6 links", defined, stats) == \
        "routed over IPv6 and Wi-Fi6 links"
    assert P.strip_inline_marks("under IDA19 terms", defined, stats) == "under IDA19 terms"
    assert P.strip_inline_marks("in phase6 of", {3}, stats) == "in phase6 of"
    assert stats["inline_marks_removed"] == 1


def _typed(size, text, top=0):
    return {"size": size, "text": text, "top": top}


def test_footnotes_are_the_small_numbered_type_at_the_foot_of_a_page():
    page = [_typed(11, "Body text runs here."), _typed(11, "More body text."),
            _typed(9, "12 World Bank. 2022. A report."), _typed(9, "a second line of it")]
    assert PL._footnote_start(page, 11) == 2


def test_an_annex_set_a_point_smaller_keeps_its_text_above_its_footnotes():
    page = [_typed(10, "Annex text in smaller type.")] * 30 + \
        [_typed(9, "72 Areas to be covered."), _typed(9, "the footnote goes on")]
    assert PL._footnote_start(page, 11) == 30


def test_a_page_set_small_with_no_footnote_is_not_a_footnote():
    page = [_typed(10, "Annex text in smaller type.")] * 30
    assert PL._footnote_start(page, 11) == 30


def test_a_short_carried_footnote_below_body_text_is_a_footnote():
    page = [_typed(11, "Body text.")] * 20 + [_typed(9, "continued from the page before.")]
    assert PL._footnote_start(page, 11) == 20


def test_footnotes_in_the_texts_own_small_type_start_after_the_gap():
    page = [_typed(11, "ANNEX 2: GENDER ANALYSIS", 100)] + \
        [_typed(9, "Benin: women used the internet less,63 such as", 150 + 11 * i) for i in range(30)] + \
        [_typed(9, "63 World Bank. 2025. Benin gender data.", 500), _typed(9, "64 Afrobarometer. 2020.", 511)]
    assert PL._footnote_start(page, 11) == 31


def test_a_bulleted_line_hung_left_of_a_table_is_in_the_table():
    box = (36, 90, 576, 709)
    bullet = {"x0": 23, "x1": 560, "top": 179, "bottom": 189}
    assert PL._in_box(bullet, box)
    # A line beside the table, mostly outside it, is not.
    assert not PL._in_box({"x0": 0, "x1": 60, "top": 179, "bottom": 189}, box)
    # Nor one above it.
    assert not PL._in_box({"x0": 40, "x1": 500, "top": 50, "bottom": 60}, box)


def test_two_footnotes_printed_on_one_line_are_two_footnotes():
    line = ("Data from the monthly report of the agency, February 2023 14 A joint study "
            "conducted in the region has shown the effect.")
    assert PL._footnote_pieces(line, 13) == [
        ("Data from the monthly report of the agency, February 2023", 13),
        ("14 A joint study conducted in the region has shown the effect.", 14)]
    # A number that is not the next footnote, or not at a footnote's end, stays.
    assert len(PL._footnote_pieces("There were 14 Member States in 2020.", 13)) == 1
    assert len(PL._footnote_pieces("Report of 15 Agencies in 2020.", 13)) == 1
    assert PL._footnote_pieces("See https://example.org/x 8 The survey covered it.", 7)[1] == \
        ("8 The survey covered it.", 8)


def test_footnotes_read_as_body_text_are_one_unit_each():
    from collections import Counter
    # The next footnote on a line of its own opens a new unit.
    assert PL._starts_next_note("10 Average price data from 2021.",
                                "9 Ministry of Transport Statistical Annual Report")
    assert PL._starts_next_note("15 The third note.", "13 Data from 2023 14 A joint study")
    assert not PL._starts_next_note("10 Average price.", "38. Component 3 will finance")
    assert not PL._starts_next_note("11 Average price.", "9 Ministry of Transport")
    # Footnotes joined inline into one body unit are cut apart.
    units = [["body", "13 Data from the agency, February 2023 14 A joint study was done. "
              "15 The third note is here.", 3, 3, {"src": [10, 90]}],
             ["body", "The project will finance 14 Towers in 2023 15 Districts.", 3, 3, {}]]
    got = PL._split_glued_notes(units, Counter())
    assert [u[1] for u in got] == [
        "13 Data from the agency, February 2023", "14 A joint study was done.",
        "15 The third note is here.", "The project will finance 14 Towers in 2023 15 Districts."]
    assert got[1][4]["src"] == [10, 90] and got[1][4]["src"] is not got[0][4]["src"]


def _ln(text, bold=False, x0=36.0, x1=300.0):
    return {"text": text, "bold": bold, "x0": x0, "x1": x1}


def test_a_bold_component_title_ending_in_a_full_stop_is_a_heading():
    assert PL._stopped_title(_ln("Component 5: Emergency Response Component, ERC (US$0).", True))
    # Not bold, no colon after the number, or a long sentence: body.
    assert not PL._stopped_title(_ln("Component 5: Emergency Response Component (US$0).", False))
    assert not PL._stopped_title(_ln("Component 1 will finance the roads.", True))
    assert not PL._stopped_title(_ln("Component 2: " + "word " * 40 + "end.", True))


def test_lettered_titles_follow_a_numeral_title_in_order_without_a_bold_font():
    state, width = {"letter": None}, 540
    # Before any numeral title, a lettered line is nothing.
    assert not PL._section_title(_ln("A. Project Objective"), state, width)
    assert PL._section_title(_ln("II. PROJECT DESCRIPTION"), state, width)
    assert PL._section_title(_ln("A. Project Objective"), state, width)
    assert not PL._section_title(_ln("C. Skipped Letter"), state, width)       # out of order
    assert not PL._section_title(_ln("B. Ends like a sentence."), state, width)
    assert PL._section_title(_ln("B. Theory of Change"), state, width)
    assert not PL._section_title(_ln("B. Theory of Change"), state, width)     # B is used
    # A numeral title resets the run.
    assert PL._section_title(_ln("III. PROJECT IMPLEMENTATION"), state, width)
    assert PL._section_title(_ln("A. Institutional Arrangements"), state, width)


BODY = "Helvetica"
FILLER = ("The project will support the reform of public agencies and the people who work in "
          "them over the coming years, and the financing is described in the table below.")


def _invented_pdf(path, rows):
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    y = 740
    for text, font, gap in rows:
        y -= gap
        c.setFont(font, 11)
        c.drawString(36, y, text)
    c.save()


def _read(path):
    import pdfplumber
    with pdfplumber.open(str(path)) as pdf:
        return PL.extract(pdf, [])


def test_titles_set_in_the_body_font_still_open_sections(tmp_path):
    pytest.importorskip("reportlab")
    rows = [("I. STRATEGIC CONTEXT", BODY, 20), ("A. Country Context", BODY, 20),
            ("1. " + FILLER, BODY, 20), ("II. PROJECT DESCRIPTION", BODY, 40),
            ("A. Project Objective", BODY, 20), ("2. " + FILLER, BODY, 20),
            ("B. Components", BODY, 40), ("3. " + FILLER, BODY, 20)]
    _invented_pdf(tmp_path / "a.pdf", rows)
    text, spans, _ = _read(tmp_path / "a.pdf")
    units = [(text[a:b][:25], path, block) for a, b, path, _t, block, *_ in spans]
    assert ("II. PROJECT DESCRIPTION", "II", "heading") in units
    assert ("A. Project Objective", "II.A", "heading") in units
    assert ("B. Components", "II.B", "heading") in units
    para = [u for u in units if u[0].startswith("2. ")][0]
    assert para[1] == "II.A" and para[2] == "narrative"


def test_a_bold_component_title_with_a_full_stop_is_not_run_into_the_paragraph_above(tmp_path):
    pytest.importorskip("reportlab")
    rows = [("I. PROJECT DESCRIPTION", "Helvetica-Bold", 20),
            ("21. " + FILLER, BODY, 30),
            ("Component 5: Contingent Emergency Response Component, CERC (US$0).",
             "Helvetica-Bold", 16),
            ("22. Following an eligible crisis, the government may ask for funds to be moved.",
             BODY, 16)]
    _invented_pdf(tmp_path / "b.pdf", rows)
    text, spans, _ = _read(tmp_path / "b.pdf")
    units = [(text[a:b], block) for a, b, _p, _t, block, *_ in spans]
    assert ("Component 5: Contingent Emergency Response Component, CERC (US$0).",
            "heading") in units
    assert not any("agencies" in t and "Component 5" in t for t, _ in units)


def test_a_run_in_title_numbered_with_a_full_stop_keeps_its_name():
    """'21. Component 1. Public finance (US$3 million). ...': the paragraph's first full stop
    sits behind 'Component 1', so cutting there left an empty name."""
    t = component_tags.Tagger()
    tail = (" The component will finance work on budgets, audits and registries across ministries,"
            " including training for staff, new reports and a review of the rules in each district.")
    assert t.see("21. Component 1. Expenditure management strengthening (US$3.0 million)." + tail,
                 "narrative", "II.B") == ("1", "")
    assert t.comp_name == "Expenditure management strengthening"
    assert t.see("22. Subcomponent 1.1. Budget system enhancement. This subcomponent will finance "
                 "the budget system, its training and its reports for ministries and districts, together "
                "with a review of the rules that each ministry follows when it plans its spending.",
                 "narrative", "II.B") == ("1", "1.1")
    assert t.sub_name == "Budget system enhancement"
