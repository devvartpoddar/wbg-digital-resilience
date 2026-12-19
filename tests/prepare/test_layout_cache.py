"""A PDF's layout read is cached under the parser's version (prepare/layout_cache.py)."""
import os
import time

from wbg_portfolio.shared import long_steps


def test_clean_reads_each_pdf_with_a_limit_caches_each_as_it_is_read_and_reads_only_the_rest(
        tmp_path, monkeypatch):
    from wbg_portfolio.prepare import layout_cache
    data = tmp_path / "data"
    (data / "raw" / "pdf").mkdir(parents=True)
    docs = []
    for d in ("D1", "D2", "D3"):
        (data / "raw" / "pdf" / f"{d}.pdf").write_bytes(d.encode())
        docs.append({"doc_id": d, "pdf_sha256": "sha-" + d})

    def fake_layout(path):
        if path.endswith("D2.pdf"):
            time.sleep(60)
        return "text of " + os.path.basename(path), [[0, 4]], {"pages": 1}, "raw"
    monkeypatch.setattr(layout_cache, "_layout_job", fake_layout)
    monkeypatch.setattr(long_steps, "pdf_seconds", lambda p: 1)
    out = layout_cache.layout_cached(str(data), docs, workers=2)
    assert out["D1"][0] == "text of D1.pdf" and out["D3"][3] == ""
    assert out["D2"][3] == "not finished within 1 seconds"
    cache = data / "appraisal" / "cache"
    assert sorted(os.listdir(cache)) == ["D1.layout.json", "D3.layout.json"]
    assert long_steps.exit_status(0) == long_steps.PARTIAL       # the stage runs again next time

    # the next run reads only D2; D1 and D3 come from the cache
    def only_d2(path):
        assert path.endswith("D2.pdf"), path
        return "text of D2", [], {}, "raw"
    monkeypatch.setattr(layout_cache, "_layout_job", only_d2)
    out = layout_cache.layout_cached(str(data), docs, workers=2)
    assert out["D2"][0] == "text of D2" and out["D1"][0] == "text of D1.pdf"


def test_a_layout_cache_left_unreadable_is_read_again_not_a_crash(tmp_path, monkeypatch):
    from wbg_portfolio.prepare import layout_cache
    data = tmp_path / "data"
    (data / "raw" / "pdf").mkdir(parents=True)
    (data / "raw" / "pdf" / "D1.pdf").write_bytes(b"x")
    (data / "appraisal" / "cache").mkdir(parents=True)
    (data / "appraisal" / "cache" / "D1.layout.json").write_text('{"pdf_sha256": "s", "te')
    monkeypatch.setattr(layout_cache, "_layout_job", lambda p: ("t", [], {}, "raw"))
    out = layout_cache.layout_cached(str(data), [{"doc_id": "D1", "pdf_sha256": "s"}], workers=1)
    assert out["D1"][0] == "t"


def test_the_parser_version_follows_the_reading_constants(monkeypatch):
    from wbg_portfolio.prepare import layout_cache, pdf_layout as PL
    v = layout_cache.parser_version()
    assert v == layout_cache.parser_version() and v.startswith(layout_cache.PARSER + "-")
    assert "/pdfplumber-" in v and "/pdfminer-" in v
    monkeypatch.setattr(PL, "LINE_GAP", PL.LINE_GAP + 0.01)
    assert layout_cache.parser_version() != v
