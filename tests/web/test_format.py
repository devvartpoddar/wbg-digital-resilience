"""How a value is written on the pages (web/format.py)."""
import pandas as pd
import pytest

pytest.importorskip("kit")
from wbg_portfolio.reader import lists
from wbg_portfolio.web import format


def test_money_is_written_one_way():
    assert format.money(1_250_000) == "US$1.2 million" and format.money(340_000) == "US$340,000"
    assert format.money(None) == "no estimate" and format.money(float("nan")) == "no estimate"


def test_a_share_names_its_base_unless_the_chart_says_it_once():
    assert format.share_text(37, 68) == "37 of 68 (54%)"
    assert format.share_text(37, 68, base=False) == "37 (54%)" and format.share_text(5, None) == "5"
    assert format.share_text(5, 0) == "5"


def test_plurals_and_places():
    assert format.plural(1, "project") == "1 project" and format.plural(2000, "project") == "2,000 projects"
    assert format.places(1) == "1 country or region" and format.places(3) == "3 countries or regions"


def test_a_measure_in_two_families_is_under_both_and_one_with_none_under_no_family():
    df = pd.DataFrame({"family": ["climate", "climate|cloud_data", "cloud_data", None, ""]})
    assert len(format.family_rows(df, "climate")) == 2 and len(format.family_rows(df, "cloud_data")) == 2
    assert len(format.family_rows(df, lists.NO_FAMILY)) == 2 and len(format.family_rows(df, None)) == 5
    assert format.family_name(lists.NO_FAMILY) == "Other measures" and format.family_name("new_one") == "New one"


def test_short_names_and_region_codes():
    assert format.short_asset(lists.NO_ASSET) == "No asset named"
    assert format.short_asset("Fibre infrastructure") == "Fibre"
    assert format.short_type(lists.NO_TYPE) == "No type" and format.short_type("OTH. Backup") == "Backup"
    assert format.region_tip("South Asia") == "South Asia (SAR)" and format.region_tip("Nowhere") == "Nowhere"


def test_dates_and_the_investment_policy_split():
    assert format.fdate("2024-03-12") == "12 Mar 2024"
    assert format.source("pad", pd.Timestamp("2024-03-12")) == "Appraisal document, 12 Mar 2024 · "
    assert format.source("x", None) == "Project document · "
    assert format.of_which(pd.DataFrame({"instrument": ["investment", "policy", "policy"]})) == "of which 1 investment, 2 policy"


def test_every_family_has_a_name_a_card_text_and_an_overview_line():
    assert all(len(v) == 3 and all(v) for v in format.FAMILIES.values())
