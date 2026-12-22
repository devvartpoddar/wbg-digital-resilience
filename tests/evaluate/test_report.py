"""The tuning report (src/wbg_portfolio/evaluate/report.py): the lines of each section and the figures it
leaves in the holdout dict. Invented: no graded pairs, or a swept column."""
from wbg_portfolio.evaluate import report


def _none(kind, part):
    return []


def test_a_rule_is_described_by_its_four_settings():
    assert report.describe({"low": 0.5, "context": 0.65, "second_grade": 1, "digital": 0.4}) == \
        "low 0.5, mean(first, context) 0.65, grade 1, digital 0.4"


def test_a_figure_prints_with_two_decimals_its_range_when_it_has_one_and_a_dash_when_it_has_none():
    assert report._p(0.5) == "0.50" and report._p(None) == "-" and report._p(float("nan")) == "-"
    assert report._p(0.5, (0.4, 0.61)) == "0.50 (0.40-0.61)"
    assert report._p(0.5, (float("nan"), 0.6)) == "0.50"


def test_a_sweep_table_has_a_row_a_threshold_and_a_column_a_figure():
    pts = [({"t": 0.5}, {"a": 0.9, "b": None}), ({"t": 0.75}, {"a": 0.8, "b": 0.1})]
    assert report._sweep_table("floor.x", pts, ("a", "b"), 12, ("precision", "coverage")) == [
        "Sweep of floor.x on the tuning set (12 graded items):", "", "| floor.x | precision | coverage |", "|---|---|---|",
        "| 0.5 | 0.90 | - |", "| 0.75 | 0.80 | 0.10 |", ""]


def test_a_section_with_nothing_graded_holds_its_heading_and_leaves_the_holdout_figures_empty():
    holdout = {}
    cur = {"types": 0.5, "asset": 0.5, "asset_multiple": True}
    assert report.types_section(_none, cur, None, holdout) == ["## Types (floor.types)", ""]
    assert report.assets_section(_none, cur, None, holdout) == ["## Sentence assets (asset.floor)", ""]
    assert holdout == {}


def test_the_measure_section_says_how_many_pairs_were_graded_on_each_side():
    lines = report.measure_section(_none, {}, None, {}, 1, lambda line: None)
    assert lines == ["## Measures: the band rule and the digital rule", "", "Graded pairs: 0 tuning, 0 holdout.", ""]


def test_the_shares_beside_the_figures_say_how_many_graded_items_they_rest_on():
    def row(unspec, truth_type):
        return {"project": "P1", "weight": 2.0, "truth": {"split": False, "type": truth_type, "asset": "towers"},
                "unspecified": unspec, "assets": ["towers"], "level": "unit", "second_look_assets": [],
                "own_scores": {"towers": 0.9}}
    rows = [row(True, "unspecified"), row(False, "mast"), row(False, "mast")]
    split = lambda kind, s: rows if kind == "asset" else []
    cur = {"asset": 0.5, "asset_multiple": True}
    holdout = {}
    text = "\n".join(report.assets_section(split, cur, None, holdout))
    assert "Sweep of asset.floor on the tuning set (3 graded items):" in text
    assert "(3 graded; graders: 0.50 of 3)" not in text            # the graders' share is a weighted ratio of the 3: 1 of 3 unspecified
    assert "(3 graded; graders: 0.33 of 3)" in text

