"""Sentences are cut from a paragraph by offsets (prepare/sentences.py)."""
import pytest

from wbg_portfolio.prepare import sentences


@pytest.mark.parametrize("text,expected", [
    ("38. Component 3 seeks to enhance, e.g. data centres. It will finance U.sentences. kit.",
     ["38. Component 3 seeks to enhance, e.g. data centres.", "It will finance U.sentences. kit."]),
    ("The project will finance: (a) towers; (b) fiber. No. 5 is excluded.",
     # Each item of an inline list is its own sentence, however short.
     ["The project will finance:", "(a) towers;", "(b) fiber.", "No. 5 is excluded."]),
    ("It costs US$3.2 million (see Annex 2). Mr. J. Smith agreed.",
     ["It costs US$3.2 million (see Annex 2).", "Mr. J. Smith agreed."]),
    ("No full stop at the end", ["No full stop at the end"]),
])
def test_sentence_split(text, expected):
    assert [text[a:b] for a, b in sentences.split(text)] == expected


def test_sentence_offsets_index_the_paragraph():
    text = "This is the first one. This is the second one."
    spans = sentences.split(text)
    assert spans == [(0, 22), (23, 46)]


def test_a_sentence_of_fewer_than_three_words_is_not_cut_off():
    text = "See above. The project will finance towers."
    assert [text[a:b] for a, b in sentences.split(text)] == [text]


def test_an_inline_list_is_split_one_item_per_sentence():
    t = ("The Project draws on: (a) civil registration systems; (b) national "
         "identification systems; and (c) legal frameworks for privacy. It also draws "
         "on other projects.")
    assert [t[a:b] for a, b in sentences.split(t)] == [
        "The Project draws on:", "(a) civil registration systems;",
        "(b) national identification systems; and",
        "(c) legal frameworks for privacy.", "It also draws on other projects."]


def test_a_list_set_out_line_by_line_splits_one_item_per_sentence():
    t = ("36. Sub-component 1.2 will finance consultancies for:\n(a) technical "
         "analysis;\n(b) towers; and\n(c) procurement support.")
    assert [t[a:b] for a, b in sentences.split(t)] == [
        "36. Sub-component 1.2 will finance consultancies for:", "(a) technical analysis;",
        "(b) towers; and", "(c) procurement support."]
    # A one-word item stands alone on its own line.
    t = "The project will finance:\nFiber\nTowers"
    assert [t[a:b] for a, b in sentences.split(t)] == ["The project will finance:", "Fiber", "Towers"]


@pytest.mark.parametrize("answer", ["N/A", "N/A.", "None", "Not applicable."])
def test_a_form_answer_alone_is_not_a_sentence(answer):
    t = f"Describe any project alternatives considered to avoid impacts. {answer}"
    assert [t[a:b] for a, b in sentences.split(t)] == [
        "Describe any project alternatives considered to avoid impacts."]


@pytest.mark.parametrize("text,expected", [
    ("Training was given on: a) civil registration; b) national ID; and c) privacy law.",
     ["Training was given on:", "a) civil registration;", "b) national ID; and",
      "c) privacy law."]),
    ("Training was given on: a. civil registration; b. national ID; and c. privacy law.",
     ["Training was given on:", "a. civil registration;", "b. national ID; and",
      "c. privacy law."]),
    ("The unit will work on: i. data centres; ii. fibre routes; iv) towers.",
     ["The unit will work on:", "i. data centres;", "ii. fibre routes;", "iv) towers."]),
    ("The unit will work on: 1) data centres; 2) fibre routes.",
     ["The unit will work on:", "1) data centres;", "2) fibre routes."]),
])
def test_every_enumerator_form_opens_an_inline_list_item(text, expected):
    assert [text[a:b] for a, b in sentences.split(text)] == expected


@pytest.mark.parametrize("text", [
    "Mr. J. Smith of the U.sentences. office agreed on a budget of US$3.2 million.",
    "The case Smith v. Jones was cited, and the ratio was 4.5 to 1 overall.",
    "38. Component 3 seeks to enhance the data centres of the ministry.",
])
def test_initials_decimals_and_paragraph_numbers_are_not_list_markers(text):
    assert [text[a:b] for a, b in sentences.split(text)] == [text]


def test_every_enumerator_form_marks_a_list_item():
    for item in ("(a) towers;", "a) towers;", "a. towers;", "ii. towers;", "iv) towers;",
                 "1) towers;", "(xii) towers;"):
        assert sentences.ITEM_MARKER.match(item), item
    for not_item in ("J. Smith agreed.", "U.sentences. agencies", "3.2 million", "38. Component 3",
                     "e.g. towers", "A. Background"):
        assert not sentences.ITEM_MARKER.match(not_item), not_item


def test_a_list_separated_by_commas_splits_when_its_markers_run_in_sequence():
    t = ("The agency is responsible for (a) setting the toll tariff, (b) running the toll "
         "stations and collecting tolls, and (c) raising revenue for maintenance.")
    assert [t[a:b] for a, b in sentences.split(t)] == [
        "The agency is responsible for (a) setting the toll tariff,",
        "(b) running the toll stations and collecting tolls, and",
        "(c) raising revenue for maintenance."]
    t = "The project will (i) build towers, (ii) lay fibre, and (iii) train staff in the regions."
    assert len(sentences.split(t)) == 3


@pytest.mark.parametrize("text", [
    # A cross-reference in brackets begins no list.
    "This is covered elsewhere (see (a) above), (b) is not relevant to the towers.",
    # Markers out of sequence are not a list.
    "The unit will do (a) planning, (c) monitoring of works across the regions.",
    # A single marker after a comma, with no list begun.
    "The towers are listed in the annex, (b) refers to the fibre routes there.",
])
def test_a_comma_before_a_marker_out_of_a_list_is_not_a_boundary(text):
    assert [text[a:b] for a, b in sentences.split(text)] == [text]


def test_a_list_marker_is_followed_in_sequence_by_its_successors():
    assert sentences.next_markers("a") == {"b"}
    assert sentences.next_markers("3") == {"4"}
    assert sentences.next_markers("ii") == {"iii"}
    assert sentences.next_markers("i") == {"j", "ii"}
    assert sentences.next_markers("xx") == set()
