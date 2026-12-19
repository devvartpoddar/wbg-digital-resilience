"""The asset map (src/wbg_portfolio/decide/asset_map.py): which assets a sentence is about, from its own
scores, the earlier sentences of its paragraph and the second look. Invented scores; no model is called."""
import pytest

from wbg_portfolio.decide import asset_map

from fixtures import pin


def test_the_asset_ask_line_cannot_be_under_the_asset_floor(monkeypatch):
    pin(monkeypatch, **{"asset.ask_high": 0.1})
    with pytest.raises(SystemExit) as e:
        asset_map.asset_ask_high()
    assert "asset.ask_high (0.1) is below asset.floor" in str(e.value)


SETTINGS = {"floor": 0.5, "decay": 0.5, "paragraph_floor": 0.55, "multiple": True}


def test_a_sentence_s_own_assets_at_the_floor_are_listed_best_first():
    got = asset_map.sentence_assets({"fibre": 0.6, "towers": 0.9, "radio": 0.4}, [], SETTINGS)
    assert got == ([("towers", 0.9), ("fibre", 0.6)], "unit")


def test_without_the_multiple_setting_only_the_best_asset_is_kept():
    got = asset_map.sentence_assets({"fibre": 0.6, "towers": 0.9}, [], dict(SETTINGS, multiple=False))
    assert got == ([("towers", 0.9)], "unit")


def test_the_second_look_names_the_assets_when_the_scores_reach_no_floor_and_gives_no_probability():
    assert asset_map.sentence_assets({"fibre": 0.1}, [], SETTINGS, second=["towers", "fibre"]) == \
        ([("towers", None), ("fibre", None)], "second_look")
    assert asset_map.sentence_assets({}, [], dict(SETTINGS, multiple=False), second=["towers", "fibre"]) == \
        ([("towers", None)], "second_look")


def test_earlier_sentences_of_the_paragraph_lend_their_scores_with_decay():
    earlier = [{"towers": 0.8}, {"towers": 0.8}]            # nearest first: 0.5 * 0.8 + 0.25 * 0.8 = 0.6
    assert asset_map.sentence_assets({}, earlier, SETTINGS) == ([("towers", 0.6000000000000001)], "paragraph")
    assert asset_map.sentence_assets({}, earlier[:1], SETTINGS) == ([], "none")           # 0.4 is under 0.55


def test_with_no_decay_a_sentence_that_reaches_no_floor_has_no_asset():
    assert asset_map.sentence_assets({"towers": 0.4}, [{"towers": 0.9}], dict(SETTINGS, decay=0)) == ([], "none")


class _Corpus:
    def __init__(self, index):
        self.index = index


def test_every_indexed_sentence_gets_its_assets_in_reading_order_and_a_paragraph_carries_forward(monkeypatch):
    pin(monkeypatch, **{"asset.floor": 0.5, "asset.decay": 0.5, "asset.paragraph_floor": 0.35, "asset.multiple": "true"})
    corpus = _Corpus([{"unit_id": "u1", "paragraph_id": "p1"}, {"unit_id": "u2", "paragraph_id": "p1"},
                      {"unit_id": "u3", "paragraph_id": "p2"}])
    got = asset_map.unit_assets(corpus, {"u1": {"towers": 0.9}, "u3": {"towers": 0.2}}, second={"u3": ["fibre"]})
    assert got["u1"] == ({"towers": 0.9}, [("towers", 0.9)], "unit")
    assert got["u2"] == ({}, [("towers", 0.45)], "paragraph")                  # 0.5 * 0.9 from the sentence before
    assert got["u3"] == ({"towers": 0.2}, [("fibre", None)], "second_look")    # another paragraph: nothing carried


def test_the_asked_line_is_the_setting_when_it_is_not_under_the_floor(monkeypatch):
    pin(monkeypatch, **{"asset.ask_high": 0.9, "asset.floor": 0.3})
    assert asset_map.asset_ask_high() == 0.9
