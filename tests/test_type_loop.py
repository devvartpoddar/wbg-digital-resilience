"""The type loop (types.place_types): the kept sentences no type reaches are placed under one type or
none by the chat model, further types are proposed from the none, and the loop asks again. No model
is called: the fake decision and chat models."""
import json

import pytest

from helpers import QUIET, first_pass, looks
from wbg_portfolio.shared import openrouter
from wbg_portfolio.decide import kept
from wbg_portfolio.decide import types
from wbg_portfolio.shared import db
from wbg_portfolio.decide import asset_map
from wbg_portfolio.publish import tables
from wbg_portfolio.shared import control_panel
from wbg_portfolio.decide import questions as Q

GAP = json.dumps({"types": [{"type_id": "audits", "type_name": "Gap audits", "definition": "Audits.", "examples": [1]}]})
LOOPED = json.dumps({"types": [{"type_id": "drills", "type_name": "Recovery drills", "definition": "Exercises.",
                                "examples": [1]}]})
PLACE, PROPOSE = "Which one of these types", "None of these types fits"
NONE = json.dumps({"answer": Q.NO_TYPE_FITS})


@pytest.fixture
def loop(monkeypatch, fake_chat, corpus):
    """No type reaches the floor on its own. The data folder is the test's, as on the box, so publish
    reads the same OTH file the loop wrote."""
    monkeypatch.setenv("WBG_DATA", corpus)
    live = control_panel.settings
    extra = {"types.gaps": True, "types.gap_min_units": 1, "floor.types": 1.01, "floor.ask": 0.99,
             "types.place_rounds": 3, "types.place_use": False}
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), **extra})
    return fake_chat


def ready(pg, corpus, chat, first=lambda p: NONE):
    """Both sentences kept and digital, and the types step run: no listed type reaches, and its gap
    proposal writes OTH.audits. The chat model then: `first` answers a placement while the loop's own
    type is not on the list; once OTH.drills is listed every sentence takes it; a proposal made from a
    list that already holds the gap type proposes the loop's type (a different one)."""
    c = first_pass(pg, corpus, 0.95, units=(0, 1))
    looks(pg, corpus, c, ["cra"])

    def reply(p):
        if PROPOSE in p:
            return LOOPED if "Gap audits" in p else GAP
        if PLACE in p:
            return '{"answer": "OTH.drills"}' if "OTH.drills" in p else first(p)
        return '{"answer": "yes", "grade": 3}'
    chat.reply = reply
    assert types.types(pg, corpus, c, "cra", api_key="k", **QUIET) is not None
    assert [t["type_id"] for t in Q.oth_types("cra", corpus)] == ["OTH.audits"]
    return c


def placements(pg):
    return dict(db.rows(pg, f"SELECT item_id, answer->'labels'->>0 FROM {db.SCHEMA}.scores WHERE kind = 'type_place'"))


def place_prompts(chat):
    return [p for p in chat.prompts() if PLACE in p]


def stored(pg):
    return db.rows(pg, f"SELECT kind, label_id, item_id, question_sha, score FROM {db.SCHEMA}.scores "
                       f"WHERE kind IN ('type', 'type_place') ORDER BY 1, 2, 3")


def test_a_sentence_no_type_reaches_is_placed_under_one_listed_type(pg, corpus, loop, fake_model):
    c = ready(pg, corpus, loop, first=lambda p: '{"answer": "oth.audits"}')      # any letter case is read
    units = kept.committed_at_ask(pg, c, "cra")
    before = len(place_prompts(loop))
    assert types.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) == len(units)
    asked = place_prompts(loop)[before:]
    assert len(asked) == len(units) and "[context]" in asked[0] and f"- {Q.NO_TYPE_FITS}: no listed type fits" in asked[0]
    assert placements(pg) == types.type_places(pg, "cra") == {u: "OTH.audits" for u in units}
    assert [t["type_id"] for t in Q.oth_types("cra", corpus)] == ["OTH.audits"]       # nothing proposed: all placed


def test_the_ones_that_fit_none_get_a_further_type_proposed_and_are_asked_again(pg, corpus, loop, fake_model):
    c = ready(pg, corpus, loop)
    units = kept.committed_at_ask(pg, c, "cra")
    logged = []
    assert types.place_types(pg, corpus, c, "cra", api_key="k", log=logged.append) == len(units)
    assert [(t["type_id"], t["source"]) for t in Q.oth_types("cra", corpus)] == [("OTH.audits", "gap"), ("OTH.drills", "loop")]
    assert placements(pg) == {u: "OTH.drills" for u in units}            # one reading: the last round's
    assert any("round 2" in m for m in logged) and any("fit none" in m for m in logged)
    assert types.type_places(pg, "cra") == {u: "OTH.drills" for u in units}     # the rows answer the current question


def test_a_second_run_of_the_types_step_and_the_loop_asks_nothing_and_changes_nothing(pg, corpus, loop, fake_model):
    """The loop's own type is not the gap step's, so this is the case a rerun could get wrong: the types
    step must keep the loop's type in the file and not ask it, and the loop must replay from the store."""
    c = ready(pg, corpus, loop)
    assert types.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) is not None
    first, file_first, n, rows = placements(pg), Q.oth_types("cra", corpus), len(loop.calls), stored(pg)
    for _ in range(2):                                   # the whole pair again, as a run does
        assert types.types(pg, corpus, c, "cra", api_key="k", **QUIET) is not None
        assert Q.oth_types("cra", corpus) == file_first and types.type_places(pg, "cra") == first
        assert types.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) is not None
    assert len(loop.calls) == n                          # nothing asked again
    assert placements(pg) == first and Q.oth_types("cra", corpus) == file_first and stored(pg) == rows


def test_a_failed_request_leaves_the_file_and_the_rows_as_the_last_run_left_them(pg, corpus, loop, fake_model):
    c = ready(pg, corpus, loop)
    assert types.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) is not None
    first, file_first, rows = placements(pg), Q.oth_types("cra", corpus), stored(pg)
    db.execute(pg, f"DELETE FROM {db.STORE}.answers WHERE answer->'labels'->>0 = 'OTH.drills'")   # round 2 must ask again
    pg.commit()
    answer = loop.reply

    def failing(p):
        if PLACE in p and "OTH.drills" in p:
            raise openrouter.Transport("the provider is down")
        return answer(p)
    loop.reply = failing
    assert types.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) is None
    assert placements(pg) == first and Q.oth_types("cra", corpus) == file_first and stored(pg) == rows
    loop.reply = answer
    assert types.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) == len(first)


def test_a_placement_is_published_beside_the_types_and_counts_only_when_switched_on(pg, corpus, loop, fake_model,
                                                                                     monkeypatch):
    c = ready(pg, corpus, loop)
    assert types.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) is not None
    ua = asset_map.unit_assets(c, asset_map.asset_map(pg, c), asset_map.asset_second_looks(pg))
    rows = [r for r in tables.measure_rows(pg, c, ["cra"], ua) if r["committed"] == "true"]
    assert rows and all(r["type_placed"] == "OTH.drills" and r["types_yes"] == "" for r in rows)
    live = control_panel.settings
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "types.place_use": True})
    rows = [r for r in tables.measure_rows(pg, c, ["cra"], ua) if r["committed"] == "true"]
    assert all(r["types_yes"] == "OTH.drills" and r["best_type"] == "OTH.drills" for r in rows)


def test_switching_the_loop_off_removes_its_placements_and_its_types(pg, corpus, loop, fake_model, monkeypatch):
    c = ready(pg, corpus, loop)
    assert types.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) is not None and placements(pg)
    live = control_panel.settings
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "types.place_rounds": 0})
    n = len(loop.calls)
    assert types.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) == 0 and len(loop.calls) == n
    assert placements(pg) == {} and types.type_places(pg, "cra") == {}
    assert [t["type_id"] for t in Q.oth_types("cra", corpus)] == ["OTH.audits"]
