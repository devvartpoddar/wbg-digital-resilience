"""One asker for every question (src/wbg_portfolio/decide/ask.py): what is stored is read back,
what is not is asked in batches and stored under the exact text and
question sent."""
import json
import threading

import pytest

from wbg_portfolio.decide import ask
from wbg_portfolio.shared import db
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.decide.corpus import Corpus

from fixtures import GQ, items, open_gate_when_run_stops


FQ = Q.fit_question({"id": "site", "name": "Site assessment", "definition": "at sites"},
                    given="Already committed. ")


def test_the_score_reads_the_raw_probabilities_out_of_their_total():
    a = {"probabilities": {"0": 0.2, "1": 0.2, "2": 0.2, "3": 0.6}}   # sums to 1.2
    assert abs(Q.score(a) - 0.8 / 1.2) < 1e-9
    f = {"probabilities": {"0": 0.1, "1": 0.1, "2": 0.8}}
    assert abs(Q.score(f, fit=True) - 0.8) < 1e-9


def test_what_is_asked_is_stored_and_a_rerun_asks_nothing(pg, fake_model):
    got, st = ask.ask(pg, "m", items(5), stage="t", api_key="k", batch=10, log=lambda *_: None)
    assert st["calls"] == 1 and len(got) == 5
    assert Q.score(got["u0"]["cra"]) > 0.85 > 0.1 > Q.score(got["u1"]["cra"])
    assert db.one(pg, f"SELECT count(*) FROM {db.STORE}.answers")[0] == 5
    assert db.one(pg, f"SELECT count(*) FROM {db.STORE}.states")[0] == 5
    assert db.one(pg, f"SELECT count(*) FROM {db.STORE}.questions")[0] == 1
    assert db.one(pg, f"SELECT calls, cost_usd FROM {db.STORE}.spend")[0] == 1
    got2, st2 = ask.ask(pg, "m", items(6), stage="t", api_key="k", batch=10, log=lambda *_: None)
    assert st2["calls"] == 1 and len(fake_model[-1]["questions"]) == 1    # the new item alone
    assert got2["u0"]["cra"]["probabilities"] == got["u0"]["cra"]["probabilities"]


def test_many_items_are_asked_in_chunks_with_the_same_answers(pg, fake_model, monkeypatch):
    whole, st = ask.ask(pg, "m", items(7), stage="t", api_key="k", batch=10, log=lambda *_: None)
    assert st["calls"] == 1 and len(whole) == 7
    pg.execute(f"TRUNCATE {db.STORE}.answers, {db.STORE}.states, {db.STORE}.questions")
    monkeypatch.setattr(ask, "ASK_CHUNK", 3)
    got, st = ask.ask(pg, "m", items(7), stage="t", api_key="k", batch=10, log=lambda *_: None)
    assert st["calls"] == 3 and st["to_ask"] == 3                      # chunks of 3, 3 and 1
    assert {k: v["cra"]["probabilities"] for k, v in got.items()} == \
        {k: v["cra"]["probabilities"] for k, v in whole.items()}
    assert db.one(pg, f"SELECT count(*) FROM {db.STORE}.answers")[0] == 7
    n = len(fake_model)
    again, st = ask.ask(pg, "m", items(7), stage="t", api_key="k", batch=10, log=lambda *_: None)
    assert len(fake_model) == n and st["to_ask"] == 0 and len(again) == 7   # a rerun asks nothing


def test_a_dry_run_asks_nothing_and_estimates(pg, fake_model):
    got, st = ask.ask(pg, "m", items(4), stage="t", dry_run=True, batch=10)
    assert not fake_model and got == {} and st["to_ask"] == 1 and st["estimate_usd"] > 0


def test_batches_are_split_by_question_set_and_ordered_by_state_hash(pg, fake_model):
    mixed = items(4) + [("p0", {"sentence": "site x"}, {"site": FQ})]
    ask.ask(pg, "m", mixed, stage="t", api_key="k", batch=10, log=lambda *_: None)
    assert len(fake_model) == 2
    sizes = sorted(len(b["questions"]) for b in fake_model)
    assert sizes == [1, 4]
    big = next(b for b in fake_model if len(b["questions"]) == 4)
    shown = [big["state"][f"i{i:02d}"] for i in range(1, 5)]
    expect = sorted(shown, key=lambda s: Q.sha({"sentence": s.split(": ", 1)[1]}))
    assert shown == expect


def test_one_item_a_request_when_the_batch_is_off(pg, fake_model):
    ask.ask(pg, "m", items(3), stage="t", api_key="k", batch=0, log=lambda *_: None)
    assert len(fake_model) == 3
    assert {b["state"]["sentence"] for b in fake_model} == {"hazard assessment 0", "road 1",
                                                            "hazard assessment 2"}


def test_an_answer_in_the_old_file_store_is_read_once_and_copied(pg, fake_model, tmp_path):
    state, q = {"sentence": "hazard assessment 0"}, GQ
    k = Q.sha({"model": "m", "state": state, "question": q})
    path = tmp_path / "classify" / "answers" / "m" / k[:2] / f"{k}.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"answer": {"type": "score", "probabilities":
                                           {"0": 0, "1": 0, "2": 0.5, "3": 0.5}},
                                "model": "m", "cost_usd": 0.001}))
    got, st = ask.ask(pg, "m", items(1), stage="t", api_key="k", data=str(tmp_path),
                      log=lambda *_: None)
    assert not fake_model and st["imported"] == 1
    assert got["u0"]["cra"]["probabilities"]["2"] == 0.5
    assert db.one(pg, f"SELECT count(*) FROM {db.STORE}.answers")[0] == 1


def test_a_refusal_stops_and_records_the_spend_so_far(pg, monkeypatch):
    from wbg_portfolio.shared import openrouter
    from wbg_portfolio.shared import http
    n = [0]

    def post(path, b, key, **kw):
        n[0] += 1
        if n[0] == 1:
            return {"model": "m", "usage": {"cost": 0.01}, "answers": {
                bq: {"type": "score", "probabilities": {"0": 1, "1": 0, "2": 0, "3": 0}}
                for bq in b["questions"]}}
        raise http.Refused("HTTP 401")
    monkeypatch.setattr(openrouter, "post", post)
    with pytest.raises(http.Refused):
        ask.ask(pg, "m", items(2), stage="t", api_key="k", batch=0, workers=1, log=lambda *_: None)
    assert db.one(pg, f"SELECT calls FROM {db.STORE}.spend")[0] == 1


def test_the_spend_cap_stops_before_a_step_that_would_pass_it(pg, fake_model, monkeypatch):
    from wbg_portfolio.shared.spend import CapReached
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "0.0000001")
    monkeypatch.setenv("WBG_SPEND_SINCE", "1970-01-01")
    with pytest.raises(CapReached):
        ask.ask(pg, "m", items(2), stage="t", api_key="k", batch=10, log=lambda *_: None)
    assert not fake_model


def test_a_decision_step_with_no_cap_set_refuses_before_it_asks(pg, fake_model, monkeypatch):
    monkeypatch.delenv("WBG_SPEND_CAP_USD", raising=False)
    _, st = ask.ask(pg, "m", items(2), stage="t", api_key="", dry_run=True, batch=10, log=lambda *_: None)
    assert st["to_ask"] == 1
    with pytest.raises(SystemExit, match="no spend cap"):
        ask.ask(pg, "m", items(2), stage="t", api_key="k", batch=10, log=lambda *_: None)
    assert not fake_model


def test_an_incomplete_answer_is_a_failure_and_is_not_stored(pg, monkeypatch):
    from wbg_portfolio.shared import openrouter
    monkeypatch.setattr(openrouter, "post", lambda *a, **k: {"model": "m", "answers": {}})
    got, st = ask.ask(pg, "m", items(1), stage="t", api_key="k", batch=0, log=lambda *_: None)
    assert got == {} and len(st["failures"]) == 1
    assert db.one(pg, f"SELECT count(*) FROM {db.STORE}.answers")[0] == 0


def test_a_sentence_state_carries_section_component_and_optionally_the_paragraph(corpus,
                                                                                   monkeypatch):
    c = Corpus(corpus)
    uid = c.index[0]["unit_id"]
    s = c.state(uid)
    assert s["sentence"].startswith("The project will finance a hazard assessment")
    assert s["section"] == "Project Components" and s["component"] == "1 Connectivity"
    assert "paragraph" not in s
    from wbg_portfolio.shared import control_panel
    live = control_panel.settings
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), "ask.context": "paragraph"})
    c2 = Corpus(corpus)
    assert "Floods are frequent." in c2.state(uid)["paragraph"]
    assert c.vector(uid).shape == (4,) and c.projects(uid) == ["P1"]


def test_a_scale_of_eleven_levels_is_complete():
    q = {"criteria": [str(i) for i in range(11)]}
    a = {"type": "score", "probabilities": {str(i): 1 / 11 for i in range(11)}}
    assert ask.complete(a, q)
    assert not ask.complete(dict(a, probabilities={str(i): 0.1 for i in range(10)}), q)


def _replies(monkeypatch, *probs):
    """The provider answers each request with the next of probs (the last one from then on)."""
    from wbg_portfolio.shared import openrouter
    sent = []

    def post(path, b, key, **kw):
        p = probs[min(len(sent), len(probs) - 1)]
        sent.append(b)
        return {"model": "m", "usage": {"cost": 0.01},
                "answers": {bq: {"type": "score", "probabilities": p} for bq in b["questions"]}}
    monkeypatch.setattr(openrouter, "post", post)
    return sent


ZERO = {"0": 0, "1": 0, "2": 0, "3": 0}
YES = {"0": 0, "1": 0, "2": 0, "3": 1}


def test_an_all_zero_answer_is_asked_again_at_once_and_the_second_answer_kept(pg, monkeypatch):
    sent = _replies(monkeypatch, ZERO, YES)
    got, st = ask.ask(pg, "m", items(1), stage="t", api_key="k", batch=0, log=lambda *_: None)
    assert len(sent) == 2 and not st["failures"] and Q.score(got["u0"]["cra"]) == 1.0
    assert float(db.one(pg, f"SELECT cost_usd FROM {db.STORE}.spend")[0]) == pytest.approx(0.02)
    with pytest.raises(ValueError):
        Q.score({"probabilities": {"0": 0, "1": 0}})


def test_a_second_all_zero_answer_is_refused_skipped_and_never_paid_for_again(pg, monkeypatch):
    sent = _replies(monkeypatch, ZERO)
    got, st = ask.ask(pg, "m", items(1), stage="t", api_key="k", batch=0, log=lambda *_: None)
    assert len(sent) == 2 and got == {} and not st["failures"] and st["refused"] == [("u0", "cra")]
    assert db.rows(pg, f"SELECT reason FROM {db.STORE}.refused") == [("all-zero answer",)]
    assert db.one(pg, f"SELECT count(*) FROM {db.STORE}.answers")[0] == 0
    assert float(db.one(pg, f"SELECT cost_usd FROM {db.STORE}.spend")[0]) == pytest.approx(0.02)
    got, st = ask.ask(pg, "m", items(1), stage="t", api_key="k", batch=0, log=lambda *_: None)
    assert len(sent) == 2 and got == {} and st["refused"] == [("u0", "cra")] and not st["failures"]


def test_a_stored_all_zero_answer_gets_one_re_ask_then_is_refused(pg, monkeypatch):
    (item, state, qs), = items(1)
    ask.store_answers(pg, "m", [(Q.sha(state), Q.sha(qs["cra"]), {"type": "score", "probabilities": ZERO},
                          "m", 0.01, "c", None)], {Q.sha(state): state}, {Q.sha(qs["cra"]): qs["cra"]})
    sent = _replies(monkeypatch, ZERO)
    got, st = ask.ask(pg, "m", items(1), stage="t", api_key="k", batch=0, log=lambda *_: None)
    assert len(sent) == 1 and got == {} and st["refused"] == [(item, "cra")] and not st["failures"]
    got, st = ask.ask(pg, "m", items(1), stage="t", api_key="k", batch=0, log=lambda *_: None)
    assert len(sent) == 1 and st["refused"] == [(item, "cra")]


def test_a_stored_all_zero_answer_is_asked_again_and_replaced_keeping_both_costs(pg, monkeypatch):
    from wbg_portfolio.shared import openrouter
    (item, state, qs), = items(1)
    zero = {"type": "score", "probabilities": {"0": 0, "1": 0, "2": 0, "3": 0}}
    ask.store_answers(pg, "m", [(Q.sha(state), Q.sha(qs["cra"]), zero, "m", 0.01, "c", None)],
               {Q.sha(state): state}, {Q.sha(qs["cra"]): qs["cra"]})
    monkeypatch.setattr(openrouter, "post", lambda path, b, key, **kw: {
        "model": "m", "usage": {"cost": 0.02},
        "answers": {bq: {"type": "score", "probabilities": {"0": 0, "1": 0, "2": 0, "3": 1}}
                    for bq in b["questions"]}})
    got, st = ask.ask(pg, "m", items(1), stage="t", api_key="k", batch=0, log=lambda *_: None)
    assert st["calls"] == 1 and Q.score(got[item]["cra"]) == 1.0
    answer, cost = db.one(pg, f"SELECT answer, cost_usd FROM {db.STORE}.answers")
    assert answer["probabilities"]["3"] == 1 and float(cost) == pytest.approx(0.03)


def test_a_response_with_no_reported_cost_is_priced_not_free(pg, monkeypatch):
    from wbg_portfolio.shared import openrouter
    monkeypatch.setattr(openrouter, "post", lambda path, b, key, **kw: {
        "model": "m", "answers": {bq: {"type": "score", "probabilities": {"0": 1, "1": 0, "2": 0, "3": 0}}
                                  for bq in b["questions"]}})
    _, st = ask.ask(pg, "m", items(1), stage="t", api_key="k", batch=0, log=lambda *_: None)
    assert st["cost_usd"] > 0 and st["cost_usd"] == pytest.approx(st["estimate_usd"])


def test_each_request_is_held_against_the_cap_before_it_is_sent(pg, monkeypatch):
    """The cap is checked before every request, with what the requests in flight may cost, not only
    at the step's start: with room for one request's estimate, four workers send one request."""
    from wbg_portfolio.shared.spend import CapReached
    monkeypatch.setenv("WBG_SPEND_SINCE", "1970-01-01")
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "0.15")
    sent = []
    stats = {"estimate_usd": 0.1, "failures": []}
    with pytest.raises(CapReached):
        ask.run_requests(pg, "m", [(i,) for i in range(4)], lambda i: sent.append(i) or 0.1, stats, stage="t",
                         label_set="", api_key="k", workers=4, log=lambda *_: None, estimates=[0.1] * 4)
    assert len(sent) == 1
    assert float(db.one(pg, f"SELECT sum(cost_usd) FROM {db.STORE}.spend")[0]) == pytest.approx(0.1)


def test_a_try_the_transport_repeats_is_held_against_the_cap_before_it_is_sent(pg, monkeypatch):
    """A request whose reply was lost may have been charged, so its second try is a request of its own:
    with room for one estimate, the busy reply is not followed by a second send."""
    import requests
    from wbg_portfolio.shared import http, openrouter
    from wbg_portfolio.shared.spend import CapReached
    monkeypatch.setenv("WBG_SPEND_SINCE", "1970-01-01")
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "0.15")
    monkeypatch.setattr(http.time, "sleep", lambda *_: None)
    sent = []

    class Busy:
        status_code, text, headers = 503, "busy", {}

    def fake(method, url, **kw):
        sent.append(url)
        return Busy()
    monkeypatch.setattr(requests, "request", fake)

    def one(i):
        openrouter.post("/x", {}, "k", timeout=1, before_retry=lambda: ask.hold_again(0.1))
        return 0.1
    stats = {"estimate_usd": 0.1, "failures": []}
    with pytest.raises(CapReached):
        ask.run_requests(pg, "m", [(0,)], one, stats, stage="t", label_set="", api_key="k", workers=1,
                         log=lambda *_: None, estimates=[0.1])
    assert len(sent) == 1


def test_a_job_that_failed_unpaid_when_the_run_stops_is_not_booked_as_a_call(pg, monkeypatch):
    from wbg_portfolio.shared import http
    monkeypatch.setenv("WBG_SPEND_SINCE", "1970-01-01")
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "10")

    gate = threading.Event()
    sent = threading.Barrier(3, timeout=5)                      # all three are in flight before the first is refused
    open_gate_when_run_stops(monkeypatch, gate)

    def one(i):
        sent.wait()
        if i == 0:
            raise http.Refused("HTTP 401", status=401)
        gate.wait(5)
        if i == 1:
            raise http.Transport("no answer")
        return 0.05
    stats = {"estimate_usd": 0.0, "failures": []}
    with pytest.raises(http.Refused):
        ask.run_requests(pg, "m", [(i,) for i in range(3)], one, stats, stage="t", label_set="", api_key="k",
                         workers=3, log=lambda *_: None, estimates=[0.0] * 3)
    assert db.one(pg, f"SELECT calls, cost_usd FROM {db.STORE}.spend")[0] == 1     # the paid job only


def test_an_all_zero_answer_is_not_asked_again_when_the_re_ask_would_pass_the_cap(pg, monkeypatch):
    from wbg_portfolio.shared.spend import CapReached
    _, dry = ask.ask(pg, "m", items(1), stage="t", dry_run=True, batch=0)
    monkeypatch.setenv("WBG_SPEND_SINCE", "1970-01-01")
    monkeypatch.setenv("WBG_SPEND_CAP_USD", str(dry["estimate_usd"] * 1.5))      # room for one request, not two
    sent = _replies(monkeypatch, ZERO, YES)
    with pytest.raises(CapReached):
        ask.ask(pg, "m", items(1), stage="t", api_key="k", batch=0, workers=1, log=lambda *_: None)
    assert len(sent) == 1
    assert float(db.one(pg, f"SELECT cost_usd FROM {db.STORE}.spend")[0]) == pytest.approx(0.01)


def test_a_refused_question_is_named_by_its_own_id_and_the_item_keeps_its_other_answers(pg, monkeypatch):
    from wbg_portfolio.shared import openrouter
    (item, state, qs), = items(1)

    def post(path, b, key, **kw):
        return {"model": "m", "usage": {"cost": 0.01},
                "answers": {bq: {"type": "score", "probabilities": ZERO if bq == "first" else YES}
                            for bq in b["questions"]}}
    monkeypatch.setattr(openrouter, "post", post)
    both = [(item, state, {"first": qs["cra"], "second": qs["cra"] | {"instructions": "another"}})]
    got, st = ask.ask(pg, "m", both, stage="t", api_key="k", batch=0, log=lambda *_: None, partial=True)
    assert st["refused"] == [(item, "first")] and set(got[item]) == {"second"}
    assert ask.ask(pg, "m", both, stage="t", api_key="k", batch=0, log=lambda *_: None)[0] == {}   # not partial: left out


def test_an_unreadable_old_answer_file_stops_the_run_naming_the_file(pg, tmp_path):
    (item, state, qs), = items(1)
    k = Q.sha({"model": "m", "state": state, "question": qs["cra"]})
    path = tmp_path / "classify" / "answers" / "m" / k[:2] / (k + ".json")
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(SystemExit, match=k):
        ask.ask(pg, "m", [(item, state, qs)], stage="t", api_key="k", data=str(tmp_path), log=lambda *_: None)
