"""One date reader for every interface (src/wbg_portfolio/shared/dates.py)."""
from wbg_portfolio.shared import dates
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


def test_the_first_date_inside_a_line_of_text_is_read_or_left_blank():
    assert dates.date_in_text("Supply of equipment - delivery by 2025-03-31, then 2026-01-01") == "2025-03-31"
    assert dates.date_in_text("delivery by 14-Sep-2026") == "2026-09-14"
    assert dates.date_in_text("delivery by 03/06/2024") == ""     # reads both ways: no guess
    assert dates.date_in_text("no date here") == "" and dates.date_in_text(None) == ""


def test_an_iso_date_may_carry_a_time_but_not_trailing_digits():
    assert iso_date("2026-09-14") == "2026-09-14"
    assert iso_date("2026-09-14T08:30:00Z") == "2026-09-14"
    assert iso_date("2026-09-14 08:30:00") == "2026-09-14"
    assert iso_date("2026-09-145") == ""


def test_a_three_digit_year_is_no_date_and_a_two_digit_year_is_20xx():
    assert iso_date("30/06/202") == ""
    assert iso_date("30/06/24") == "2024-06-30"
    assert dates.date_in_text("due 30/06/202 at noon") == ""


def test_text_after_a_space_following_a_numeric_date_is_ignored():
    assert iso_date("2026-09-14 garbage") == "2026-09-14"
    assert iso_date("30/06/2024 to 15/07/2024") == "2024-06-30"
