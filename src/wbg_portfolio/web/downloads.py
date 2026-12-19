"""The Excel files the download buttons write: the rows of wbg_portfolio.reader.downloads under the
visitor's family, cohort and instrument (handed in by pages.py), and a notes sheet saying what they are."""
from __future__ import annotations

import io

import kit
import pandas as pd

from wbg_portfolio.reader import downloads as reader_downloads
from wbg_portfolio.web import display, store


def workbook(sheets):
    """An Excel file in memory: sheets {name: frame}, header bold, columns sized to their content, first row
    frozen; the Notes sheet wraps its text."""
    from openpyxl.styles import Alignment, Font
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name, df in sheets.items():
            df.to_excel(xw, sheet_name=name, index=False)
            ws = xw.sheets[name]
            ws.freeze_panes = "A2"
            for cell in ws[1]:
                cell.font = Font(bold=True)
            for i, col in enumerate(df.columns, 1):
                width = max([len(str(col))] + [len(str(v)) for v in df[col].head(display.EXCEL_WIDTH_ROWS)]) + 2
                letter = ws.cell(row=1, column=i).column_letter
                ws.column_dimensions[letter].width = min(width, display.EXCEL_MAX_WIDTH if name != "Notes" else display.EXCEL_NOTES_WIDTH[i >= 3])
            if name == "Notes":
                for row in ws.iter_rows(min_row=2):
                    row[-1].alignment = Alignment(wrap_text=True, vertical="top")
    return buf.getvalue()


def book(level, sheet, *, family, cohort, cohort_label, instrument, shown=None, **filters):
    """A workbook of what is shown: sheet one the rows of `level` for the family, cohort and instrument in
    force (and `filters`); sheet two the notes (what each column means, the measures, the data date, the
    filters and the standing statements). shown: a sentence for the notes saying what chose the rows."""
    flt = dict(filters)
    if instrument and "commitment_id" not in flt:
        flt["instrument"] = instrument
    read = lambda: reader_downloads.download(kit.query_df, level, family, cohort=cohort, **flt)
    # a download of every row for a family, cohort and instrument is read once a publish; one of a click's own
    # commitments is small and is not kept
    data = read() if "commitment_id" in flt else store.stored(("download", level, family, cohort, repr(sorted(flt.items()))), read)
    said = {k: v for k, v in flt.items() if k != "commitment_id"}
    if cohort:
        said["cohort"] = cohort_label
    if instrument and "instrument" not in said:
        said["instrument"] = instrument
    if shown:
        said["rows"] = shown
    notes = reader_downloads.download_notes(kit.query_df, level, family, said)
    return workbook({sheet: data, "Notes": notes})


def file_name(what, *, family, cohort, instrument):
    """wbg_<family>_<cohort>_<instrument>_<what>_<yyyymmdd>.xlsx, leaving out what is not set."""
    part = "_".join(x for x in (family or "all", (cohort or "").replace(":", "-"), instrument or "") if x)
    return f"wbg_{part}_{what}_{pd.Timestamp.today():%Y%m%d}.xlsx"
