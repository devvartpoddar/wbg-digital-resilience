"""A sentence that passes the measure rule but is not digital is never counted as kept: not in
measure_findings.is_committed, not in a commitment (commitment_members) or a link, not in the views that
hold kept sentences, not in the readers (commitments, sentences, commitment_detail,
commitment_sentences_detail, packages_detail, families, measures, about) or the downloads (sentence,
commitment, project, package), and not in the evaluation sampler (the invented dataset of
tests/demo_seed.py, published with the real views)."""
import pytest

from wbg_portfolio.reader import about
from wbg_portfolio.reader import downloads
from wbg_portfolio.reader import lists
from wbg_portfolio.shared import db
from wbg_portfolio.evaluate import sample

import demo_seed
from fixtures import query


@pytest.fixture
def demo(pg):
    demo_seed.publish(pg, demo_seed.Demo(seed=5, n_projects=12).build().finish_tables(), log=lambda *_: None)
    pg.commit()
    return pg


def test_a_not_digital_sentence_is_never_kept_anywhere(demo):
    pg, q = demo, query(demo)
    S = db.SCHEMA
    nd = set(db.rows(pg, f"SELECT label_set, unit_id FROM {S}.measure_findings "
                         f"WHERE passes_measure_rule AND NOT is_digital"))
    assert nd, "the demo has sentences that pass the rule and are not digital"
    units = {u for _, u in nd}
    # the table: is_committed means kept
    assert db.one(pg, f"SELECT count(*) FROM {S}.measure_findings WHERE is_committed AND NOT is_digital")[0] == 0
    assert db.one(pg, f"SELECT count(*) FROM {S}.measure_findings WHERE is_committed AND NOT passes_measure_rule")[0] == 0
    assert {(m, u) for m, u in db.rows(pg, f"SELECT label_set, unit_id FROM {S}.not_digital_findings")} == nd
    # every table and view that holds kept sentences
    for rel in ("commitment_members", "commitment_units", "commitment_package_links",
                "commitment_sentences"):
        got = {u for (u,) in db.rows(pg, f"SELECT DISTINCT unit_id FROM {S}.{rel}")}
        assert not got & units, rel
    kept_mf = {u for (u,) in db.rows(pg, f"SELECT unit_id FROM {S}.measure_findings_in_context WHERE is_committed")}
    assert not kept_mf & units
    overlap = {u for (u,) in db.rows(pg, f"SELECT unit_id FROM {S}.unit_wording_overlap")}
    assert not overlap & units
    # the reader and the downloads
    sents = lists.commitment_sentences_detail(q, None)
    assert len(sents) and not set(sents["unit_id"]) & units
    assert not set(downloads.download(q, "sentence")["sentence_id"]) & units
    c = lists.commitments(q)
    assert not set(lists.sentences(q, c["commitment_id"])["unit_id"]) & units
    # every reader and download of commitments and packages holds only commitments made of kept sentences
    d = lists.commitment_detail(q)
    assert set(d["commitment_id"]) == set(c["commitment_id"])
    assert set(downloads.download(q, "commitment")["commitment_id"]) == set(d["commitment_id"])
    assert downloads.download(q, "project")["commitments"].sum() == len(d)
    assert lists.families(q).drop_duplicates("label_set")["measure_commitments"].sum() == len(d)
    pk = lists.packages_detail(q)
    served = {x for ids in pk["commitment_ids"] for x in ids.split("; ") if x}
    assert served and served <= set(d["commitment_id"])
    assert set(downloads.download(q, "package")["package_id"]) == set(pk["package_id"])
    linked = {u for (u,) in db.rows(pg, f"SELECT DISTINCT unit_id FROM {S}.commitment_package_links")}
    assert not linked & units
    measures = lists.measures(q).set_index("label_set")["commitments"]
    assert measures.sum() == len(c)
    at = about.about(q)["measures"]
    # the About page's funnel: the step before the digital rule is the measure rule alone, and kept is
    # what is also digital, so the digital drop shows
    assert at["at_threshold"] == db.one(pg, f"SELECT count(DISTINCT unit_id) FROM {S}.measure_findings "
                                            f"WHERE passes_measure_rule")[0]
    assert at["kept"] < at["at_threshold"]
    # the evaluation sampler: kept is committed and digital, and the not-digital pairs are never kept
    mf = db.rows(pg, f"SELECT label_set, label_id, unit_id, project_ids, score_first, score_context, second_grade, "
                     f"digital_p, is_committed, is_digital, component_number FROM {S}.measure_findings")
    ua = db.rows(pg, f"SELECT unit_id, asset_rank, asset_id, subtype_id, asset_level, own_best_probability, "
                     f"second_look_asset_id, project_ids FROM {S}.unit_assets ORDER BY unit_id, asset_rank")
    m = {(x[0], x[2]): bool(x[8] and x[9]) for x in mf}                  # label_set, unit_id: committed and digital
    assert all(not m[k] for k in nd)
    assert not {x["unit_id"] for x in sample.asset_units(mf, ua, {})} & units
