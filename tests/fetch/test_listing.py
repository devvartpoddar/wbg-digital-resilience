"""The paged call and the log of calls (src/wbg_portfolio/fetch/listing.py)."""
from wbg_portfolio.fetch import listing


def test_a_rerun_with_the_same_answer_writes_the_same_log(tmp_path):
    path = str(tmp_path / "fetch_log.csv")
    log = listing.FetchLog(path)
    log.record("notices", "https://a.example", "id=1", 3, "abc")
    log.write()
    first = open(path, encoding="utf-8").read()
    log = listing.FetchLog(path)
    log.record("notices", "https://a.example", "id=1", 3, "abc")
    log.write()
    assert open(path, encoding="utf-8").read() == first


def test_a_changed_answer_gets_a_new_time(tmp_path, monkeypatch):
    path = str(tmp_path / "fetch_log.csv")
    log = listing.FetchLog(path)
    monkeypatch.setattr(listing, "utc_stamp", lambda: "T1")
    log.record("n", "e", "p", 3, "abc")
    monkeypatch.setattr(listing, "utc_stamp", lambda: "T2")
    log.record("n", "e", "p", 4, "def")
    assert [r["fetched_at"] for r in log.rows.values()] == ["T2"]
