"""The funnel (src/wbg_portfolio/decide/funnel.py): gate, patterns, stored answers and feedback
rounds, the same for the asset map and a measure; scores written once."""
import pytest

from wbg_portfolio.shared import db
from wbg_portfolio.decide import funnel
from wbg_portfolio.shared import control_panel
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.decide.corpus import Corpus


def scores(pg, name):
    return {r[0]: r for r in db.rows(pg, f"SELECT item_id, label_id, score, route, round FROM "
                                         f"{db.SCHEMA}.scores WHERE label_set = %s ORDER BY item_id, label_id",
                                     (name,))}


@pytest.fixture
def rounds(monkeypatch):
    """Feedback rounds count a score of 0.5 as a yes (the other tests ask no rounds)."""
    live = control_panel.settings
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "floor.ask": 0.5})


def test_a_measure_goes_through_the_gate_and_its_rounds_and_writes_scores(pg, corpus, fake_model, rounds):
    out = funnel.run(pg, corpus, "cra", api_key="k", log=lambda *_: None)
    got = scores(pg, "cra")
    c = Corpus(corpus)
    u0 = c.index[0]["unit_id"]
    assert float(got[u0][2]) > 0.85 and got[u0][3] == "both" and got[u0][4] == 0    # pattern and cosine
    assert len(got) == len(c.index)                                           # a round read the rest
    assert all(r[3] == "feedback" and r[4] == 1 for u, r in got.items() if u != u0)
    assert out["labels"]["cra"]["yes"] == 1 and out["labels"]["cra"]["rounds"][0]["yes"] == 0


def test_the_asset_map_is_the_same_funnel_label_by_label(pg, corpus, fake_model):
    funnel.run(pg, corpus, "assets", api_key="k", log=lambda *_: None)
    got = db.rows(pg, f"SELECT label_id, item_id, score, route FROM {db.SCHEMA}.scores WHERE kind = 'asset'")
    c = Corpus(corpus)
    by = {(l, u): (s, r) for l, u, s, r in got}
    assert float(by[("towers", c.index[0]["unit_id"])][0]) > 0.85
    assert by[("towers", c.index[0]["unit_id"])][1] == "embedding"
    assert float(by[("fiber", c.index[1]["unit_id"])][0]) > 0.85
    assert float(by[("fiber", c.index[0]["unit_id"])][0]) < 0.1


def test_a_rerun_is_skipped_as_up_to_date_and_keeps_the_scores(pg, corpus, fake_model, rounds):
    funnel.run(pg, corpus, "cra", api_key="k", log=lambda *_: None)
    before = scores(pg, "cra")
    n = len(fake_model)
    lines = []
    out = funnel.run(pg, corpus, "cra", api_key="k", log=lines.append)
    assert out["skipped"] and out["labels"]["cra"]["asked"] == len(before) and out["labels"]["cra"]["yes"] == 1
    assert any("up to date" in x for x in lines)
    assert len(fake_model) == n and scores(pg, "cra") == before


def test_a_changed_gate_runs_again_but_rounds_wait_for_something_new(pg, corpus, fake_model, monkeypatch):
    funnel.run(pg, corpus, "cra", api_key="k", log=lambda *_: None)
    before = scores(pg, "cra")
    n = len(fake_model)
    from wbg_portfolio.shared import control_panel
    live = control_panel.settings
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "measure.gate_cosine": 0.95})
    out = funnel.run(pg, corpus, "cra", api_key="k", log=lambda *_: None)
    # a new fingerprint: the set is run, but round 0 asks nothing new (every
    # stored sentence stays), so no feedback round is seeded and nothing moves
    assert not out.get("skipped") and out["labels"]["cra"]["rounds"] == []
    assert len(fake_model) == n and scores(pg, "cra") == before


def test_a_sentence_once_answered_stays_scored_whatever_the_gate(pg, corpus, fake_model, monkeypatch):
    from wbg_portfolio.decide import ask
    c = Corpus(corpus)
    qs, _ = Q.graded_questions("cra")
    u3 = c.index[3]["unit_id"]
    ask.ask(pg, Q.MODEL, [(u3, c.state(u3), qs)], stage="t", api_key="k", log=lambda *_: None)
    from wbg_portfolio.decide import feedback
    monkeypatch.setattr(feedback, "settings", lambda prefix="": {"batch": 500, "min_yield": 10,
                                                                 "max_rounds": 0, "negative_weight": 0.5})
    funnel.run(pg, corpus, "cra", api_key="k", log=lambda *_: None)
    got = scores(pg, "cra")
    assert set(got) == {c.index[0]["unit_id"], u3} and got[u3][3] == "stored"


def test_a_dry_run_asks_nothing_and_writes_nothing(pg, corpus, fake_model):
    assert funnel.run(pg, corpus, "cra", dry_run=True, log=lambda *_: None) is None
    assert not fake_model and not scores(pg, "cra")


def test_a_failed_request_writes_nothing(pg, corpus, monkeypatch):
    from wbg_portfolio.shared import openrouter
    monkeypatch.setattr(openrouter, "post", lambda *a, **k: {"model": "m", "answers": {}})
    assert funnel.run(pg, corpus, "cra", api_key="k", log=lambda *_: None) is None
    assert not scores(pg, "cra")


def test_a_label_the_provider_refuses_twice_does_not_block_the_item_s_other_labels(pg, corpus, fake_model, monkeypatch):
    from wbg_portfolio.shared import openrouter
    inner = openrouter.post

    def post(path, b, api_key, **kw):
        out = inner(path, b, api_key, **kw)
        for bq, q in b["questions"].items():
            if bq.endswith("fiber"):                                         # every fibre answer is all-zero
                out["answers"][bq]["probabilities"] = {k: 0.0 for k in out["answers"][bq]["probabilities"]}
        return out
    monkeypatch.setattr(openrouter, "post", post)
    live = control_panel.settings
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "asset.gate_cosine": 0})   # every label, every sentence
    out = funnel.run(pg, corpus, "assets", api_key="k", log=lambda *_: None)
    got = db.rows(pg, f"SELECT DISTINCT label_id FROM {db.SCHEMA}.scores WHERE kind = 'asset'")
    assert out is not None and got and "fiber" not in {r[0] for r in got} and "towers" in {r[0] for r in got}


def test_a_changed_sentence_state_runs_the_set_again_and_a_same_one_does_not(pg, corpus, fake_model, monkeypatch):
    funnel.run(pg, corpus, "cra", api_key="k", log=lambda *_: None)
    assert funnel.run(pg, corpus, "cra", api_key="k", log=lambda *_: None).get("skipped")
    monkeypatch.setattr(Corpus, "state", lambda self, u, _s=Corpus.state: {**_s(self, u), "component": "9 Moved"})
    assert not funnel.run(pg, corpus, "cra", api_key="k", log=lambda *_: None).get("skipped")
