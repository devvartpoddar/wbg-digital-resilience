"""The type loop (types.place_types): the kept sentences no type reaches are placed under one type or
none by the chat model, further types are proposed from the none, and the loop asks again. No model
is called: the fake decision and chat models.

The gap step of types.types (types.gaps on): the sentences no approved
type reaches are shown to the generative model once, which proposes OTH types. No model is called:
the fake decision and chat models."""
import json
import pytest
import os

from wbg_portfolio.shared import http
from wbg_portfolio.decide import chat, kept
from wbg_portfolio.decide import types
from wbg_portfolio.shared import db
from wbg_portfolio.decide import asset_map
from wbg_portfolio.publish import decision_tables
from wbg_portfolio.shared import control_panel
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.shared.spend import CapReached

from fixtures import QUIET, first_pass, looks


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
    units = kept.committed_digital_units(pg, c, ["cra"])
    before = len(place_prompts(loop))
    assert types.place_types(pg, corpus, c, "cra", api_key="k", **QUIET) == len(units)
    asked = place_prompts(loop)[before:]
    assert len(asked) == len(units) and "[context]" in asked[0] and f"- {Q.NO_TYPE_FITS}: no listed type fits" in asked[0]
    assert placements(pg) == types.type_places(pg, "cra") == {u: "OTH.audits" for u in units}
    assert [t["type_id"] for t in Q.oth_types("cra", corpus)] == ["OTH.audits"]       # nothing proposed: all placed


def test_the_ones_that_fit_none_get_a_further_type_proposed_and_are_asked_again(pg, corpus, loop, fake_model):
    c = ready(pg, corpus, loop)
    units = kept.committed_digital_units(pg, c, ["cra"])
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
            raise http.Transport("the provider is down")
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
    rows = [r for r in decision_tables.measure_rows(pg, c, ["cra"], ua) if r["committed"] == "true"]
    assert rows and all(r["type_placed"] == "OTH.drills" and r["types_yes"] == "" for r in rows)
    live = control_panel.settings
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "types.place_use": True})
    rows = [r for r in decision_tables.measure_rows(pg, c, ["cra"], ua) if r["committed"] == "true"]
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


PROPOSAL = json.dumps({"types": [{"type_id": "backup", "type_name": "Off-site backup", "definition": "Copies kept elsewhere.",
                                  "examples": [1]}]})


@pytest.fixture
def gaps(monkeypatch, fake_chat):
    live = control_panel.settings
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "types.gaps": True, "types.gap_min_units": 1,
                                                    "floor.types": 1.01, "floor.ask": 0.99})
    fake_chat.reply = lambda p: PROPOSAL if "None of these types fits" in p else '{"answer": "yes", "grade": 3}'
    return fake_chat


def kept_and_digital(pg, corpus):
    c = first_pass(pg, corpus, 0.95, units=(0, 1))
    looks(pg, corpus, c, ["cra"])
    return c


def gen_calls(chat):
    return [b for b in chat.calls if "None of these types fits" in b["messages"][0]["content"]]


def test_the_gap_step_reads_the_committed_digital_sentences_and_proposes_oth_types(pg, corpus, gaps, fake_model):
    c = kept_and_digital(pg, corpus)
    logged = []
    assert types.types(pg, corpus, c, "cra", api_key="k", log=logged.append) is not None
    call = gen_calls(gaps)
    assert len(call) == 1
    body = call[0]
    assert body["max_tokens"] == chat.GENERATE_REQUEST["max_tokens"] and body["temperature"] == 0
    listed = body["messages"][0]["content"]
    for u in kept.committed_digital_units(pg, c, ["cra"]):
        assert " ".join(c.texts[u].split()) in listed
    path = types.oth_path(corpus, "cra")
    assert [t["type_id"] for t in Q.oth_types("cra", corpus)] == ["OTH.backup"] and os.path.exists(path)
    line = [m for m in logged if "OTH type" in m][0]
    assert "units no listed type reaches" in line and "1 OTH type(s) proposed" in line
    # the call is in the ledger, counted like a chat question
    assert db.one(pg, f"SELECT sum(calls) FROM {db.STORE}.spend WHERE stage = 'types:generate'")[0] == 1


def test_a_stored_proposal_is_not_asked_again(pg, corpus, gaps, fake_model):
    c = kept_and_digital(pg, corpus)
    types.types(pg, corpus, c, "cra", api_key="k", **QUIET)
    types.types(pg, corpus, c, "cra", api_key="k", **QUIET)
    assert len(gen_calls(gaps)) == 1


def test_a_dry_run_asks_nothing(pg, corpus, gaps, fake_model):
    c = kept_and_digital(pg, corpus)
    assert types.types(pg, corpus, c, "cra", api_key="k", dry_run=True, **QUIET) is None
    assert not gen_calls(gaps)


def test_the_spend_cap_stops_the_proposal_before_it_is_asked(pg, corpus, gaps, fake_model, monkeypatch):
    c = kept_and_digital(pg, corpus)
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "0.000001")
    monkeypatch.setenv("WBG_SPEND_SINCE", "2999-01-01")
    with pytest.raises(CapReached):
        types.types(pg, corpus, c, "cra", api_key="k", **QUIET)
    assert not gen_calls(gaps)


@pytest.mark.parametrize("reply", ["no json at all", '{"types": [{"type_id": "x"}]}', '{"other": 1}'])
def test_a_reply_that_cannot_be_read_proposes_nothing(pg, corpus, gaps, fake_model, reply):
    c = kept_and_digital(pg, corpus)
    gaps.reply = lambda p: reply if "None of these types fits" in p else '{"answer": "yes", "grade": 3}'
    logged = []
    assert types.types(pg, corpus, c, "cra", api_key="k", log=logged.append) is not None
    assert Q.oth_types("cra", corpus) == []
    assert any("not usable" in m for m in logged)


def test_generate_is_asked_through_the_chat_asker_and_reads_an_answer_stored_before(pg, fake_chat):
    from wbg_portfolio.decide import ask
    from wbg_portfolio.decide import questions as Q
    mdl = chat.model()
    state, q = {"prompt": "Propose types."}, {"type": "generate", "model": mdl}
    ask.store_answers(pg, mdl, [(Q.sha(state), Q.sha(q), {"type": "generate", "text": "stored before"}, "m", 0.0, "c", None)],
               {Q.sha(state): state}, {Q.sha(q): q})
    assert chat.generate(pg, "Propose types.", "k", False) == "stored before" and not fake_chat.calls
    # a new prompt is asked once, with its own request size, and an empty reply is asked again
    replies = iter(["", "the proposal"])
    fake_chat.reply = lambda p: next(replies)
    assert chat.generate(pg, "Propose other types.", "k", False) == "the proposal"
    assert len(fake_chat.calls) == 2 and fake_chat.calls[0]["max_tokens"] == chat.GENERATE_REQUEST["max_tokens"]
    assert fake_chat.calls[0]["messages"][-1]["content"] == "Propose other types."
    assert chat.generate(pg, "Propose other types.", "k", False) == "the proposal" and len(fake_chat.calls) == 2


def test_a_proposed_list_already_written_is_used_and_never_proposed_again(pg, corpus, gaps, fake_model, monkeypatch,
                                                                          tmp_path):
    c = kept_and_digital(pg, corpus)
    monkeypatch.setattr(types.labels, "folder", lambda name: str(tmp_path))        # no person's list for this set
    path = types.where(corpus, "types", "cra_types.csv")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("measure_id,type_id,type_name,definition,active,source\ncra,kept,Kept,A kept type.,true,proposed\n")
    before, logged, n = open(path, encoding="utf-8").read(), [], len(gaps.calls)
    assert types.propose(pg, corpus, c, "cra", api_key="k", log=logged.append) == "proposed list"
    assert open(path, encoding="utf-8").read() == before and len(gaps.calls) == n
    assert any("already written" in m for m in logged)
