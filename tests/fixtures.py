"""What several test files share that is not a pytest fixture (those are in conftest.py): the fake
models of the running test, a first pass set by hand, the decisions run end to end, a query
function over the test schema, a graded question and a run of the command."""
import os

import numpy
import pandas as pd

import demo_seed

from wbg_portfolio import cli
from wbg_portfolio.shared import control_panel, db, files
from wbg_portfolio.shared import openrouter
from wbg_portfolio.search import score
from wbg_portfolio.decide import ask
from wbg_portfolio.decide import funnel
from wbg_portfolio.decide import links
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.decide import second_look
from wbg_portfolio.decide import types
from wbg_portfolio.decide.corpus import Corpus
from wbg_portfolio.publish import corpus_tables
from wbg_portfolio.publish import postgres
from wbg_portfolio.publish import decision_tables

QUIET = dict(log=lambda *_: None)
FAKES = {}       # the running test's fake decision model ("model") and fake chat model ("chat"), for looks below


def first_pass(pg, corpus, score=0.95, units=(0,), name="cra"):
    """`name` scored by the funnel, then the first-pass score of the chosen units set by hand."""
    c = Corpus(corpus)
    funnel.run(pg, corpus, name, corpus=c, api_key="k", **QUIET)
    template = db.rows(pg, f"SELECT item_id FROM {db.SCHEMA}.scores WHERE kind = 'measure' AND label_set = %s",
                       (name,))[0][0]
    for i in units:
        u = c.index[i]["unit_id"]
        if u != template:
            pg.execute(f"INSERT INTO {db.SCHEMA}.scores SELECT kind, label_set, label_id, %s, state_sha, "
                       f"question_sha, score, answer, served, route, round, cosine, rank FROM {db.SCHEMA}.scores "
                       f"WHERE item_id = %s AND kind = 'measure'", (u, template))
        pg.execute(f"UPDATE {db.SCHEMA}.scores SET score = %s WHERE item_id = %s AND kind = 'measure'", (score, u))
    pg.commit()
    return c


def count(pg, kind):
    return db.one(pg, f"SELECT count(*) FROM {db.SCHEMA}.scores WHERE kind = %s", (kind,))[0]


def looks(pg, corpus, c, names):
    """The digital question, then each measure's two second looks: what the band rule needs before a
    first-pass score commits a sentence."""
    model = FAKES["model"]       # the fibre sentence and the road read as the measure with the paragraph
    model.also_yes = tuple(model.also_yes) + ("fibre backbone", "road will be widened")
    second_look.digital(pg, corpus, c, list(names), api_key="k", **QUIET)
    for n in names:
        second_look.measure_second(pg, corpus, c, n, api_key="k", **QUIET)
    del model[:], FAKES["chat"].calls[:]      # the setup's own requests are not what a test counts


def run_all(pg, corpus, log=lambda *_: None):
    c = Corpus(corpus)
    funnel.run(pg, corpus, "assets", corpus=c, api_key="k", log=log)
    funnel.run(pg, corpus, "cra", corpus=c, api_key="k", log=log)
    second_look.digital(pg, corpus, c, ["cra"], api_key="k", log=log)
    second_look.measure_second(pg, corpus, c, "cra", api_key="k", log=log)
    for step in (second_look.policy, second_look.asset_second, second_look.asset_subtype):
        step(pg, corpus, c, ["cra"], api_key="k", log=log)
    types.types(pg, corpus, c, "cra", api_key="k", log=log)
    links.package_assets(pg, corpus, c, api_key="k", log=log)
    second_look.package_asset_second(pg, corpus, c, api_key="k", log=log)
    links.package_measure(pg, corpus, c, ["cra"], api_key="k", log=log)
    return c


def query(pg):
    def q(sql, params=None):
        cur = pg.execute(sql, params)
        return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])
    return q


def published_query(pg, corpus):
    c = run_all(pg, corpus)
    with postgres.transaction(pg):
        corpus_tables.load(pg, corpus, log=lambda *_: None)
    decision_tables.publish(pg, corpus, corpus=c, log=lambda *_: None)
    return query(pg)


LAB = {"id": "cra", "name": "Hazard assessment", "definition": "an assessment of hazards"}
SCALE = ["Not {name}.", "{name} as background.", "{name} planned.", "{name} committed."]
GQ = Q.graded_question(LAB, SCALE)


def items(n, word="hazard assessment"):
    return [(f"u{i}", {"sentence": f"{word if i % 2 == 0 else 'road'} {i}"}, {"cra": GQ})
            for i in range(n)]


def wide_corpus(corpus, fake_model, monkeypatch):
    """Three sentences committed to the measure (the third is not digital), unit 1 with no
    first-pass asset, a key that is no key (the spend window is conftest's spend_window)."""
    fake_model.also_yes = ("fibre backbone", "road will be widened")
    fake_model.no_fibre = ("fibre backbone",)
    fake_model.strong_too = ("consulting on roads",)       # a package with no asset that names the measure
    folder, _ = score.run_folder("cra", corpus)
    scores = numpy.load(os.path.join(folder, "scores.npy"))
    scores[:3, :] = 0.9
    numpy.save(os.path.join(folder, "scores.npy"), scores)
    monkeypatch.setattr(openrouter, "key", lambda required=False: "k")
    return corpus


def pin(monkeypatch, **kw):
    """Settings of the control panel set for one test, the others as the test panel has them."""
    live = control_panel.settings
    monkeypatch.setattr(control_panel, "settings", lambda: {**live(), **kw})


def plan_lines(*blocks):
    """The lines of a plan rendition from blocks of text, as the plan reader takes them."""
    return "\n".join(blocks).split("\n")


PLAN_HEADER = """GOODS
Activity Reference No. /
Description
Loan / Credit N o.
Component Review Type Method
Market Approac h
Estimated Am ount (US$)
Actual Amount
(US$)
Process St atus
Planned Actual Planned Actual"""


def graded_sentences(n=40, seed=0):
    """Graded yes sentences near (1, 0, 0), no sentences near (0, 1, 0); the
    model's score is uninformative (0.5 for all)."""
    rng = numpy.random.default_rng(seed)
    vecs, graded = {}, []
    for i in range(n):
        y = i % 2
        base = numpy.array([1.0, 0.0, 0.0]) if y else numpy.array([0.0, 1.0, 0.0])
        vecs[f"u{i}"] = base + 0.1 * rng.normal(size=3)
        graded.append((f"u{i}", y))
    return graded, {u: 0.5 for u, _ in graded}, vecs


def heading_rows(text, block="heading"):
    rows, pos = [], 0
    for line in text.splitlines(keepends=True):
        rows.append({"char_start": pos, "char_end": pos + len(line.rstrip("\n")),
                     "block": block, "page_from": 1})
        pos += len(line)
    return rows


def open_gate_when_run_stops(monkeypatch, gate):
    """Sets `gate` (a threading.Event) the moment ask.run_requests stops sending and waits for the requests in
    flight: a test's slow requests wait on it, so they are in flight when the run stops, however slow the machine."""
    class Pool(ask.ThreadPoolExecutor):
        def shutdown(self, *a, **k):
            gate.set()
            super().shutdown(*a, **k)
    monkeypatch.setattr(ask, "ThreadPoolExecutor", Pool)


def write_table(path, rows):
    """A CSV table from dict rows, its columns the first row's keys: the one writer the tests use."""
    files.write_csv(path, list(rows[0]), rows)


def publish_demo(pg, seed=5, n_projects=12, log=lambda *_: None):
    """The invented demo dataset (tests/demo_seed.py) published into the test schema with the real views."""
    demo_seed.publish(pg, demo_seed.Demo(seed=seed, n_projects=n_projects).build().finish_tables(), log=log)
    pg.commit()
    return pg


def run(corpus, *args):
    return cli.main(["--data", corpus, "run", "--fresh-store", *args])      # the test store starts empty
