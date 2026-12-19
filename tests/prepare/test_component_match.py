"""Matching a package to the component of its project (src/wbg_portfolio/prepare/component_match.py), by the
name the text carries or the number the plan prints. Invented components."""
from wbg_portfolio.prepare import component_match


COMPONENT_ROWS = [
    {"project_ids": "P1", "disclosure_date": "2020-01-01", "number": "1",
     "name": "Rules and Institutions for Rural Radio"},
    {"project_ids": "P1", "disclosure_date": "2020-01-01", "number": "2",
     "name": "Shared Weather Stations, Masts and Relays"},
    # A restructuring renumbered the second component: the latest number wins.
    {"project_ids": "P1", "doc_id": "D9", "disclosure_date": "2023-01-01", "number": "3",
     "name": "Shared Weather Stations, Masts and Relays"},
]


def test_a_component_is_found_by_the_stretch_of_its_name_the_cells_carry():
    c = component_match.Components(COMPONENT_ROWS)
    got = c.in_cells("P1", "Shared Weather Stati Quality And Cost- Open - "
                           "Internationa IDA / 12345 ons, Masts and Rela Post")
    # The number and the document it comes from, so the package joins
    # components.csv on (doc_id, number).
    assert got == ("3", "Shared Weather Stations, Masts and Relays", "name_match", "D9")


def test_a_numbered_cell_with_no_name_match_keeps_only_the_plans_number():
    c = component_match.Components(COMPONENT_ROWS)
    assert c.in_cells("P1", "Component 4: Something Else Entirely Post") == ("4", "", "number_only", "")
    assert c.in_cells("P1", "Post Request for Bids Open - National") is None


def test_a_component_name_at_the_end_of_a_description_is_cut_off():
    c = component_match.Components(COMPONENT_ROWS)
    desc, comp = c.strip_tail("P1", "Repair of rooftop gauges Shared Weather Stati")
    assert desc == "Repair of rooftop gauges"
    assert comp[0] == "3" and comp[2] == "name_match"


def test_the_component_name_floor_is_the_shared_constant(monkeypatch):
    cells = "Shared Weather Stati Quality And Cost- Open - Internationa IDA / 12345 ons, Masts and Rela Post"
    assert component_match.Components(COMPONENT_ROWS).in_cells("P1", cells)[2] == "name_match"
    monkeypatch.setattr(component_match, "SAME_COMPONENT_MIN_CHARS", 60)
    assert component_match.Components(COMPONENT_ROWS).in_cells("P1", cells) is None


def test_a_partial_name_needs_the_partial_floor(monkeypatch):
    cells = "Shared Weather Stati Quality And Cost- Open - Internationa IDA / 12345 ons, Masts and Rela Post"
    assert component_match.Components(COMPONENT_ROWS).in_cells("P1", cells)[2] == "name_match"
    monkeypatch.setattr(component_match, "SAME_COMPONENT_PARTIAL_MIN_CHARS", 60)
    assert component_match.Components(COMPONENT_ROWS).in_cells("P1", cells) is None


def test_stops_naming_the_file_when_components_csv_is_missing(tmp_path):
    import pytest
    with pytest.raises(SystemExit, match="components.csv"):
        component_match.read_components(str(tmp_path))
