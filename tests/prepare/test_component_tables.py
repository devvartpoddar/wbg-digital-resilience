"""Component tables read from a PDF's grid: a data sheet's list and a restructuring paper's changes
(prepare/component_tables.py)."""
import pytest

from wbg_portfolio.prepare import component_tables


@pytest.mark.parametrize("cell,ok", [("+2.5 +3.3", False), ("0.1", False),
                                     ("Rural radio", True), ("Données", True)])
def test_a_cell_of_figures_is_not_a_name(cell, ok):
    assert component_tables._has_name(cell) is ok


@pytest.mark.parametrize("cell", ["IDA", "Front-end Fee", "Total"])
def test_financing_lines_end_the_component_list(cell):
    assert component_tables.STOP_ROW.match(cell)


def test_a_numbered_row_with_no_cost_is_the_next_component():
    grid = [["Component Name", "Cost (US$)"],
            ["1. Rural radio masts", "10,000,000.00"],
            ["2. Weather stations", "5,000,000.00"],
            ["3. Shared data hosting", None],
            ["and backup", None]]
    got = component_tables.read_datasheet(grid)
    assert [(c["number"], c["name"]) for c in got] == [
        ("1", "Rural radio masts"), ("2", "Weather stations"),
        ("3", "Shared data hosting and backup")]


def test_a_restructuring_keeps_the_cost_before_and_after():
    grid = [["Current Component Name", "Current Cost (USD)", "Action",
             "Proposed Component Name", "Proposed Cost (USD)"],
            ["Component 1: Rural radio masts", "40,000,000.00", "Revised",
             "Component 1: Rural radio masts", "2,000,000.00"],
            ["Component 2: Project management", "4,000,000.00", "No Change",
             "Component 2: Project management", "4,000,000.00"]]
    got = component_tables.read_restructuring(grid)
    assert [(c["cost_usd_m"], c["cost_before_usd_m"], c["action"]) for c in got] == \
        [("2.00", "40.00", "Revised"), ("4.00", "4.00", "No Change")]


def test_a_cost_wrapped_inside_its_cell_is_still_a_cost():
    grid = [["Component Name", "Cost (USD)"],
            ["Digital access", "53,400,000.00"],
            ["Digital public services", "125,000,000.0\n0"]]
    assert [(c["name"], c["cost_usd_m"]) for c in component_tables.read_datasheet(grid)] == \
        [("Digital access", "53.40"), ("Digital public services", "125.00")]


def test_a_datasheet_table_with_lettered_components_is_read():
    grid = [["Component Name", "Cost (US$, millions)"],
            ["Component A: Rules and Institutions", "5.0"],
            ["Component B: Shared Masts", "12.5"],
            ["Component C: Project Management", "2.0"],
            ["Total", "19.5"]]
    got = component_tables.read_datasheet(grid)
    assert [(c["number"], c["name"], c["number_printed"]) for c in got] == [
        ("A", "Rules and Institutions", True), ("B", "Shared Masts", True),
        ("C", "Project Management", True)]




def test_a_cost_at_the_dollars_setting_or_over_is_read_as_dollars():
    from_ = component_tables.DOLLARS_FROM
    assert component_tables.to_millions(5.5, "Cost (US$ millions)") == "5.50"
    assert component_tables.to_millions(from_, "Cost (US$ millions)") == f"{from_ / 1e6:.2f}"
    assert component_tables.to_millions(58000000.0, "Cost (US$)") == "58.00"
    assert component_tables.to_millions(None, "") == ""
