"""How linked packages are laid out (web/packages.py)."""
import pandas as pd
import pytest

pytest.importorskip("kit")
from wbg_portfolio.web import display, packages


def _row(**kw):
    base = {"measure_names": "A; B", "linked_measure_names": "C", "link_strength": "strong", "description": "Backup power",
            "date": pd.Timestamp("2027-02-01"), "date_kind": "planned", "estimated_amount_usd": 1e6, "stage": "Coming up",
            "package_status": "Planned", "project_name": "P", "place": "Aland", "commitment_ids": "c1; c2", "link_rank": 1}
    return {**base, **kw}


def test_a_strong_link_names_its_measures_and_an_asset_link_the_ones_it_shares_an_asset_with():
    r = next(pd.DataFrame([_row()]).itertuples())
    assert packages.measures_of(r) == ["A", "B"]
    r = next(pd.DataFrame([_row(link_strength="asset")]).itertuples())
    assert packages.measures_of(r) == ["C"]


def test_the_timeline_says_how_many_have_no_date_and_how_many_no_estimate():
    pk = pd.DataFrame([_row(), _row(date=pd.NaT), _row(estimated_amount_usd=float("nan"))])
    note = packages.timeline_note(pk)
    assert "1 of 3 linked packages with no date" in note and "1 with no estimate" in note
    assert packages.timeline_note(pk.iloc[0:0]) == ""


def test_a_long_package_list_opens_the_first_few_and_folds_the_rest():
    pk = pd.DataFrame([_row() for _ in range(display.PACKAGES_SHOWN + 3)])
    html = str(packages.package_list(pk))
    assert "Show the other 3" in html
    assert "Show the other" not in str(packages.package_list(pk.head(2)))
