"""The scope of every paid question is the cohort file's included rows
(corpus.Corpus.in_scope, links.load_packages)."""
from wbg_portfolio.decide import links
from wbg_portfolio.shared import db
from wbg_portfolio.decide import funnel
from wbg_portfolio.decide.corpus import Corpus
from wbg_portfolio.decide import second_look


def cohort(path, **flags):
    ids = ["P1"] + list(flags)
    path.write_text("project_id,country_code,region,approval_fy,practice,included,exclusion_reason,"
                    "cohort_set,cohort_version\n" +
                    "".join(f"{i},KE,Africa,2023,,{'true' if flags.get(i, True) else 'false'},,digital,t\n"
                            for i in ids), encoding="utf-8")


def test_an_excluded_project_is_never_asked_and_gets_no_scores_or_packages(pg, corpus, fake_model, cohort_file):
    cohort(cohort_file, P1=False)
    c = Corpus(corpus)
    lines = []
    assert not any(c.in_scope(r["unit_id"], None) for r in c.index)
    assert "0 sentence(s) in scope" in c.scope_note() and "left out" in c.scope_note()
    out = funnel.run(pg, corpus, "cra", corpus=c, api_key="k", log=lines.append)
    assert fake_model == [] and db.one(pg, f"SELECT count(*) FROM {db.SCHEMA}.scores")[0] == 0
    assert out["calls"] == 0
    assert second_look._in_scope(c, [r["unit_id"] for r in c.index], None)[0] == []
    assert links.load_packages(corpus) == []
    assert links.package_assets(pg, corpus, c, api_key="k", log=lines.append) == [] and fake_model == []


def test_a_document_shared_with_an_included_project_stays_in_scope(pg, corpus, fake_model, cohort_file):
    cohort(cohort_file, P1=False, P2=True)
    c = Corpus(corpus)
    for r in c.index:
        r["project_ids"] = "P1|P2"
    assert all(c.in_scope(r["unit_id"], None) for r in c.index)
    assert not any(c.in_scope(r["unit_id"], ["P1"]) for r in c.index) is False
    funnel.run(pg, corpus, "cra", corpus=c, api_key="k", log=lambda *_: None)
    assert fake_model and db.one(pg, f"SELECT count(*) FROM {db.SCHEMA}.scores")[0] >= 1
    assert [p["package_id"] for p in links.load_packages(corpus)] == []     # the packages are P1's alone


def test_an_unscoped_run_asks_every_included_sentence_and_publishes(pg, corpus, fake_model, fake_chat):
    from fixtures import run_all
    from wbg_portfolio.publish import decision_tables
    c = run_all(pg, corpus)
    n = db.one(pg, f"SELECT count(*) FROM {db.SCHEMA}.scores WHERE label_set = 'cra' AND kind = 'measure'")[0]
    assert n >= 1
    assert c.scope_note().startswith("scope: 4 sentence(s) in scope") and "0 left out" in c.scope_note()
    from wbg_portfolio.publish import corpus_tables
    from wbg_portfolio.publish import postgres
    with postgres.transaction(pg):
        corpus_tables.load(pg, corpus, log=lambda *_: None)
    decision_tables.publish(pg, corpus, corpus=c, log=lambda *_: None)
    assert db.one(pg, f"SELECT count(*) FROM {db.SCHEMA}.measure_findings")[0] > 0


def test_a_link_step_over_a_scope_with_no_packages_is_a_finished_step_not_a_failed_one(pg, corpus, fake_model, cohort_file):
    cohort(cohort_file, P1=False)
    done = links.package_assets(pg, corpus, Corpus(corpus), api_key="k", log=lambda *_: None)
    assert done is not None and done == []     # Run.did reads None as a failed request
