"""A corpus value its column's type cannot read stops the load: loaded, it would be NULL, and a NULL
date or amount reads as "not given" on every page."""
import os

import pytest

from wbg_portfolio.publish import corpus_tables


def test_an_unparseable_value_stops_the_load(pg, tmp_path):
    data = tmp_path / "data"
    os.makedirs(data / "procurement")
    (data / "procurement" / "packages.csv").write_text(
        "package_id,project_id,planned_date,estimated_amount\nP1-1,P1,soon,10\nP1-2,P1,2026-01-01,lots\n")
    with pytest.raises(SystemExit, match=r"packages has values that do not parse.*estimated_amount.*planned_date"):
        corpus_tables.load(pg, str(data), log=lambda *_: None)


def test_a_search_set_that_cannot_be_read_is_not_skipped(tmp_path, monkeypatch):
    """No embeddings: there is no search run to roll up. Embeddings present: a set whose run cannot be
    found stops the load instead of leaving its rollup out unsaid."""
    data = tmp_path / "data"
    os.makedirs(data / "embeddings")
    assert corpus_tables.search_rollup(str(data)) == (None, [])
    (data / "embeddings" / "sentence_emb.npy").write_bytes(b"")
    (data / "embeddings" / "sentence_index.csv").write_text("unit_id\n")
    from wbg_portfolio.search import score
    monkeypatch.setattr(corpus_tables.labels, "label_sets", lambda: ["broken"])
    monkeypatch.setattr(score, "run_folder", lambda *a, **k: (_ for _ in ()).throw(SystemExit("search: broken")))
    with pytest.raises(SystemExit, match="search: broken"):
        corpus_tables.search_rollup(str(data))
