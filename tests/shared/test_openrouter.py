"""The provider's key and one POST (src/wbg_portfolio/shared/openrouter.py): no network."""
import os

import pytest

from wbg_portfolio.shared import http, openrouter


def test_the_key_comes_from_the_environment_first(monkeypatch):
    monkeypatch.setenv(openrouter.KEY_VAR, " sk-test \n")
    assert openrouter.key() == "sk-test"


def test_a_key_file_readable_by_others_is_refused(tmp_path, monkeypatch):
    monkeypatch.delenv(openrouter.KEY_VAR, raising=False)
    monkeypatch.setattr(openrouter, "main_checkout", lambda: str(tmp_path))
    path = tmp_path / openrouter.KEY_FILE
    path.parent.mkdir()
    path.write_text("sk-file\n", encoding="utf-8")
    os.chmod(path, 0o644)
    with pytest.raises(SystemExit, match="chmod 600"):
        openrouter.key()
    os.chmod(path, 0o600)
    assert openrouter.key() == "sk-file"


def test_a_missing_key_is_empty_unless_required(tmp_path, monkeypatch):
    monkeypatch.delenv(openrouter.KEY_VAR, raising=False)
    monkeypatch.setattr(openrouter, "main_checkout", lambda: str(tmp_path))
    assert openrouter.key() == ""
    with pytest.raises(SystemExit, match="no credential"):
        openrouter.key(required=True)


class _Reply:
    def __init__(self, payload=None, text=""):
        self._payload, self.text = payload, text

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


def test_post_sends_the_body_with_the_bearer_key_and_returns_parsed_json(monkeypatch):
    seen = {}

    def fake(method, url, **kw):
        seen.update(method=method, url=url, **kw)
        return _Reply({"ok": 1})
    monkeypatch.setattr(http, "request", fake)
    assert openrouter.post("/v1/x", {"a": 1}, "sk", 5) == {"ok": 1}
    assert seen["url"] == openrouter.BASE + "/v1/x" and seen["json"] == {"a": 1}
    assert seen["headers"]["Authorization"] == "Bearer sk" and seen["timeout"] == 5


def test_a_reply_that_is_not_json_is_a_transport_failure(monkeypatch):
    monkeypatch.setattr(http, "request", lambda *a, **k: _Reply(None, "<html>"))
    with pytest.raises(http.Transport, match="not JSON"):
        openrouter.post("/v1/x", {}, "sk", 5)
