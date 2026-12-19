"""The strength marker (reader/strength.py)."""
from wbg_portfolio.reader import strength as marker


def test_the_strength_marker_reads_the_published_band():
    levels = marker.strength_levels({"band.low": 0.5, "band.context": 0.8})
    assert marker.strength(0.85, levels)[0] == 3 and marker.strength(0.8, levels)[0] == 3
    assert marker.strength(0.6, levels)[0] == 2 and marker.strength(0.2, levels)[0] == 1
    assert "0.80" in marker.strength(0.9, levels)[1] and marker.strength(None, levels) is None
    moved = marker.strength_levels({"band.low": 0.5, "band.context": 0.9})
    assert marker.strength(0.85, moved)[0] == 2                          # the marker moves with the panel
