"""Searching sentences for a label set (src/wbg_portfolio/search/score.py), on invented vectors."""
import csv
import json
import os
import numpy
import pytest

from wbg_portfolio.search import embed
from wbg_portfolio.search import score


DIM, MODEL = 4, "test/model"
UNITS = [  # unit, paragraph, project, vector
    ("D:p00001:s001", "D:p00001", "P1", [1, 0, 0, 0]),
    ("D:p00001:s002", "D:p00001", "P1", [0.9, 0.1, 0, 0]),
    ("D:p00002:s001", "D:p00002", "P2", [0, 1, 0, 0]),
    ("D:p00003", "D:p00003", "P2", [0, 0, 1, 0]),
]
# What the fake model returns for each query text: definitions point one way,
# phrases another, so which query matched is visible.
QUERY_VECTORS = {
    "Fibre: cable in the ground": [1, 0, 0, 0],
    "backbone": [0.9, 0.1, 0, 0],
    "Towers: masts": [0, 1, 0, 0],
    "cell site": [0, 0, 1, 0],
}


def _unit(v):
    a = numpy.asarray(v, dtype="float32")
    return a / numpy.linalg.norm(a)


def _csv(path, header, rows):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


@pytest.fixture
def store(tmp_path, monkeypatch, pg):
    # pg: the query texts' embedding is paid, so it goes into a test store's ledger
    data = tmp_path / "data"
    (data / "embeddings").mkdir(parents=True)
    numpy.save(data / "embeddings" / "sentence_emb.npy",
               numpy.stack([_unit(v) for *_, v in UNITS]))
    rows = []
    for i, (u, p, proj, _v) in enumerate(UNITS):
        row = {"row": i, "unit_id": u, "kind": "footnote" if u == "D:p00003" else "sentence",
               "paragraph_id": p, "doc_id": "D", "project_ids": proj, "block": "narrative",
               "section_path": "II", "component_number": "1", "subcomponent_number": "",
               "component_key": "masts", "text_sha256": f"{i:064d}",
               "lead_in_start": "", "lead_in_end": "", "copies": "", "template_projects": 0,
               "template_share": "0.00", "embedded_sha256": f"{i:064d}"}
        rows.append([row[c] for c in embed.SENTENCE_INDEX_COLS])
    _csv(data / "embeddings" / "sentence_index.csv", embed.SENTENCE_INDEX_COLS, rows)
    tax = tmp_path / "taxonomy"
    tax.mkdir()
    _csv(tax / "assets.csv", ["asset_id", "asset_name", "definition", "active", "version"], [
        ["fiber", "Fibre", "cable  in   the ground", "true", "v1"],
        ["towers", "Towers", "masts", "true", "v1"],
        ["old", "Old", "retired", "false", "v1"]])
    _csv(tax / "assets_queries.csv", ["asset_id", "query_id", "query", "active"], [
        ["fiber", "backbone", "backbone", "true"],
        ["towers", "cell_site", "cell site", "true"],
        ["towers", "unused", "radio", "false"]])
    calls = []

    def fake(texts, **kw):
        calls.append(list(texts))
        return ([list(_unit(QUERY_VECTORS[t])) for t in texts],
                {"tokens": 1, "cost": 0.0001, "model": MODEL, "rate_limit": {}})
    monkeypatch.setattr(embed, "embed_texts", fake)
    monkeypatch.setenv("WBG_SPEND_SINCE", "2000-01-01")
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "100")
    return str(data), str(tax), calls


def _score(store):
    data, tax, _ = store
    return score.search("assets", data, model=MODEL, dim=DIM, api_key="k", taxonomy=tax,
                         log=lambda *_: None)


def test_each_label_is_searched_by_its_definition_and_its_phrases(store):
    _, tax, _ = store
    got = [(q["query_id"], q["kind"], q["text"]) for q in score.load_queries("assets", tax)]
    assert got == [("fiber:definition", "definition", "Fibre: cable in the ground"),
                   ("towers:definition", "definition", "Towers: masts"),
                   ("fiber:backbone", "phrase", "backbone"),
                   ("towers:cell_site", "phrase", "cell site")]


def test_every_unit_is_scored_against_every_query(store):
    out = _score(store)
    scores = numpy.load(os.path.join(out, "scores.npy"))
    assert scores.shape == (len(UNITS), 4)


def test_hits_name_the_query_that_matched(store):
    data, _, _ = store
    rows = score.hits(_score(store), data, labels=["towers"], top=2)
    assert [(r["unit_id"], r["best_query_id"]) for r in rows] == [
        ("D:p00002:s001", "towers:definition"), ("D:p00003", "towers:cell_site")]


def test_filters_combine(store):
    data, _, _ = store
    out = _score(store)
    assert {r["unit_id"] for r in score.hits(out, data, min_score=0.99)} == \
        {"D:p00001:s001", "D:p00001:s002", "D:p00002:s001", "D:p00003"}
    assert [r["unit_id"] for r in score.hits(out, data, labels=["fiber"], projects=["P2"],
                                               min_score=0.5)] == []
    assert [r["unit_id"] for r in score.hits(out, data, labels=["towers"],
                                               kinds=["footnote"])] == ["D:p00003"]


def test_percentile_is_within_each_query(store):
    data, _, _ = store
    rows = score.hits(_score(store), data, labels=["fiber"], min_percentile=100.0)
    # Each query's top unit is at its 100th percentile: s001 for the
    # definition, s002 for the 'backbone' phrase.
    assert [(r["unit_id"], r["best_query_id"], r["percentile"]) for r in rows] == [
        ("D:p00001:s001", "fiber:definition", "100.000"),
        ("D:p00001:s002", "fiber:backbone", "100.000")]


def test_paragraphs_are_rolled_up_from_their_hits(store):
    data, _, _ = store
    paras = score.paragraph_rollup(score.hits(_score(store), data, labels=["fiber"],
                                                min_score=0.9))
    assert [(p["paragraph_id"], p["best_unit_id"], p["units_hit"]) for p in paras] == \
        [("D:p00001", "D:p00001:s001", 2)]


def test_an_unchanged_set_is_not_scored_again(store):
    _, _, calls = store
    first = _score(store)
    n = len(calls)
    assert _score(store) == first and len(calls) == n


def test_a_new_phrase_is_a_new_version_embedding_only_that_phrase(store):
    data, tax, calls = store
    first = _score(store)
    QUERY_VECTORS["mast"] = [0, 1, 0, 0]
    with open(os.path.join(tax, "assets_queries.csv"), "a", newline="") as fh:
        csv.writer(fh).writerow(["towers", "mast", "mast", "true"])
    assert _score(store) != first
    assert calls[-1] == ["mast"]


def test_the_manifest_says_what_was_run(store):
    out = _score(store)
    with open(os.path.join(out, "manifest.json")) as fh:
        m = json.load(fh)
    assert (m["labels"], m["queries"], m["units"]) == (2, 4, len(UNITS))


def test_a_dry_run_before_any_embedding_says_what_it_would_do(tmp_path, store):
    _, tax, calls = store
    said = []
    assert score.search("assets", str(tmp_path / "empty"), model=MODEL, dim=DIM, taxonomy=tax,
                         dry_run=True, log=said.append) is None
    assert "2 labels, 4 queries" in said[0] and calls == []


def test_a_run_is_not_read_against_another_sentence_index(store):
    data, _, _ = store
    out = _score(store)
    idx = os.path.join(data, "embeddings", "sentence_index.csv")
    with open(idx) as fh:
        lines = fh.readlines()
    with open(idx, "w") as fh:
        fh.writelines(lines[:-1])                       # one unit fewer
    with pytest.raises(SystemExit):
        score.hits(out, data, top=1)


def test_the_percentile_filter_takes_the_best_percentile_over_the_labels_queries(store):
    data, _, _ = store
    out = _score(store)
    # The footnote's best raw cosine for towers is the definition's, but it
    # is the top unit of the 'cell site' phrase: it passes at the 100th.
    got = score.hits(out, data, labels=["towers"], min_percentile=100.0)
    assert "D:p00003" in [r["unit_id"] for r in got]


def test_a_label_set_with_no_active_label_is_refused(tmp_path):
    _csv(tmp_path / "x.csv", ["x_id", "x_name", "definition", "active"],
         [["a", "A", "d", "false"]])
    with pytest.raises(SystemExit):
        score.load_queries("x", str(tmp_path))


def test_types_with_no_phrase_written_for_them_are_listed(tmp_path):
    from wbg_portfolio.search import score
    d = tmp_path / "labels"
    d.mkdir()
    (d / "m.csv").write_text("measure_id,measure_name,definition,active\nm,M,a measure,true\n")
    (d / "m_types.csv").write_text("measure_id,type_id,type_name,definition,active\n"
                                   "m,site,Site,one site,true\nm,route,Route,a route,true\n")
    (d / "m_queries.csv").write_text("measure_id,query_id,query,active,type_id\n"
                                     "m,q1,a site assessment,true,site\nm,q2,general,true,\n")
    gaps = score.type_coverage("m", folder=str(d))
    assert [(t, n) for _, t, n in gaps] == [("route", "Route")]
    (d / "m_queries.csv").write_text("measure_id,query_id,query,active,type_id\n"
                                     "m,q1,x,true,nosuch\n")
    import pytest
    with pytest.raises(SystemExit):
        score.type_coverage("m", folder=str(d))


def test_the_query_estimate_counts_four_characters_a_token(store, monkeypatch):
    """The cap is checked against the same embedding estimate as the sentences'."""
    from wbg_portfolio.shared import spend
    checked = []
    monkeypatch.setattr(spend.Spend, "check", lambda self, estimate, basis="": checked.append(estimate))
    _score(store)
    texts = [q["text"] for q in score.load_queries("assets", store[1])]
    assert checked == [pytest.approx(embed.estimate_usd(sum(len(t) for t in texts)))]
    assert checked[0] == pytest.approx(sum(len(t) for t in texts) / 4 / 1e6 * embed.PRICE_PER_MTOK)


def test_a_minimum_percentile_of_zero_is_a_filter_not_a_hundred(store):
    data, _, _ = store
    out = _score(store)
    zero = score.hits(out, data, labels=["fiber"], min_percentile=0)
    assert len(zero) == len(UNITS)
    assert all(r["queries_agreeing"] == 2 for r in zero), "every unit is at or above the 0th percentile"


def test_query_embedding_is_recorded_in_the_ledger_under_its_label_set(store, pg):
    from wbg_portfolio.shared import db
    _score(store)
    assert db.one(pg, f"SELECT label_set, sum(calls) FROM {db.STORE}.spend WHERE stage = 'search' "
                      f"GROUP BY label_set") == ("assets", 1)


def test_a_dry_run_says_what_the_query_texts_would_cost(store):
    data, tax, calls = store
    said = []
    out = _score(store)
    os.rename(os.path.join(out, "manifest.json"), os.path.join(out, "gone"))
    QUERY_VECTORS["radio"] = [0, 0, 0, 1]
    with open(os.path.join(tax, "assets_queries.csv"), "a", newline="") as fh:
        csv.writer(fh).writerow(["towers", "radio", "radio", "true"])
    n = len(calls)
    score.search("assets", data, model=MODEL, dim=DIM, taxonomy=tax, dry_run=True, log=said.append)
    assert any("1 query text(s) to embed (about US$" in line for line in said) and len(calls) == n
