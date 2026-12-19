"""The Excel file a download writes (web/downloads.py)."""
import io

import pandas as pd
import pytest

pytest.importorskip("kit")
from openpyxl import load_workbook

from wbg_portfolio.web import display, downloads


def test_a_workbook_has_a_sheet_each_a_bold_frozen_header_and_sized_columns():
    wb = load_workbook(io.BytesIO(downloads.workbook({
        "Rows": pd.DataFrame({"a": ["x" * 100, "y"], "b": [1, 2]}),
        "Notes": pd.DataFrame({"section": ["s"], "item": ["i"], "text": ["t" * 500]})})))
    ws = wb["Rows"]
    assert ws.freeze_panes == "A2" and ws["A1"].font.bold and ws.column_dimensions["A"].width == display.EXCEL_MAX_WIDTH
    assert wb["Notes"].column_dimensions["C"].width == display.EXCEL_NOTES_WIDTH[1]
    assert wb["Notes"]["C2"].alignment.wrap_text


def test_the_file_name_leaves_out_what_is_not_set():
    n = downloads.file_name("packages", family="climate", cohort="sector:energy", instrument=None)
    assert n.startswith("wbg_climate_sector-energy_packages_") and n.endswith(".xlsx")
    assert downloads.file_name("x", family=None, cohort=None, instrument="policy").startswith("wbg_all_policy_x_")
