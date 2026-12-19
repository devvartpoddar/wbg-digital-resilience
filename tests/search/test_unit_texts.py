"""The text embedded for a unit (src/wbg_portfolio/search/unit_texts.py)."""
import hashlib
import os

import pytest

from wbg_portfolio.search import unit_texts


def test_a_list_item_is_embedded_with_its_lead_in(tmp_path):
    text = "The project will finance:\n(a) towers;"
    os.makedirs(tmp_path / "appraisal" / "text")
    (tmp_path / "appraisal" / "text" / "D.txt").write_text(text, encoding="utf-8")
    item = "(a) towers;"
    row = {"unit_id": "D:p00001:s002", "doc_id": "D", "char_start": "26",
           "char_end": str(len(text)), "text_sha256": hashlib.sha256(item.encode()).hexdigest(),
           "lead_in_start": "0", "lead_in_end": "25"}
    order, unique, _ = unit_texts.resolve(str(tmp_path), [row], 28_000)
    want = "The project will finance:\n(a) towers;"
    assert order == [("D:p00001:s002", hashlib.sha256(want.encode()).hexdigest())]
    assert list(unique.values()) == [want]


def test_a_section_context_goes_in_front_of_the_text(tmp_path):
    os.makedirs(tmp_path / "appraisal" / "text")
    (tmp_path / "appraisal" / "text" / "D.txt").write_text("Towers are raised.", encoding="utf-8")
    row = {"unit_id": "D:p1", "paragraph_id": "D:p1", "doc_id": "D", "char_start": "0", "char_end": "18",
           "text_sha256": hashlib.sha256(b"Towers are raised.").hexdigest()}
    paras = {"D:p1": {"section_title": "Design", "component_name": "Towers"}}
    _, unique, _ = unit_texts.resolve(str(tmp_path), [row], 28_000, "unit_id", "section", paras)
    assert list(unique.values()) == ["Section: Design. Component: Towers.\nTowers are raised."]


def test_a_text_over_the_ceiling_stops_rather_than_being_cut(tmp_path):
    os.makedirs(tmp_path / "appraisal" / "text")
    (tmp_path / "appraisal" / "text" / "D.txt").write_text("Towers are raised.", encoding="utf-8")
    row = {"unit_id": "D:p1", "doc_id": "D", "char_start": "0", "char_end": "18",
           "text_sha256": hashlib.sha256(b"Towers are raised.").hexdigest()}
    with pytest.raises(SystemExit, match="ceiling"):
        unit_texts.resolve(str(tmp_path), [row], 10)
