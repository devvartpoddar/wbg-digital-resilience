"""Shared fixtures: a live control panel with the starting values the tests
were written against, a scratch Postgres schema, an invented corpus and a
fake decision model. No document text is committed."""
import csv
import hashlib
import json
import os
import re
import sys
import tempfile
import uuid

import numpy
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "src"))

os.environ.setdefault("WBG_ASK_BATCH", "0")

STARTING = {"posterior.on": "true", "floor.default": "0.5", "floor.types": "0.5",
            "asset.floor": "0.3", "asset.decay": "0.4",
            "asset.multiple": "true", "link.asset_yes": "0.5", "floor.ask": "0.99",
            "asset.ask_floor": "0.3"}
# The tests read inputs/config/control_panel.csv with these starting values pinned on top.


def _test_panel():
    live = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "inputs", "config", "control_panel.csv")
    with open(live, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        if r["setting"] in STARTING:
            r["value"] = STARTING[r["setting"]]
    fd, path = tempfile.mkstemp(prefix="wbg-panel-", suffix=".csv")
    with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return path


from wbg_portfolio.shared import control_panel as _panel

_panel.PATH = _test_panel()

# After the panel is pinned: these import the package, which reads settings as it loads.
from wbg_portfolio.shared import db              # noqa: E402
from fixtures import LIVE, wide_corpus           # noqa: E402


@pytest.fixture(autouse=True)
def cohort_file(tmp_path_factory, monkeypatch):
    """A cohort file that includes the invented projects (the scope of every paid question
    is the real file's included rows, and the invented ids are not in it)."""
    path = tmp_path_factory.mktemp("cohort") / "cohort.csv"
    ids = ["P1", "P2", "P3", "P5", "P9"] + [f"P{n:06d}" for n in range(1, 10)]
    path.write_text("project_id,country_code,region,approval_fy,practice,included,exclusion_reason,"
                    "cohort_set,cohort_version\n" +
                    "".join(f"{i},KE,Africa,2023,,true,,digital,t\n" for i in ids), encoding="utf-8")
    monkeypatch.setenv("WBG_COHORT", str(path))
    return path


@pytest.fixture(autouse=True)
def spend_window(monkeypatch):
    """An open spend window, as ./wbg_portfolio run --max-spend opens one: every paid step refuses
    to start without it, and the fake models are paid steps. A test of the refusal removes it."""
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "1000")
    monkeypatch.setenv("WBG_SPEND_SINCE", "1970-01-01T00:00:00Z")


def write_csv(path, cols, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})


# ------------------------------------------------------------ Postgres

@pytest.fixture
def pg(monkeypatch):
    """A connection with its own schema pair (t_<hex>, t_<hex>_store), dropped
    afterwards. Skips when no Postgres answers at $WBG_PG."""
    from wbg_portfolio.shared import db
    try:
        conn = db.connect()
    except Exception as exc:                                    # noqa: BLE001
        pytest.skip(f"no Postgres at {db.DSN}: {exc}")
    name = "t_" + uuid.uuid4().hex[:10]
    monkeypatch.setattr(db, "SCHEMA", name)
    monkeypatch.setattr(db, "STORE", name + "_store")
    db.ensure(conn)
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {name}")
    conn.commit()
    yield conn
    conn.rollback()
    conn.execute(f"DROP SCHEMA IF EXISTS {name} CASCADE")
    conn.execute(f"DROP SCHEMA IF EXISTS {name}_store CASCADE")
    conn.commit()
    conn.close()


# ------------------------------------------------------------ an invented corpus

PARAS = ["The project will finance a hazard assessment of tower sites. Floods are frequent.",
         "A new fibre backbone will be built. The road will be widened.",
         "Background on the economy."]
SENTS = [("D:p00001", "The project will finance a hazard assessment of tower sites."),
         ("D:p00001", "Floods are frequent."),
         ("D:p00002", "A new fibre backbone will be built."),
         ("D:p00002", "The road will be widened."),
         ("D:p00003", "Background on the economy.")]
PARA_COLS = ["paragraph_id", "doc_id", "project_ids", "ordinal", "section_path", "section_title",
             "block", "char_start", "char_end", "n_tokens", "text_sha256", "page_from", "page_to",
             "parser", "for_model", "list_item", "table_id", "raw_start", "raw_end",
             "component_number", "component_name", "subcomponent_number", "subcomponent_name",
             "component_mentions"]


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    """data/ with one document of four search units (row 0 a hazard assessment
    of towers, row 1 fibre, rows 2 and 3 neither; one sentence is too short
    and left out), embedded as unit vectors, one measure (cra) with a word pattern
    and one asset set (towers, fiber), each with a scored search run. Returns
    the data root."""
    data = tmp_path / "data"
    text = "\n\n".join(PARAS)
    (data / "appraisal" / "text").mkdir(parents=True)
    (data / "appraisal" / "text" / "D.txt").write_text(text, encoding="utf-8")
    paras, at = [], 0
    for i, t in enumerate(PARAS, 1):
        paras.append({"paragraph_id": f"D:p{i:05d}", "doc_id": "D", "project_ids": "P1",
                      "ordinal": i, "block": "narrative", "for_model": "true", "char_start": at,
                      "char_end": at + len(t), "section_title": "Project Components",
                      "component_number": "1", "n_tokens": len(t.split()),
                      "text_sha256": hashlib.sha256(t.encode()).hexdigest()})
        at += len(t) + 2
    write_csv(str(data / "appraisal" / "paragraphs.csv"), PARA_COLS, paras)
    sents = []
    for n, (pid, s) in enumerate(SENTS, 1):
        start = text.index(s)
        sents.append({"sentence_id": f"{pid}:s{n:03d}", "paragraph_id": pid, "doc_id": "D",
                      "char_start": start, "char_end": start + len(s), "n_tokens": len(s.split()),
                      "text_sha256": hashlib.sha256(s.encode()).hexdigest()})
    write_csv(str(data / "appraisal" / "sentences.csv"),
              ["sentence_id", "paragraph_id", "doc_id", "char_start", "char_end", "n_tokens",
               "text_sha256"], sents)
    write_csv(str(data / "appraisal" / "components.csv"),
              ["project_ids", "doc_id", "doc_kind", "disclosure_date", "source", "level", "number", "name",
               "name_key", "cost_usd_m", "cost_before_usd_m", "action", "page"],
              [{"project_ids": "P1", "doc_id": "D", "doc_kind": "pad", "disclosure_date": "2024-01-02",
                "source": "datasheet", "level": "component", "number": "1", "name": "Connectivity",
                "name_key": "connectivity", "cost_usd_m": "10", "page": "3"}])
    write_csv(str(data / "projects" / "projects.csv"),
              ["project_id", "cohort_set", "sector", "in_projects_interface", "project_name", "status", "approval_date",
               "approval_fy", "closing_date", "region", "country_code", "country_name", "lending_instrument",
               "commitment_usd_m", "commitment_v2_usd_m", "commitment_v3_usd_m", "record_source", "practice",
               "practice_code", "sectors", "managing_unit", "unit_code", "unit_doc_id", "unit_as_of"],
              [{"project_id": "P1", "cohort_set": "digital", "in_projects_interface": "true",
                "project_name": "Connect", "status": "Active", "approval_date": "2023-06-01", "approval_fy": "2023",
                "closing_date": "2029-06-30", "region": "Africa", "country_code": "KE", "country_name": "Kenya",
                "lending_instrument": "Investment Project Financing", "commitment_usd_m": "100",
                "record_source": "v2+v3", "practice": "Digital"}])
    write_csv(str(data / "raw" / "documents.csv"),
              ["doc_id", "project_ids", "doc_type", "doc_kind", "title", "disclosure_date", "lang", "fetched_at",
               "pdf_url", "pdf_bytes", "pdf_sha256", "owner_unit"],
              [{"doc_id": "D", "project_ids": "P1", "doc_type": "Project Appraisal Document", "doc_kind": "pad",
                "title": "Connect PAD", "disclosure_date": "2024-01-02", "lang": "English",
                "fetched_at": "2026-10-01T00:00:00Z", "pdf_url": "https://x/D.pdf", "pdf_bytes": "1",
                "pdf_sha256": "0" * 64}])
    pk_cols = ["package_id", "project_id", "borrower_ref", "borrower_ref_norm", "description", "description_clean",
               "description_match", "description_sha256", "description_lang", "lot_or_phase", "component_number",
               "component", "component_source", "component_doc_id", "glue_repairs", "is_rebid", "is_placeholder",
               "clean_version", "category", "method", "method_name", "method_source", "method_raw",
               "market_approach", "status", "status_raw", "status_source", "status_as_of", "planned_date",
               "revised_date", "estimated_amount", "currency", "amount_source", "actual_amount", "plan_version",
               "plan_disclosure_date", "in_latest_plan", "fetched_at"]
    write_csv(str(data / "procurement" / "packages.csv"), pk_cols,
              [{"package_id": "P1-1", "project_id": "P1", "borrower_ref": "KE-1", "borrower_ref_norm": "ke1",
                "description": "Supply of towers", "description_clean": "Supply of towers", "description_lang": "en",
                "component_number": "1", "component": "Connectivity", "is_rebid": "false",
                "is_placeholder": "false", "category": "Goods", "method": "RFB", "status": "Pending",
                "planned_date": "2027-01-01", "estimated_amount": "1000", "currency": "USD",
                "in_latest_plan": "true"},
               {"package_id": "P1-2", "project_id": "P1", "borrower_ref": "KE-2", "borrower_ref_norm": "ke2",
                "description": "Consulting on roads", "description_clean": "Consulting on roads",
                "description_lang": "en", "is_rebid": "false", "is_placeholder": "false", "category": "Consulting",
                "method": "QCBS", "status": "Signed", "planned_date": "2025-01-01", "in_latest_plan": "true"}])
    write_csv(str(data / "procurement" / "notices.csv"),
              ["notice_id", "project_id", "notice_type", "notice_status", "publication_date", "deadline_date",
               "borrower_ref", "borrower_ref_norm", "description", "description_clean", "description_match",
               "description_sha256", "description_lang", "is_placeholder", "glue_repairs", "category", "method",
               "method_name", "country_name", "package_id", "package_link", "clean_version"], [])
    write_csv(str(data / "procurement" / "awards.csv"),
              ["contract_id", "project_id", "borrower_ref", "borrower_ref_norm", "description", "description_clean",
               "description_match", "description_sha256", "description_lang", "is_placeholder", "glue_repairs",
               "clean_version", "signed_date", "no_objection_date", "total_amount", "currency", "category",
               "method", "method_name", "review_type", "supplier_name", "supplier_country", "supplier_amount",
               "region", "sector", "package_id", "package_link", "notice_ids"], [])
    from wbg_portfolio.search import units
    us = [u for u in units.search_units(str(data)) if not u["left_out"] and not u["copy_of"]]
    index_cols = ["row"] + [c for c in units.UNIT_COLS
                            if c not in ("char_start", "char_end", "n_tokens", "left_out",
                                         "copy_of")] + ["copies"]
    emb = data / "embeddings"
    emb.mkdir()
    write_csv(str(emb / "sentence_index.csv"), index_cols,
              [dict(u, row=i, copies="") for i, u in enumerate(us)])
    m = numpy.zeros((len(us), 4), dtype="float32")
    for i in range(len(us)):
        m[i, i % 4] = 1.0
    numpy.save(str(emb / "sentence_emb.npy"), m)
    lab = tmp_path / "labels"
    write_csv(str(lab / "cra.csv"), ["measure_id", "measure_name", "definition", "active"],
              [{"measure_id": "cra", "measure_name": "Hazard assessment",
                "definition": "an assessment of hazards", "active": "true"}])
    write_csv(str(lab / "scale.csv"), ["grade", "description"],
              [{"grade": g, "description": d} for g, d in enumerate(
                  ["Not {name}.", "{name} as background.", "{name} planned.", "{name} committed."])])
    write_csv(str(lab / "cra_patterns.csv"), ["measure_id", "pattern_id", "pattern", "active"],
              [{"measure_id": "cra", "pattern_id": "hz", "pattern": r"\bhazard assessment\b",
                "active": "true"}])
    write_csv(str(lab / "cra_queries.csv"), ["measure_id", "query_id", "query", "active"],
              [{"measure_id": "cra", "query_id": "q1", "query": "assess hazards", "active": "true"}])
    write_csv(str(lab / "cra_types.csv"),
              ["measure_id", "type_id", "type_name", "definition", "active"],
              [{"measure_id": "cra", "type_id": "site", "type_name": "Site assessment",
                "definition": "at identified sites", "active": "true"},
               {"measure_id": "cra", "type_id": "route", "type_name": "Route assessment",
                "definition": "along a corridor", "active": "true"}])
    write_csv(str(lab / "assets.csv"), ["asset_id", "asset_name", "definition", "active"],
              [{"asset_id": "towers", "asset_name": "Mobile networks", "definition": "masts",
                "active": "true"},
               {"asset_id": "fiber", "asset_name": "Fibre networks", "definition": "cables",
                "active": "true"}])
    write_csv(str(lab / "assets_queries.csv"), ["asset_id", "query_id", "query", "active"],
              [{"asset_id": "towers", "query_id": "t1", "query": "towers", "active": "true"},
               {"asset_id": "fiber", "query_id": "f1", "query": "fibre", "active": "true"}])
    write_csv(str(lab / "assets_subtypes.csv"),
              ["asset_id", "subtype_id", "subtype_name", "definition", "active", "version"],
              [{"asset_id": a, "subtype_id": st, "subtype_name": nm, "definition": d, "active": "true",
                "version": "v1"} for a, st, nm, d in (
                  ("towers", "mast", "Masts", "tall masts"), ("towers", "unspecified", "Not stated", "no kind stated"),
                  ("fiber", "backbone", "Backbone", "long distance cable"),
                  ("fiber", "unspecified", "Not stated", "no kind stated"))])
    import shutil
    for f in ("flags.csv", "assets_scale.csv"):
        shutil.copy(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                 "inputs", "taxonomy", f), str(lab / f))
    from wbg_portfolio.shared import labels
    monkeypatch.setattr(labels, "LABEL_DIRS", (str(lab),))
    from wbg_portfolio.decide import questions
    monkeypatch.setattr(questions, "ROOT", str(tmp_path))
    os.makedirs(tmp_path / "analysis" / "labels")
    os.replace(str(lab / "scale.csv"), str(tmp_path / "analysis" / "labels" / "scale.csv"))
    # scored search runs: cosine 0.9 for the sentences each label is about
    from wbg_portfolio.search import embed
    from wbg_portfolio.search import score
    monkeypatch.setattr(embed, "DEFAULT_DIM", 4)
    for name, hits in (("cra", {0: 0.9}), ("assets", {0: 0.9, 1: 0.9})):
        queries = score.load_queries(name)
        folder, _ = score.run_folder(name, str(data))
        os.makedirs(folder)
        score._write(os.path.join(folder, "queries.csv"), score.QUERY_COLS, queries)
        scores = numpy.zeros((len(us), len(queries)), dtype="float32")
        for j, q in enumerate(queries):
            for i, c in hits.items():
                if name == "cra" or (q["label_id"] == "towers") == (i == 0):
                    scores[i, j] = c
        numpy.save(os.path.join(folder, "scores.npy"), scores)
        with open(os.path.join(folder, "manifest.json"), "w") as fh:
            json.dump({"index_sha256": score._sha_file(str(emb / "sentence_index.csv"))}, fh)
    from wbg_portfolio.search import embed
    root = embed.cache_root(str(data), embed.DEFAULT_MODEL, 4)
    vec = lambda i: numpy.eye(4, dtype="float32")[i].tobytes()
    for name, hits in (("cra", {"q1": 0}), ("assets", {"t1": 0, "f1": 1})):
        for q in score.load_queries(name):
            embed.write_cached(root, q["text_sha256"], vec(hits.get(q["query_id"], 3)))
    for text, i in (("Supply of towers", 0), ("Consulting on roads", 2)):
        embed.write_cached(root, hashlib.sha256(text.encode()).hexdigest(), vec(i))
    return str(data)


@pytest.fixture
def fake_model(monkeypatch):
    """A decision model that says yes (grade 3, or Yes) to any item whose text
    holds 'hazard assessment' or 'tower' for a towers question, 'fibre' for a
    fibre one; no otherwise. Records every request body."""
    from wbg_portfolio.shared import openrouter

    class Calls(list):
        also_yes = ()           # texts a test wants the measure question to say yes to as well
        no_fibre = ()           # texts a test wants the fibre asset question to say no to
        strong_too = ()         # package texts a test wants the package-measure question to say yes to

    calls = Calls()
    LIVE.clear()
    LIVE["model"] = calls

    def post(path, b, api_key, **kw):
        calls.append(b)
        out = {}
        for bq, q in b["questions"].items():
            m_ = re.match(r"(i\d\d) (.+)$", bq)                # a batch stub: "i01 fiber"
            field = m_.group(1) if m_ and m_.group(1) in b["state"] else None
            text = b["state"][field] if field else json.dumps(b["state"])
            asked = (b["state"].get(f"q {m_.group(2)}") if field else q["instructions"]).lower()
            t = text.lower()
            sentence = (b["state"].get(field) if field else b["state"].get("sentence", "")).lower()
            if "carrying out" in asked:                       # the link question reads the package
                m = re.search(r"package[\"']?: ?[\"']?([^\n\"]*)", text)
                t = m.group(1).lower() if m else ""
            if len(q["criteria"]) == 3:                       # a fit question: Does <label> apply
                label = asked.split("does ", 1)[1].split(" apply", 1)[0]
                yes = (("site" in label and "site" in t) or ("route" in label and "corridor" in t)
                       or ("mobile" in label and "tower" in t) or ("fibre" in label and "fibre" in t)
                       or ("carrying out" in label and "tower" in t)
                       or ("hazard" in label and "procurement package" in asked
                           and ("tower" in t or any(w in t for w in calls.strong_too))))
            else:                                             # a graded question: relate to <label>
                yes = (("hazard" in asked and ("hazard assessment" in t or any(w in t for w in calls.also_yes)))
                       or ("mobile" in asked and "tower" in t)
                       or ("fibre" in asked and "fibre" in t and not any(w in t for w in calls.no_fibre))
                       or ("digital technology" in asked and any(w in sentence for w in ("tower", "fibre"))))
            n = len(q["criteria"])
            probs = {str(i): 0.0 for i in range(n)}
            probs[str(n - 1) if yes else "0"] = 0.9
            probs["1"] = 0.1
            out[bq] = {"type": "score", "probabilities": probs}
        return {"model": "m", "usage": {"cost": 0.0001}, "answers": out}
    monkeypatch.setattr(openrouter, "post", post)
    return calls


class _Chat:
    """The fake chat model's record: every request body, and `reply`, a
    function from the prompt to the text the model sends back."""

    def __init__(self):
        self.calls = []
        self.reply = self.default

    @staticmethod
    def default(prompt):
        if '{"grade"' in prompt:
            return '{"grade": 3}'
        if '"answer": "<one of: investment, policy>"' in prompt:
            return '{"answer": "investment"}'
        if '"answer": "yes"' in prompt:
            return '{"answer": "yes"}'
        m = re.search(r'"answer": "<one of: ([^>]*)>"', prompt)
        if m:
            return json.dumps({"answer": m.group(1).split(", ")[0]})
        return '{"labels": []}'

    def prompts(self):
        return [c["messages"][0]["content"] for c in self.calls]


@pytest.fixture
def fake_chat(monkeypatch, fake_model):
    """The chat model (/v1/chat/completions) on top of the fake decision model:
    replies come from fake_chat.reply(prompt), a JSON object by default."""
    from wbg_portfolio.shared import openrouter
    inner, chat = openrouter.post, _Chat()
    LIVE["chat"] = chat

    def post(path, b, api_key, **kw):
        if path != "/v1/chat/completions":
            return inner(path, b, api_key, **kw)
        chat.calls.append(b)
        return {"model": "chat-served", "usage": {"cost": 0.0002},
                "choices": [{"message": {"content": chat.reply(b["messages"][-1]["content"])}}]}
    monkeypatch.setattr(openrouter, "post", post)
    return chat


@pytest.fixture
def schema(monkeypatch):
    """Scores, decision tables and views in schema t_<x>; stored answers in t_<x>_store
    (WBG_SCHEMA=t_<x> WBG_STORE=t_<x>_store, as WBG_SCHEMA=wbg_v2 WBG_STORE=wbg_store would)."""
    try:
        conn = db.connect()
    except Exception as exc:                                    # noqa: BLE001
        pytest.skip(f"no Postgres at {db.DSN}: {exc}")
    name = "t_" + uuid.uuid4().hex[:10]
    monkeypatch.setattr(db, "SCHEMA", name)
    monkeypatch.setattr(db, "STORE", name + "_store")
    monkeypatch.setenv("WBG_SCHEMA", name)
    monkeypatch.setenv("WBG_STORE", name + "_store")
    db.ensure(conn)
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {name}")
    conn.commit()
    yield conn
    conn.rollback()
    conn.execute(f"DROP SCHEMA IF EXISTS {name} CASCADE")
    conn.execute(f"DROP SCHEMA IF EXISTS {name}_store CASCADE")
    conn.commit()
    conn.close()


@pytest.fixture
def wide(corpus, fake_model, fake_chat, monkeypatch):
    return wide_corpus(corpus, fake_model, monkeypatch)
