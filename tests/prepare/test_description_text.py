"""Cleaning one procurement description (src/wbg_portfolio/prepare/description_text.py): folding, the
lot, phase and rebid marks, the other cells, the reference, the language and the placeholder flag. Invented
descriptions, shaped like the plans' wrap artefacts, in four languages."""
import pytest

from wbg_portfolio.prepare import description_text
from wbg_portfolio.shared import files


def test_folds_the_same_glyphs_the_appraisal_side_folds():
    """CHAR_MAP is imported, not copied. Symbol and Wingdings put the same code
    points in both corpora, and the fix on the appraisal side cost two rounds."""
    assert description_text.collapse("Supply\u00a0of  fibre\u2010optic \uf0b7 cable") == \
        "Supply of fibre-optic \u2022 cable"


def test_collapses_whitespace_and_trims():
    assert description_text.collapse("  Supply\n\t of   cable  ") == "Supply of cable"


def test_does_not_nfkc_normalise():
    """A comparison operator is not two characters."""
    assert description_text.collapse("a\u2264b") == "a\u2264b"



def test_folds_a_matching_copy_and_keeps_the_original():
    marks = description_text.split_markers("Supply of ICT Equipment")
    assert marks["description"] == "Supply of ICT Equipment"



def test_splits_lot_phase_and_rebid_into_columns():
    """The card's worked example. One string in, a description, a lot and a
    rebid flag out - which linking a plan package to its award depends on."""
    marks = description_text.split_markers("FIBER OPTIC CABLE SUPPLY - LOT 2 (REBID)")
    assert marks["lot_or_phase"] == "Lot 2"
    assert marks["is_rebid"] is True
    assert marks["description"] == "FIBER OPTIC CABLE SUPPLY"
    assert "LOT" not in marks["description"].upper()
    assert "REBID" not in marks["description"].upper()


def test_keeps_the_digits_it_has_to():
    """Digits are kept: in this corpus 'Lot 2' distinguishes a package, where in
    an appraisal paragraph a digit is usually a footnote marker. prepare/paragraphs.py strips
    them; this must not."""
    marks = description_text.split_markers("Supply of 3 Desktop Computers")
    assert marks["description"] == "Supply of 3 Desktop Computers"
    assert marks["lot_or_phase"] == ""


def test_reads_phase_and_the_french_lot_forms():
    assert description_text.split_markers("Fourniture de materiel - Lote 3")["lot_or_phase"] == "Lot 3"
    assert description_text.split_markers("Works - Phase II")["lot_or_phase"] == "Phase II"
    assert description_text.split_markers("Lot No. 4: Laptops")["lot_or_phase"] == "Lot 4"


def test_takes_a_marker_out_only_at_the_edges():
    """Taken from the middle, the words left would not read."""
    marks = description_text.split_markers("Phase 1 and Phase 2 works")
    assert marks["description"] == "Phase 1 and Phase 2 works"
    assert marks["lot_or_phase"] == "Phase 1; Phase 2"
    assert description_text.split_markers("Supply of laptops (Lot 2)")["description"] == "Supply of laptops"


def test_does_not_read_a_broken_word_as_a_phase():
    assert description_text.split_markers("Phase s of works")["lot_or_phase"] == ""
    assert description_text.split_markers("Travaux de rehabilitation (Re-bidding)")["is_rebid"] is True


def test_removes_the_reference_that_is_embedded_in_the_description():
    marks = description_text.split_markers("AA-AGENCY-123456-CS-QCBS - Provision of consulting services")
    assert marks["ref_in_text"] == "AA-AGENCY-123456-CS-QCBS"
    assert marks["description"] == "Provision of consulting services"


def test_leaves_a_leading_code_that_is_not_a_reference():
    marks = description_text.split_markers("LOT 3 Supply of cables")
    assert "Supply of cables" in marks["description"]



@pytest.mark.parametrize("raw,want", [
    ("aa agency 555555 cw rfb", "AA-AGENCY-555555-CW-RFB"),
    ("AA/AGENCY/555555/CW/RFB", "AA-AGENCY-555555-CW-RFB"),
    ("AA_AGENCY_555555_CW_RFB", "AA-AGENCY-555555-CW-RFB"),
    ("AA-AGENCY-555555-CW-RFB", "AA-AGENCY-555555-CW-RFB"),
    ("EDGE- G1A", "EDGE-G1A"),
    ("EDGE \u2013IC6", "EDGE-IC6"),
    ("", ""),
    (None, ""),
])
def test_normalises_case_whitespace_and_separators(raw, want):
    assert description_text.norm_ref(raw) == want


def test_does_not_fuse_a_lot_number_into_a_contract_number():
    """Dropping the separators entirely would make 'A-12-3' and 'A-123'
    the same key, and they are different packages."""
    assert description_text.norm_ref("A-12-3") != description_text.norm_ref("A-123")



@pytest.mark.parametrize("text,want", [
    ("Provision of consulting services for the project", "en"),
    ("Fourniture de vehicules pour les regions du projet", "fr"),
    ("Suministro de equipos para las oficinas del proyecto", "es"),
    ("Fornecimento de equipamentos para as escolas do projeto", "pt"),
    ("", "en"),
    ("XYZ 1234", "en"),
])
def test_detects_the_language_and_never_translates(text, want):
    lang = description_text.detect_lang(text)
    assert lang == want


def test_falls_back_rather_than_guessing_on_a_tie():
    assert description_text.detect_lang("de de de de") == "en"



@pytest.mark.parametrize("text", ["TBD", "Goods", "N/A", "", "AA-AGENCY-123456-CS-QCBS",
                                  "To be determined", "Services"])
def test_flags_a_placeholder(text):
    assert description_text.is_placeholder(text) is True


@pytest.mark.parametrize("text", [
    "Supply, installation and commissioning of network equipment",
    "Rehabilitation of the e-commerce innovation centre",
])
def test_does_not_flag_a_real_description(text):
    assert description_text.is_placeholder(text) is False


def test_hashes_raw_and_cleaned_separately():
    raw = "Supply of cable - LOT 2"
    clean = description_text.split_markers(raw)["description"]
    assert files.sha_text(raw) != files.sha_text(clean)
    assert files.sha_text(raw) == files.sha_text("Supply of cable - LOT 2")


class TestMatchKey:
    """The defect these guard against is silent. A package whose entire purpose
    is data centre infrastructure does not match the term "data center", the
    package drops out of the asset class, and nothing anywhere reports an
    error. These are the tests that make that failure loud."""

    GLUED = ("Delivery and set-up of Storage Equipment,Servers and Network "
             "equipment for the DataCenter Infrastructure of the river districts "
             "- Phase 3")

    def test_glued_term_is_found_after_despacing(self):
        """'Data Center' lost its space when the cell was clipped at the column
        edge. Despacing both sides puts them back in step."""
        assert "data center" not in description_text.collapse(self.GLUED).casefold(), \
            "fixture is wrong - it should carry the glue"
        assert description_text.match_key("data center") in description_text.match_key(self.GLUED)

    def test_terms_that_were_never_glued_still_match(self):
        for term in ("storage equipment", "network equipment", "infrastructure"):
            assert description_text.match_key(term) in description_text.match_key(self.GLUED), term

    def test_match_key_is_case_and_whitespace_free(self):
        assert description_text.match_key("  Data   CENTER\tinfrastructure ") == "datacenterinfrastructure"

    def test_match_key_changes_no_character(self):
        """The whole argument rests on the glue only ever DELETING a space. If
        match_key altered a character, two strings could match that do not
        share their letters, and the reasoning would not hold."""
        for text in (self.GLUED, "Réhabilitation du réseau", "LOT 2 (REBID)"):
            assert description_text.match_key(text) == "".join(
                c for c in description_text.collapse(text).casefold() if not c.isspace())

    def test_published_text_is_untouched(self):
        """match_key is for matching. The published string keeps its spaces,
        its case and its punctuation, because a person reads it."""
        assert description_text.collapse(self.GLUED) == self.GLUED
        assert "DataCenter" in self.GLUED


def test_a_loan_number_between_wrapped_lines_is_taken_out():
    desc, cells = description_text.split_cells("Study of solar mini-gr IDA / 12345 ids for clinics")
    assert desc == "Study of solar mini-gr ids for clinics"
    assert cells == ""


def test_the_cells_after_a_loan_number_are_cut_off():
    desc, cells = description_text.split_cells(
        "Revue annuelle IDA / X1234 1. Cadre favorable A posteriori "
        "Sélection fondée sur la qualité et le coût Open - National")
    assert desc == "Revue annuelle"
    assert cells.startswith("1. Cadre favorable")


def test_review_method_and_approach_are_cut_off():
    desc, cells = description_text.split_cells("Supply of laptops Post Request for Bids Open - National")
    assert desc == "Supply of laptops"
    desc, _ = description_text.split_cells("Post-disaster needs assessment")
    assert desc == "Post-disaster needs assessment"


def test_a_lone_review_word_at_the_end_is_part_of_the_description():
    desc, cells = description_text.split_cells("Rehabilitation of Mbeya Post")
    assert desc == "Rehabilitation of Mbeya Post" and cells == ""
    desc, cells = description_text.split_cells("Training of staff on Prior")
    assert desc == "Training of staff on Prior"
    # With a method or approach after it, the review word is a cell.
    desc, cells = description_text.split_cells("Supply of laptops Post Request for Bids Open - National")
    assert desc == "Supply of laptops"
