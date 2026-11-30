"""The type loop (checks.place_types): the kept sentences no type reaches are placed under one type or
none by the chat model, new types are proposed from the none, and the loop asks again. No model is
called: the fake decision and chat models."""
import json

import pytest

from helpers import QUIET, first_pass, looks
from wbg_portfolio import checks
from wbg_portfolio import db
from wbg_portfolio import decide
from wbg_portfolio import panel
from wbg_portfolio import questions as Q

PROPOSAL = json.dumps({"types": [{"type_id": "drills", "type_name": "Recovery drills", "definition": "Exercises.",
                                  "examples": [1]}]})
PLACE = "Which one of these types"


@pytest.fixture
def loop(monkeypatch, fake_chat, corpus):
    """No type reaches the floor on its own. The data folder is the test's, as on the box, so publish
    reads the same OTH file the loop wrote."""
    monkeypatch.setenv("WBG_DATA", corpus)
    live = panel.settings
    extra = {"types.gaps": True, "types.gap_min_units": 1, "floor.types": 1.01, "floor.ask": 0.99,
             "types.place_rounds": 3, "types.place_use": False}
    monkeypatch.setattr(panel, "settings", lambda: {**live(), **extra})
    fake_chat.extra = extra
    return fake_chat


def ready(pg, corpus, chat, first):
    """Both sentences kept and digital, the types asked (none reaches), and the chat model's replies set:
    `first` answers the first placement round; once the proposed type is on the list every sentence takes it."""
    c = first_pass(pg, corpus, 0.95, units=(0, 1))
    looks(pg, corpus, c, ["cra"])

    def reply(p):
        if "None of these types fits" in p:
            return PROPOSAL
        if PLACE in p:
            return '{"answer": "OTH.drills"}' if "OTH.drills" in p else first(p)
        return '{"answer": "yes", "grade": 3}'
    chat.reply = reply
    assert checks.types(pg, corpus, c, "cra", api_key="k", **QUIET) is not None
    return c


def placements(pg):
    return dict(db.rows(pg, f"SELECT item_id, answer->'labels'->>0 FROM {db.SCHEMA}.scores WHERE kind = 'type_place'"))


def place_calls(chat):
    return [p for p in chat.prompts() if PLACE in p]


def test_a_sentence_no_type_reaches_is_placed_under_one_listed_type(pg, corpus, loop, fake_model, monkeypatch):
    listed = None

    def first(p):
        return json.dumps({"answer": listed})
    c = ready(pg, corpus, loop, first)
    # the types() gap step proposed OTH.drills already (types.gaps on); drop it so the list is the person's alone
    import os
    os.remove(checks.oth_path(corpus, "cra"))
    lab = Q.load("cra")[0][0]
    listed = Q.placement_types("cra", lab, corpus)[0]["id"]
    units = checks.committed_at_ask(pg, c, "cra")
    before = len(place_calls(loop))
    assert checks.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) == len(units)
    asked = place_calls(loop)[before:]
    assert len(asked) == len(units) and "[context]" in asked[0] and f"- {Q.NO_TYPE_FITS}: no listed type fits" in asked[0]
    assert placements(pg) == {u: listed for u in units}
    assert decide.type_places(pg, "cra") == {u: listed for u in units}
    # a rerun asks nothing
    n = len(loop.calls)
    assert checks.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) == len(units) and len(loop.calls) == n


def test_the_ones_that_fit_none_get_a_new_type_proposed_and_are_asked_again(pg, corpus, loop, fake_model):
    import os
    c = ready(pg, corpus, loop, lambda p: json.dumps({"answer": Q.NO_TYPE_FITS}))
    os.remove(checks.oth_path(corpus, "cra"))
    units = checks.committed_at_ask(pg, c, "cra")
    logged = []
    assert checks.place_types(pg, corpus, c, "cra", api_key="k", log=logged.append) == len(units)
    assert [t["type_id"] for t in checks.oth_types(corpus, "cra")] == ["OTH.drills"]
    assert checks.oth_types(corpus, "cra")[0]["source"] == "loop"
    assert placements(pg) == {u: "OTH.drills" for u in units}            # one reading: the last round's
    assert any("round 2" in m for m in logged) and any("fit none" in m for m in logged)
    # the stored rows answer the current question, so publish reads them
    assert decide.type_places(pg, "cra") == {u: "OTH.drills" for u in units}


def test_a_placement_is_published_beside_the_types_and_counts_only_when_switched_on(pg, corpus, loop, fake_model,
                                                                                     monkeypatch):
    c = ready(pg, corpus, loop, lambda p: json.dumps({"answer": Q.NO_TYPE_FITS}))
    assert checks.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) is not None
    ua = decide.unit_assets(c, decide.asset_map(pg, c), decide.asset_second_looks(pg))
    rows = [r for r in decide.measure_rows(pg, c, ["cra"], ua) if r["committed"] == "true"]
    assert rows and all(r["type_placed"] == "OTH.drills" and r["types_yes"] == "" for r in rows)
    live = panel.settings
    monkeypatch.setattr(panel, "settings", lambda: {**live(), "types.place_use": True})
    rows = [r for r in decide.measure_rows(pg, c, ["cra"], ua) if r["committed"] == "true"]
    assert all(r["types_yes"] == "OTH.drills" and r["best_type"] == "OTH.drills" for r in rows)


def test_no_rounds_means_no_question(pg, corpus, loop, fake_model, monkeypatch):
    c = ready(pg, corpus, loop, lambda p: json.dumps({"answer": Q.NO_TYPE_FITS}))
    live = panel.settings
    monkeypatch.setattr(panel, "settings", lambda: {**live(), "types.place_rounds": 0})
    n = len(loop.calls)
    assert checks.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) == 0 and len(loop.calls) == n
