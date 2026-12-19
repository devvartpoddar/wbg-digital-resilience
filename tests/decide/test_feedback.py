"""The relevance feedback (src/wbg_portfolio/decide/feedback.py): the Rocchio query, the ranking and the next rows.
Invented vectors."""
import numpy

from wbg_portfolio.decide import feedback

M = numpy.array([[1.0, 0.0], [0.9, 0.1], [0.0, 1.0], [0.1, 0.9]], dtype="float32")


def test_the_query_points_to_the_yes_rows_and_away_from_the_no_rows():
    q = feedback.query(M, [0, 1], [2], 1.0)
    assert abs(numpy.linalg.norm(q) - 1) < 1e-6 and q[0] > 0 > q[1]


def test_there_is_no_query_without_a_yes_row():
    assert feedback.query(M, [], [2], 1.0) is None


def test_rows_are_ranked_best_first_and_the_next_unasked_ones_are_taken():
    q = feedback.query(M, [0], [], 0.0)
    (order, sims), = feedback.ranked(M, [q])
    assert order.tolist()[:2] == [0, 1] and sims[0] > sims[2]
    assert feedback.next_rows(order, lambda i: i != 0, 2) == [1, 3]


def test_the_settings_read_the_panel_and_an_asset_override_where_one_is_written():
    s = feedback.settings()
    assert set(s) == {"batch", "min_yield", "max_rounds", "negative_weight"}
    assert feedback.settings(feedback.ASSET)["batch"] > 0
