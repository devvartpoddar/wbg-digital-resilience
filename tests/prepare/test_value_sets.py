"""The closed value sets of a plan (src/wbg_portfolio/prepare/value_sets.py): status, procurement method and
category, read from the words a plan prints in four languages."""
import pytest

from wbg_portfolio.prepare import description_text
from wbg_portfolio.prepare import value_sets


@pytest.mark.parametrize("raw,want", [
    ("Signed", "Signed"), ("Canceled", "Canceled"), ("Cancelled", "Canceled"),
    ("Under Implementation", "Under Implementation"),
    ("Under Implement ation", "Under Implementation"),
    ("Pending Implementation", "Pending Implementation"), ("Pending", "Pending"),
    ("Pending Impleme", "Pending Implementation"), ("Completed", "Completed"),
    ("En attente d'", "Pending Implementation"), ("Planned", "Planned"),
    ("", "unknown"), ("Whatever", "unknown"),
])
def test_normalises_status_and_counts_the_rest(raw, want):
    assert value_sets.norm_status(raw) == want


@pytest.mark.parametrize("method,category,want", [
    ("Request for Bids", "goods", "RFB"),
    ("Request for Quotations", "", "RFQ"),
    ("Direct Selection", "goods", "DIR"),
    # STEP numbers direct selection of consultants differently.
    ("Direct Selection", "consultant_services", "CDS"),
    ("Quality And Cost-Based Selection", "", "QCBS"),
    ("Quality And Cost Based Selection", "", "QCBS"),
    ("Least Cost Selection", "", "LCS"),
    ("Consultant Qualification  Selection", "", "CQS"),
    # The Bank has no method called 'other': an unknown word stays unknown.
    ("Individual Consultant Selection", "", "INDV"),
    ("Something else", "", "unknown"),
    ("", "", "unknown"),
])
def test_maps_the_method_to_the_bank_code(method, category, want):
    assert value_sets.norm_method(method, category) == want


def test_reads_the_method_out_of_a_step_reference_code():
    """STEP writes the method code into the reference, which covers rows whose
    method cell was not read."""
    assert value_sets.norm_method("AA-AGENCY-555555-CW-RFB") == "RFB"
    assert value_sets.norm_method("AA-AGENCY-555556-CS-INDV") == "INDV"
    assert value_sets.norm_method("AA-AGENCY-123456-GO-RFQ2") == "RFQ"
    assert value_sets.norm_method("AA-AGENCY-12345-CS-SFQC") == "QCBS"
    assert value_sets.norm_method("XX-ABC-123-GO-RF") == "unknown"


def test_a_clipped_method_cell_is_read_from_the_other_cells():
    assert value_sets.method_in_cells("Component 2: Rural Radio Request for Propo Open") == "RFP"
    assert value_sets.method_in_cells("Post Individual Consult ant Selection Open") == "INDV"
    assert value_sets.method_in_cells("Post Open - National") == "unknown"


@pytest.mark.parametrize("raw,want", [
    ("Goods", "goods"), ("GO", "goods"), ("Works", "works"), ("CW", "works"),
    ("Consulting Services", "consultant_services"), ("CS", "consultant_services"),
    ("Non Consulting Services", "non_consulting_services"),
    ("NC", "non_consulting_services"), ("", "unknown"),
])
def test_normalises_category(raw, want):
    assert value_sets.norm_category(raw) == want


class TestNormalisationOfForeignValues:

    @pytest.mark.parametrize("raw,expected", [
        ("Achevé", "Completed"),
        ("Annulé", "Canceled"),
        ("Signé", "Signed"),
        ("En cours d’exécution", "Under Implementation"),
        ("En attente d'exécution", "Pending Implementation"),
        ("Concluído", "Completed"),
        ("Cancelado", "Canceled"),
    ])
    def test_a_foreign_status_becomes_the_step_label(self, raw, expected):
        assert value_sets.norm_status(raw) == expected

    @pytest.mark.parametrize("raw", ["Terminated", "Résilié", "Rescindido"])
    def test_termination_has_its_own_value(self, raw):
        """A contract signed and then ended early is neither signed nor
        canceled: STEP has its own value for it, and so does this."""
        assert value_sets.norm_status(raw) == "Terminated"

    @pytest.mark.parametrize("raw,expected", [
        ("Firmado", "Signed"), ("En ejecución", "Under Implementation"),
        ("Anulado", "Canceled"), ("Pendiente", "Pending")])
    def test_a_spanish_status_becomes_the_step_label(self, raw, expected):
        assert value_sets.norm_status(raw) == expected

    def test_a_french_method_becomes_the_bank_code(self):
        assert value_sets.norm_method("Demande de prix") == "RFQ"
        assert value_sets.norm_method(
            "Sélection fondée sur les qualifications des consultants") == "CQS"

    def test_enum_folding_does_not_touch_the_stored_description(self):
        """enum_key exists so that folding accents for a map lookup never
        reaches the text that gets stored and read by a person."""
        french = "Fourniture et installation d'équipements"
        assert "é" in description_text.collapse(french)
        assert "é" not in description_text.enum_key(french)
