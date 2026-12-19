"""The checks on one page of a paged listing (src/wbg_portfolio/fetch/pages.py)."""
import pytest

from wbg_portfolio.fetch import pages

NOTICE_KEYS = ("id", "notice_type", "noticedate")


def test_a_renamed_response_key_stops_the_run():
    pages.check_keys([], NOTICE_KEYS, "notices")                  # an empty page says nothing
    pages.check_keys([{"id": 1, "notice_type": "x", "noticedate": "d"}, {"id": 2}],
                     NOTICE_KEYS, "notices")                      # present somewhere: fine
    with pytest.raises(SystemExit, match="noticedate"):
        pages.check_keys([{"id": 1, "notice_type": "x", "notice_date": "d"}], NOTICE_KEYS, "notices")


def test_an_empty_or_html_body_is_refused():
    for body in (b"", b"  \n", b"<!DOCTYPE html><html>busy</html>", b"\n<html><body>"):
        with pytest.raises(RuntimeError):
            pages.refuse_page(body, "x")
    pages.refuse_page(b'{"a": 1}', "x")


def test_a_listing_with_no_total_says_so_once(capsys, monkeypatch):
    monkeypatch.setattr(pages, "_no_total_named", [])
    assert pages.last_page([1] * 3, [1] * 3, {}, 10, page=500, what="first")
    assert pages.last_page([1] * 3, [1] * 3, {}, 10, page=500, what="second")
    out = capsys.readouterr().out
    assert "no total for first" in out and "second" not in out


def test_a_listing_ends_at_its_total_or_the_offset_cap():
    assert pages.last_page([1] * 100, [1] * 100, {"total": "100"}, 100)
    assert not pages.last_page([1] * 100, [1] * 100, {"total": "250"}, 100)
    assert pages.last_page([1] * 100, [1] * 100, {"total": "250"}, pages.OFFSET_CAP + 1)
