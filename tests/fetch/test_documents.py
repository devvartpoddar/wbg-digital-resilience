"""The appraisal-document listing (src/wbg_portfolio/fetch/documents.py)."""
import pytest

from wbg_portfolio.fetch import documents, listing


class _Page:
    def __init__(self, body):
        self.body = body
        self.content = repr(body).encode()

    def json(self):
        return self.body


def _serve(monkeypatch, n_docs, total=None):
    """An interface holding n_docs invented documents, answering at most the page asked for."""
    asked = []

    def get(url, timeout=0):
        q = dict(p.split("=") for p in url.split("?")[1].split("&"))
        asked.append(q)
        first, rows = int(q["os"]), int(q["rows"])
        docs = {f"D{i}": {"id": f"D{i}", "display_title": f"Doc {i}", "pdfurl": f"https://a.example/{i}.pdf"}
                for i in range(first, min(first + rows, n_docs))}
        return _Page({"total": n_docs if total is None else total, "documents": {**docs, "facets": {}}})
    monkeypatch.setattr(listing, "get", get)
    return asked


def test_a_project_with_more_documents_than_one_page_keeps_them_all(monkeypatch):
    asked = _serve(monkeypatch, documents.WDS_PAGE * 2 + 7)
    docs = documents.list_docs("P1", "Project Paper")
    assert len(docs) == documents.WDS_PAGE * 2 + 7
    assert len({d["doc_id"] for d in docs}) == len(docs)
    assert [q["os"] for q in asked] == ["0", str(documents.WDS_PAGE), str(documents.WDS_PAGE * 2)]


def test_a_listing_shorter_than_the_interfaces_total_is_an_error(monkeypatch):
    _serve(monkeypatch, 5, total=9)
    with pytest.raises(RuntimeError, match="5 of 9"):
        documents.list_docs("P1", "Project Paper")


def test_fetching_uses_the_retry_policy_of_the_http_module():
    from wbg_portfolio.shared import http
    assert 403 in http.FETCH_RETRY and 403 not in http.RETRY
    assert http.get.__kwdefaults__["tries"] == http.FETCH_TRIES
