"""Plan renditions fetched and read (src/wbg_portfolio/fetch/plan_files.py)."""
import os

import pytest

from wbg_portfolio.fetch import plan_files as pf


class R:
    def __init__(self, content):
        self.content = content


def test_an_html_page_or_empty_body_is_never_stored_as_a_plan(tmp_path, monkeypatch):
    path = str(tmp_path / "1.txt")
    for body in (b"", b"  \n", b"<!DOCTYPE html><html>busy</html>", b"\n<html><body>"):
        monkeypatch.setattr(pf, "get", lambda url, timeout, body=body: R(body))
        with pytest.raises(RuntimeError):
            pf._fetch_plan_file(path, "https://a.example/1.txt", False, 0)
        assert not os.path.exists(path)
    monkeypatch.setattr(pf, "get", lambda url, timeout: R(b"Project information\n"))
    blob, stamp = pf._fetch_plan_file(path, "https://a.example/1.txt", False, 0)
    assert blob == b"Project information\n" and stamp
    assert pf._fetch_plan_file(path, "https://a.example/1.txt", False, 0) == (blob, "")
