"""A translated document is not read when the English version of the same kind is on file (paragraphs.translations)."""
from wbg_portfolio.prepare import paragraphs


def doc(i, projects, kind, lang):
    return {"doc_id": i, "project_ids": projects, "doc_kind": kind, "lang": lang}


def test_only_a_translation_with_an_english_twin_of_the_same_kind_is_left_out():
    docs = [doc("1", "P1", "pad", "English"), doc("2", "P1", "pad", "Spanish"),
            doc("3", "P2", "pad", "Arabic"),                                   # no English version: read
            doc("4", "P1", "restructuring", "French"),                         # another kind: read
            doc("5", "P3|P1", "pad", "Russian"), doc("6", "P4", "pad", "")]
    assert paragraphs.translations(docs) == {"2": "1", "5": "1"}
