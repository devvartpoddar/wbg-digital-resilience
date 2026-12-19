"""The reads the app keeps (web/store.py): a failed read shows one plain sentence."""
import pytest

pytest.importorskip("kit")
from shiny.types import SafeException

from wbg_portfolio.web import store


def test_a_failed_read_shows_a_plain_sentence_not_the_databases_words(monkeypatch, capsys):
    def fails(key, fn, seconds=None):
        raise RuntimeError('relation "wbg.secret_table" does not exist')
    monkeypatch.setattr(store.kit, "cached", fails)
    with pytest.raises(SafeException) as e:
        store.stored(("x",), lambda: 1)
    assert str(e.value) == store.READ_FAILED and "secret_table" not in str(e.value)
    assert "secret_table" in capsys.readouterr().err          # the cause goes to the log


def test_a_read_that_works_is_returned_as_it_is(monkeypatch):
    monkeypatch.setattr(store.kit, "cached", lambda key, fn, seconds=None: fn())
    assert store.stored(("x",), lambda: 7) == 7


def test_the_about_page_blames_its_counts_or_its_text_and_never_the_whole_app(monkeypatch):
    def no_counts():
        raise SafeException(store.READ_FAILED)
    monkeypatch.setattr(store, "about_counts", no_counts)
    assert "counts could not be read" in store.about_html()
    monkeypatch.setattr(store, "about_counts", lambda: {})

    def no_page(key, fn, seconds=None):
        raise SafeException("x")
    monkeypatch.setattr(store, "stored", lambda key, fn: (_ for _ in ()).throw(SafeException("x")))
    assert "could not be written" in store.about_html()
