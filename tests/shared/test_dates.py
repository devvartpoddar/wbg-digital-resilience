"""One date reader for every interface (src/wbg_portfolio/shared/dates.py)."""
from wbg_portfolio.shared.dates import iso_date


def test_a_month_name_date_followed_by_a_time_is_read():
    assert iso_date("14-Sep-2026 00:00:00") == "2026-09-14"
    assert iso_date("14 Sep 2026 00:00") == "2026-09-14"
    assert iso_date("14-Sep-2026") == "2026-09-14"


def test_a_date_that_is_not_one_stays_blank():
    assert iso_date("31-Feb-2026 00:00:00") == ""
    assert iso_date("03/06/2024") == ""
