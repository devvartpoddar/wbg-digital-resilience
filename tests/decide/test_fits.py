"""What the evaluation fitted and the stages read (src/wbg_portfolio/decide/fits.py): rows keyed on the exact
question they were fitted for, in the scratch store. Invented specs."""
from wbg_portfolio.decide import fits
from wbg_portfolio.shared import db


def _spec(sha, **kw):
    return {"question_sha": sha, **kw}


def test_a_fit_is_read_back_only_while_the_question_it_was_fitted_for_is_unchanged(pg):
    fits.write(pg, "layer", "cra", {"a": _spec("q1", w=1), "b": _spec("q2", w=2)})
    assert fits.read(pg, "layer", "cra", {"a": "q1", "b": "q2"}) == {"a": _spec("q1", w=1), "b": _spec("q2", w=2)}
    assert fits.read(pg, "layer", "cra", {"a": "q1", "b": "changed"}) == {"a": _spec("q1", w=1)}
    assert fits.read(pg, "layer", "other", {"a": "q1"}) == {} and fits.read(pg, "gate", "cra", {"a": "q1"}) == {}


def test_nothing_is_read_before_any_fit_was_stored(pg):
    pg.execute(f"DROP TABLE IF EXISTS {db.STORE}.fits")
    assert fits.read(pg, "layer", "cra", {"a": "q1"}) == {}


def test_writing_a_kind_again_replaces_its_rows_and_none_fitted_removes_them(pg):
    fits.write(pg, "layer", "cra", {"a": _spec("q1"), "b": _spec("q1")})
    fits.write(pg, "layer", "cra", {"a": _spec("q1", w=9)})
    assert fits.read(pg, "layer", "cra", {"a": "q1", "b": "q1"}) == {"a": _spec("q1", w=9)}
    fits.write(pg, "layer", "cra", {})
    assert fits.read(pg, "layer", "cra", {"a": "q1"}) == {}


def test_writing_some_labels_leaves_the_other_labels_of_the_kind_alone(pg):
    fits.write(pg, "layer", "cra", {"a": _spec("q1"), "t": _spec("q1")})
    fits.write(pg, "layer", "cra", {"t": _spec("q1", w=3)}, label_ids=["t"])      # the types' pass
    assert fits.read(pg, "layer", "cra", {"a": "q1", "t": "q1"}) == {"a": _spec("q1"), "t": _spec("q1", w=3)}
    fits.write(pg, "layer", "cra", {}, label_ids=["t"])
    assert fits.read(pg, "layer", "cra", {"a": "q1", "t": "q1"}) == {"a": _spec("q1")}


def test_a_gate_is_used_only_for_the_search_run_whose_cosines_it_read(pg):
    fits.write(pg, "gate", "cra", {"a": _spec("q1", gate=0.42, search_run="r1"),
                                   "b": _spec("q1", gate=0.55, search_run="r0")})
    got = fits.gates(pg, "cra", {"a": "q1", "b": "q1", "c": "q1"}, "r1", 0.3)
    assert got == {"a": 0.42, "b": 0.3, "c": 0.3}
