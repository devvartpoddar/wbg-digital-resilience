"""The About page (web/about.py): a sentence that restates a setting reads the published setting."""
import pytest

pytest.importorskip("kit")
from wbg_portfolio.web import about

FLOORS = {"floor.default": 0.5, "floor.types": 0.6, "asset.floor": 0.8, "link.asset_yes": 0.67, "link.strong_yes": 0.7,
          "band.low": 0.3, "band.context": 0.8, "band.second_grade": 2.0, "digital.floor": 0.5}


def _counts(**more):
    return {"floors": FLOORS, "labels": {"measures": 26, "assets": 4, "types": 160}, "projects": {"cohort": 60},
            "models": {"decision": "d-model", "embedding": "e-model", "chat": "c-model", "embedding_dimensions": 3072},
            "sectors": ["energy", "health"], **more}


def test_which_operations_are_kept_is_the_published_setting():
    yes = about.page(_counts(settings={"ipf_only": True}, projects={"cohort": 60, "in_scope": 50}))
    no = about.page(_counts(settings={"ipf_only": False}, projects={"cohort": 60, "in_scope": 50}))
    unknown = about.page(_counts(projects={"cohort": 60, "in_scope": 50}))
    assert "that are investment project financing and that have" in yes and "Investment project financing" in yes
    assert "that are investment project financing" not in no and "Operations counted" in no
    assert "that are investment project financing" not in unknown
    assert "Only investment project financing is kept." in about._kept_operations({"settings": {"ipf_only": True}})
    assert "every financing type" in about._kept_operations({"settings": {"ipf_only": False}})
    assert about._kept_operations({}) == ""


def test_a_threshold_the_store_does_not_hold_reads_not_available():
    html = about.page({"floors": {}})
    assert "not available" in html and "0.80" not in html


def test_the_page_names_the_families_and_the_sets_from_the_code_and_says_family_not_group():
    html = about.page(_counts())
    assert "climate resilience; cloud, datacenters and data; digital access solutions" in html
    assert "The cohort has three sets" in html and "Three models" not in html
    assert "four assets" not in html and "Not run in this release" not in html and "switched off" not in html


def test_the_figure_is_one_svg_with_the_counts_it_was_given():
    svg = about.figure({**_counts(), "text": {"sentences": 1234, "documents": 56}})
    assert svg.startswith("<svg") and "1,234 sentences" in svg and "56 documents" in svg


def test_the_cohort_row_note_reads_the_sets_from_the_one_list():
    assert about._sets_note({"set_digital": 8, "set_digital_contributor": 3, "set_sectoral": 1}) == \
        "8 digital-led, 3 digital contributor and 1 sectoral projects."
    assert about._sets_note({"set_digital": 8, "set_digital_contributor": None, "set_sectoral": 1}) == ""
