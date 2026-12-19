"""One date reader for every interface (src/wbg_portfolio/shared/dates.py)."""
from wbg_portfolio.shared.dates import iso_date


def test_a_month_name_date_followed_by_a_time_is_read():
    assert iso_date("14-Sep-2026 00:00:00") == "2026-09-14"
    assert iso_date("14 Sep 2026 00:00") == "2026-09-14"
    assert iso_date("14-Sep-2026") == "2026-09-14"


def test_a_date_that_is_not_one_stays_blank():
    assert iso_date("31-Feb-2026 00:00:00") == ""
    assert iso_date("03/06/2024") == ""


def test_utc_stamp_is_the_one_written_format(monkeypatch):
    import re
    from wbg_portfolio.shared.dates import utc_stamp
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", utc_stamp())


def test_utc_stamp_writes_a_given_reading_in_the_same_format():
    from wbg_portfolio.shared.dates import utc_stamp
    assert utc_stamp(0) == "1970-01-01T00:00:00Z"
    assert utc_stamp(1767171900.7) == "2025-12-31T09:05:00Z"
