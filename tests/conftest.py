"""Shared fixtures: a live control panel with the starting values the tests
were written against, a scratch Postgres schema, an invented corpus and a
fake decision model. No document text is committed."""
import csv
import json
import os
import re
import sys
import tempfile
import uuid

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "src"))

STARTING = {"posterior.on": "true", "floor.default": "0.5", "floor.types": "0.5",
            "asset.floor": "0.3", "asset.decay": "0.4",
            "asset.multiple": "true", "link.asset_yes": "0.5", "floor.ask": "0.99",
            "asset.ask_floor": "0.3", "ask.batch_items": "0"}
# The tests read inputs/config/control_panel.csv with these starting values pinned on top, so their fixtures'
# scores sit on known sides of each cut. The live values run end to end in tests/end_to_end/test_live_settings.py.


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
import invented_corpus                           # noqa: E402
from fixtures import FAKES, publish_demo, wide_corpus, write_table   # noqa: E402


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


# ------------------------------------------------------------ Postgres

def _scratch_schema(monkeypatch, set_env):
    """A connection with its own schema pair (t_<hex>, t_<hex>_store), dropped afterwards. Skips when
    no Postgres answers at $WBG_PG. With set_env the pair is also named in WBG_SCHEMA and WBG_STORE."""
    try:
        conn = db.connect()
    except Exception as exc:                                    # noqa: BLE001
        pytest.skip(f"no Postgres at {db.DSN}: {exc}")
    name = "t_" + uuid.uuid4().hex[:10]
    monkeypatch.setattr(db, "SCHEMA", name)
    monkeypatch.setattr(db, "STORE", name + "_store")
    if set_env:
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
def pg(monkeypatch):
    """A connection to scratch schemas t_<x> (scores, decision tables, views) and t_<x>_store (stored answers)."""
    yield from _scratch_schema(monkeypatch, set_env=False)


@pytest.fixture
def schema(monkeypatch):
    """The same, named in WBG_SCHEMA and WBG_STORE as WBG_SCHEMA=wbg_v2 WBG_STORE=wbg_store would."""
    yield from _scratch_schema(monkeypatch, set_env=True)


@pytest.fixture
def demo(pg):
    """The invented demo dataset (tests/demo_seed.py: seed 5, 12 projects) published into the scratch schema
    with the real views; for another size, call fixtures.publish_demo."""
    publish_demo(pg)
    return pg


# ------------------------------------------------------------ an invented store

COHORT = [
    {"project_id": "P000001", "country_code": "AA", "region": "Western and Central Africa",
     "approval_fy": "2024", "practice": "", "included": "true", "exclusion_reason": "",
     "cohort_version": "x"},
    {"project_id": "P000002", "country_code": "BB", "region": "South Asia",
     "approval_fy": "2022", "practice": "", "included": "true", "exclusion_reason": "",
     "cohort_version": "x"},
    {"project_id": "P000003", "country_code": "", "region": "", "approval_fy": "",
     "practice": "", "included": "true", "exclusion_reason": "", "cohort_version": "x"},
    {"project_id": "P000004", "country_code": "AA", "region": "Western and Central Africa",
     "approval_fy": "2024", "practice": "", "included": "false",
     "exclusion_reason": "no_documents_disclosed", "cohort_version": "x"},
]


@pytest.fixture
def cohort(tmp_path):
    path = str(tmp_path / "cohort.csv")
    write_table(path, COHORT)
    return path


@pytest.fixture
def store(tmp_path, cohort):
    data = str(tmp_path / "data")
    write_table(os.path.join(data, "raw", "documents.csv"), [
        {"doc_id": "D1", "project_ids": "P000001", "doc_kind": "pad",
         "disclosure_date": "2023-01-01"},
        {"doc_id": "D2", "project_ids": "P000001|P000002", "doc_kind": "restructuring",
         "disclosure_date": "2025-01-01"}])
    write_table(os.path.join(data, "appraisal", "components.csv"), [
        {"project_ids": "P000001", "doc_id": "D1", "doc_kind": "pad",
         "disclosure_date": "2023-01-01", "source": "datasheet", "level": "component",
         "number": "1", "name": "Rural radio masts", "cost_usd_m": "10.00", "action": "",
         "page": "5"},
        {"project_ids": "P000001", "doc_id": "D2", "doc_kind": "restructuring",
         "disclosure_date": "2025-01-01", "source": "restructuring", "level": "component",
         "number": "1", "name": "Rural radio masts", "cost_usd_m": "12.00", "action": "",
         "page": "3"}])
    pk = {"package_id": "", "project_id": "P000001", "borrower_ref": "", "status": "",
          "planned_date": "", "estimated_amount": "", "plan_disclosure_date": "2026-01-01",
          "description_clean": "x", "category": "goods", "method": "RFB"}
    write_table(os.path.join(data, "procurement", "packages.csv"), [
        dict(pk, package_id="a", status="Pending Implementation", planned_date="2030-01-01",
             estimated_amount="100.00"),
        dict(pk, package_id="b", status="Pending", planned_date="2020-01-01",
             estimated_amount="50.00"),
        dict(pk, package_id="c", status="Signed", planned_date="2021-01-01")])
    os.makedirs(os.path.join(data, "raw", "projects"))
    with open(os.path.join(data, "raw", "projects", "P000001.json"), "w") as fh:
        fh.write("{}\n")
    write_table(os.path.join(data, "projects", "projects.csv"), [
        {"project_id": "P000001", "project_name": "Radio masts", "status": "Active",
         "closing_date": "2028-06-30", "practice": "Digital Development",
         "practice_code": "DDT", "managing_unit": "Digital Dev - West (IDD02)",
         "unit_code": "IDD02", "region": "", "country_code": "", "approval_fy": ""},
        {"project_id": "P000003", "project_name": "Roads", "status": "Active",
         "closing_date": "", "practice": "Transport", "practice_code": "TRA",
         "managing_unit": "", "unit_code": "", "region": "South Asia",
         "country_code": "CC", "approval_fy": "2023"}])
    write_table(os.path.join(data, "procurement", "packages_raw.csv"), [
        {"package_version_id": "R1:00000", "project_id": "P000001"}])
    write_table(os.path.join(data, "procurement", "notices.csv"), [
        {"notice_id": "N1", "project_id": "P000001", "publication_date": "2026-01-01",
         "deadline_date": "2030-02-01", "notice_type": "x", "borrower_ref": "",
         "description_clean": "x", "category": "goods", "method": "RFB",
         "package_id": "a", "package_link": "reference"}])
    write_table(os.path.join(data, "procurement", "awards.csv"), [
        {"contract_id": "C1", "project_id": "P000001", "signed_date": "2025-06-01",
         "total_amount": "75.50"}])
    return data


@pytest.fixture
def no_skips_left(monkeypatch):
    """The long steps' list of skipped items starts empty (the test files that read it ask for it)."""
    from wbg_portfolio.shared import long_steps
    monkeypatch.setattr(long_steps, "SKIPPED", [])


# ------------------------------------------------------------ an invented corpus

@pytest.fixture
def corpus(tmp_path, monkeypatch):
    return invented_corpus.build(tmp_path, monkeypatch)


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
    FAKES.clear()
    FAKES["model"] = calls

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
    FAKES["chat"] = chat

    def post(path, b, api_key, **kw):
        if path != "/v1/chat/completions":
            return inner(path, b, api_key, **kw)
        chat.calls.append(b)
        return {"model": "chat-served", "usage": {"cost": 0.0002},
                "choices": [{"message": {"content": chat.reply(b["messages"][-1]["content"])}}]}
    monkeypatch.setattr(openrouter, "post", post)
    return chat


@pytest.fixture
def wide(corpus, fake_model, fake_chat, monkeypatch):
    return wide_corpus(corpus, fake_model, monkeypatch)
