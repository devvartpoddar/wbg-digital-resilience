"""One request with retry (src/wbg_portfolio/shared/http.py), against a fake transport: no network."""
import pytest
import requests

from wbg_portfolio.shared import http


class _Reply:
    def __init__(self, status, text="", headers=None):
        self.status_code, self.text, self.headers = status, text, headers or {}

    def raise_for_status(self):
        pass


@pytest.fixture
def transport(monkeypatch):
    sent, sleeps = [], []

    def install(*replies):
        queue = list(replies)

        def fake(method, url, **kw):
            sent.append((method, url, kw))
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        monkeypatch.setattr(requests, "request", fake)
        monkeypatch.setattr(http.time, "sleep", sleeps.append)
        return sent, sleeps
    return install


def test_a_busy_server_is_tried_again_and_the_good_reply_returned(transport):
    sent, sleeps = transport(_Reply(503), _Reply(200, "ok"))
    r = http.request("GET", "http://x", timeout=1, tries=3)
    assert r.text == "ok" and len(sent) == 2 and len(sleeps) == 1


def test_retry_after_is_obeyed_but_cut_to_the_cap(transport):
    _, sleeps = transport(_Reply(429, headers={"Retry-After": "100000"}), _Reply(200))
    http.request("GET", "http://x", timeout=1, tries=2)
    assert sleeps == [http.RETRY_AFTER_CAP_SECONDS]


def test_a_client_error_is_refused_at_once_without_a_second_try(transport):
    sent, _ = transport(_Reply(401, "no key"))
    with pytest.raises(http.Refused) as e:
        http.request("POST", "http://x", timeout=1, tries=5)
    assert e.value.status == 401 and e.value.fatal and len(sent) == 1


def test_tries_run_out_as_a_transport_error(transport):
    transport(requests.ConnectionError("down"), _Reply(500, "boom"))
    with pytest.raises(http.Transport, match="HTTP 500"):
        http.request("GET", "http://x", timeout=1, tries=2)


def test_zero_tries_is_a_clear_stop_not_a_type_error(transport):
    sent, _ = transport()
    with pytest.raises(SystemExit, match="at least one try"):
        http.request("GET", "http://x", timeout=1, tries=0)
    assert sent == []


def test_a_refusal_about_one_item_is_not_fatal_unless_it_is_a_key_or_payment_failure():
    assert not http.Refused("bad", status=400, items=["a"]).fatal
    assert http.Refused("bad", status=400).fatal
    assert http.Refused("pay", status=402, items=["a"]).fatal


def test_before_retry_runs_before_each_try_after_the_first(transport):
    sent, _ = transport(_Reply(503), requests.ConnectionError("down"), _Reply(200, "ok"))
    calls = []
    http.request("POST", "http://x", timeout=1, tries=3, before_retry=lambda: calls.append(len(sent)))
    assert calls == [1, 2]                     # after the first and the second send, never before the first


def test_a_stop_from_before_retry_sends_nothing_more(transport):
    sent, _ = transport(_Reply(503), _Reply(200, "ok"))

    def stop():
        raise RuntimeError("the cap")
    with pytest.raises(RuntimeError, match="the cap"):
        http.request("POST", "http://x", timeout=1, tries=3, before_retry=stop)
    assert len(sent) == 1


def test_a_server_error_outside_the_retry_list_is_a_transport_failure_sent_once(transport):
    sent, _ = transport(_Reply(501, "no"))
    with pytest.raises(http.Transport, match="HTTP 501") as e:
        http.request("POST", "http://x", timeout=1, tries=5)
    assert len(sent) == 1 and not isinstance(e.value, requests.HTTPError)
