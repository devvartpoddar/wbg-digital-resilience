"""The evaluation sample end to end: draw, grade, tune (src/wbg_portfolio/evaluate/sample.py,
docs/method/evaluation.md). Everything here is invented; no model is called (the chat model is the fake of conftest.py)."""
import json
import os

import pytest

from wbg_portfolio.decide import scores
from wbg_portfolio.decide.corpus import Corpus
from wbg_portfolio.evaluate import graders as G
from wbg_portfolio.evaluate import sample, tune
from wbg_portfolio.shared import files


def _reply(prompt):
    if '"grade": 0-3' in prompt:
        return json.dumps({"grade": 2})
    if '"digital": 0-3' in prompt:
        return json.dumps({"digital": 3, "general_aim": "no"})
    if '"types": [' in prompt:
        return json.dumps({"types": ["site"]})
    if '"asset": "<asset id>"' in prompt:
        return json.dumps({"asset": "towers", "type": "mast", "second_asset": "none", "second_type": "none"})
    return json.dumps({"verdict": "yes"})


def _publish(pg, data):
    from wbg_portfolio.shared import db
    from wbg_portfolio.shared import labels
    from wbg_portfolio.publish import postgres
    from wbg_portfolio.publish import decision_tables
    lab = labels.LABEL_DIRS[0]
    with open(os.path.join(lab, "assets_patterns.csv"), "w", encoding="utf-8") as fh:
        fh.write("asset_id,pattern_id,pattern,flags,active\nfiber,backbone_01,\\broads?\\b,IGNORECASE,true\n")
    c = Corpus(data, vectors=False)
    uids = [r["unit_id"] for r in c.index]
    given = [(0.97, 0.9, 3, 0.9), (0.7, 0.8, 3, 0.8), (0.4, None, None, None), (0.1, None, None, None)]
    mf = []
    for uid, (first, ctx, g, dig) in zip(uids, given):
        committed = first >= 0.5 and ctx is not None and (first + ctx) / 2 >= 0.6 and g >= 2
        mf.append({"label_set": "cra", "label_id": "cra", "unit_id": uid, "project_ids": "P1", "component_number": "1",
                   "score_first": first, "score_context": "" if ctx is None else ctx,
                   "second_grade": "" if g is None else g, "digital_p": "" if dig is None else dig,
                   "committed": str(committed).lower(), "is_digital": str(bool(dig and dig >= 0.5)).lower(),
                   "text": c.texts[uid]})
    ua = [{"unit_id": uids[0], "asset_rank": 1, "asset_id": "towers", "subtype_id": "mast", "asset_level": "unit",
           "own_best_probability": 0.95, "project_ids": "P1"},
          {"unit_id": uids[1], "asset_rank": 1, "asset_id": "fiber", "subtype_id": "backbone",
           "asset_level": "second_look", "own_best_probability": 0.4, "second_look_asset_id": "fiber", "project_ids": "P1"}]
    links = [{"project_id": "P1", "label_set": "cra", "unit_id": uids[0], "package_id": "P1-1", "strength": "asset",
              "shared_asset_ids": "towers", "level": "type_and_component", "level_rank": 2, "same_type": "true",
              "component_relation": "same", "sentence_component": "1", "package_component": "1",
              "package_cancelled": "false"},
             {"project_id": "P1", "label_set": "cra", "unit_id": uids[1], "package_id": "P1-2", "strength": "asset",
              "shared_asset_ids": "fiber", "level": "asset", "level_rank": 5, "same_type": "false",
              "component_relation": "unknown", "sentence_component": "1", "package_component": "",
              "package_cancelled": "false"}]
    commitments = [{"commitment_id": "c1", "project_id": "P1", "label_set": "cra", "instrument": "investment",
                    "commitment_key": "asset_type", "asset_id": "towers", "subtype_id": "mast", "sentences": 1}]
    members = [{"commitment_id": "c1", "project_id": "P1", "label_set": "cra", "unit_id": uids[0]}]
    with pg.transaction():
        decision_tables.prepare(pg)
        postgres.load_rows(pg, "measure_findings", decision_tables.FINDING_COLS, mf, "t")
        postgres.load_rows(pg, "unit_assets", decision_tables.UNIT_ASSET_COLS, ua, "t")
        postgres.load_rows(pg, "commitment_package_links", decision_tables.STRENGTH_COLS, links, "t")
        postgres.load_rows(pg, "commitments", decision_tables.COMMITMENT_COLS, commitments, "t")
        postgres.load_rows(pg, "commitment_members", decision_tables.MEMBER_COLS, members, "t")
        for kind, lset, lid, item, score, answer in (
                ("package_measure", "cra", "cra", "P1-2", 0.8, {}),
                ("package_asset_subtype", "assets", "towers", "P1-1", 1, {"labels": ["mast"]}),
                ("type", "cra", "site", uids[0], 0.7, {}), ("type", "cra", "route", uids[0], 0.2, {}),
                ("asset", "assets", "towers", uids[0], 0.95, {})):
            qsha = scores.question_shas(kind, lset if kind in ("type", "package_measure") else None)[(lset, lid)]
            pg.execute(f"INSERT INTO {db.SCHEMA}.scores (kind, label_set, label_id, item_id, question_sha, score, "
                       f"answer) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                       (kind, lset, lid, item, qsha, score, json.dumps(answer)))
    pg.commit()
    return uids


def test_sample_grade_and_tune_end_to_end(pg, corpus, fake_chat, monkeypatch, capsys):
    from wbg_portfolio.shared import db
    data = corpus
    uids = _publish(pg, data)
    assert sample.draw(pg, data, 1, dry_run=True) == {}
    assert not os.path.exists(sample.folder(data, 1))
    rows = sample.draw(pg, data, 1, log=lambda *_: None)
    assert {r["unit_id"] for r in rows["measure"]} == set(uids)            # a tiny population: every pi is 1
    assert all(r["pi"] == 1 and r["set"] in ("tuning", "holdout") for k in rows for r in rows[k])
    with pytest.raises(SystemExit):
        sample.draw(pg, data, 1, log=lambda *_: None)                  # a drawn seed is never drawn over
    links = {r["package_id"]: r for r in rows["link"]}
    assert links["P1-1"]["same_type"] and links["P1-1"]["region"] == "2 same type, same component"
    assert links["P1-1"]["commitment_ids"] == ["c1"] and links["P1-1"]["commitment_keys"] == ["asset_type"]
    assert links["P1-2"]["region"] == "5 same asset, component unknown" and links["P1-2"]["commitment_ids"] == []
    pm = {r["package_id"]: r for r in rows["package_measure"]}
    assert pm["P1-2"]["region"] == "score0.7-0.9" and not pm["P1-2"]["has_asset"]   # scored without an asset
    assert pm["P1-1"]["region"].startswith("never asked")
    assert [r["unit_id"] for r in rows["asset"]] == [uids[0], uids[1]]
    assert rows["asset"][0]["own_scores"] == {"towers": pytest.approx(0.95)}
    first = next(r for r in rows["measure"] if r["unit_id"] == uids[0])
    assert first["type_scores"] == {"site": pytest.approx(0.7), "route": pytest.approx(0.2)} and first["ask_types"]

    fake_chat.reply = _reply
    with pytest.raises(SystemExit):                       # the cap: nothing asked when the estimate passes it
        monkeypatch.setattr(G, "measured_price", lambda conn, mdl: 0.01)
        monkeypatch.setenv("WBG_SPEND_CAP_USD", "0.001")
        monkeypatch.setenv("WBG_SPEND_SINCE", "1970-01-01")
        G.grade(pg, data, 1, api_key="k", log=lambda *_: None)
    assert fake_chat.calls == []
    monkeypatch.setattr(G, "measured_price", lambda conn, mdl: None)
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "0.0001")
    said = []
    with pytest.raises(SystemExit):                       # an unmeasured grader: the pilot's upper bound passes it
        G.grade(pg, data, 1, api_key="k", log=said.append)
    assert any("no measured price yet" in line and "chat model's prices" in line for line in said)
    assert fake_chat.calls == []
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "5")
    assert G.grade(pg, data, 1, api_key="k", log=lambda *_: None)
    n = len(fake_chat.calls)
    n_items = sum(len(v) for k, v in G.items(data, 1).items() if k)
    assert n == 3 * n_items
    assert all(b["messages"][0]["role"] == "system" and b["max_tokens"] == 1500 and "reasoning" not in b
               for b in fake_chat.calls)
    assert G.grade(pg, data, 1, api_key="k", log=lambda *_: None)    # a restart asks nothing again
    assert len(fake_chat.calls) == n
    spent = db.one(pg, f"SELECT sum(cost_usd), sum(calls) FROM {db.STORE}.spend")
    assert int(spent[1]) == n

    out, no_truth, _ = tune.load(pg, data, 1, G.GRADERS)
    assert not no_truth and all(r["truth"]["lenient"] for r in out["measure"])
    report = tune.tune(pg, data, 1, log=lambda *_: None, settings=["band.context=0.65"])
    text = open(report, encoding="utf-8").read() + open(os.path.join(os.path.dirname(report), "holdout_s1.json")).read()
    for uid in uids:
        assert Corpus(data, vectors=False).texts[uid].split("\n")[-1] not in text
    assert "Supply of towers" not in text and "Consulting on roads" not in text
    q = db.rows(pg, f"SELECT label_set, sheet, scope FROM {db.SCHEMA}.measure_quality")
    if any(r["set"] == "holdout" for r in rows["measure"]):
        assert q == [("cra", "holdout", "overall")]
    calls = len(fake_chat.calls)
    holdout_file = os.path.join(os.path.dirname(report), "holdout_s1.json")
    first_holdout = open(holdout_file, "rb").read()
    tune.tune(pg, data, 1, log=lambda *_: None, settings=["band.context=0.65"])    # tuning asks nothing, any time
    assert len(fake_chat.calls) == calls
    assert open(holdout_file, "rb").read() == first_holdout            # a rerun is byte-identical: no clock in it

    path = G.export_agreement_sheet(data, 1, n=3, log=lambda *_: None)
    import csv
    with open(path, newline="", encoding="utf-8") as fh:
        got = list(csv.DictReader(fh))
    assert len(got) == 3 and all(r["grade"] == "" for r in got)
    assert all("grade" not in r["paragraph"] for r in got)
    got[0]["grade"], got[1]["grade"], got[1]["digital"] = "0", "3", "yes"
    files.write_csv(path, G.AGREEMENT_COLS, got)
    res = G.read_agreement_sheet(pg, data, 1, path, log=lambda *_: None)
    assert res["items"] == 2
    for x in res["graders"].values():
        assert x["n"] == 2 and x["exact"] == 0 and x["lenient_agree"] == 1 and x["more_generous"] == 1 and x["digital_agree"] == 1
    with pytest.raises(SystemExit):
        G.export_agreement_sheet(data, 1, n=3, log=lambda *_: None)          # never over a file that may hold grades


def test_a_unit_that_cannot_be_shown_is_left_out_before_the_draw_and_reported(pg, corpus, fake_chat):
    from wbg_portfolio.shared import db
    uids = _publish(pg, corpus)
    pg.execute(f"INSERT INTO {db.SCHEMA}.measure_findings (label_set, label_id, unit_id, project_ids, score_first, "
               f"is_committed, is_digital) SELECT label_set, label_id, 'X:not-in-this-corpus', project_ids, "
               f"score_first, is_committed, is_digital FROM {db.SCHEMA}.measure_findings WHERE unit_id = %s",
               (uids[0],))
    pg.commit()
    logged = []
    rows = sample.draw(pg, corpus, 2, log=logged.append)
    assert "X:not-in-this-corpus" not in {r["unit_id"] for r in rows["measure"]}
    assert {r["unit_id"] for r in rows["measure"]} == set(uids)          # every pi still 1: nothing biased low
    manifest = json.load(open(os.path.join(sample.folder(corpus, 2), "sample.json")))
    assert manifest["left_out_before_draw"]["measure"] == 1
    assert any("left out of the population before the draw" in line for line in logged)


def test_a_sentence_not_in_its_paragraph_is_shown_alone_marked():
    text = sample.mark("A paragraph about something else. " * 300, "The sentence nobody wrote.")
    assert text == ">>> The sentence nobody wrote. <<<"
    long_p = "Filler words here. " * 400 + "The sentence. " + "More filler. " * 400
    cut = sample.mark(long_p, "The sentence.")
    assert ">>> The sentence. <<<" in cut and len(cut) <= sample.PARAGRAPH_CHARS + 20


def test_a_part_drawn_sample_is_never_graded_or_tuned(tmp_path):
    data = str(tmp_path)
    folder = sample.folder(data, 5)
    os.makedirs(folder)
    open(sample.path_of(data, 5, "measure"), "w").write("")          # the draw was killed after one kind
    with pytest.raises(SystemExit, match="not whole"):
        G.items(data, 5)
    with pytest.raises(SystemExit, match="sample.json"):
        G.answers(None, data, 5)

