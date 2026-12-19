"""The graders' truth rules and questions (src/wbg_portfolio/evaluate/graders.py). Everything here is invented; no model is called."""
import pytest

from wbg_portfolio.decide import chat
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.evaluate import graders as G


def test_the_truth_rules():
    t = G.truth("measure", {"a": {"grade": 3, "digital": 3, "general_aim": "no"},
                            "b": {"grade": 2, "digital": 2, "general_aim": "no"},
                            "c": {"grade": 0, "digital": 0, "general_aim": "yes"}})
    assert t["lenient"] and not t["strict"] and t["digital"] and not t["general_aim"] and not t["unanimous"]
    t = G.truth("measure", {"a": {"grade": 3, "digital": 1, "general_aim": "no"},
                            "b": {"grade": 3, "digital": 3, "general_aim": "no"}})
    assert t["lenient"] and t["strict"] and not t["digital"]             # one grader in two reads it digital
    t = G.truth("measure", {"a": {"grade": 3}, "b": {"grade": 3}})       # the second request not answered yet
    assert t["strict"] and t["digital"] is None and t["general_aim"] is None   # no truth, never "not digital"
    t = G.truth("measure", {"a": {"grade": 3, "digital": 0, "general_aim": "no"}, "b": {"grade": 3},
                            "c": {"grade": 2}})                               # one grader answered it: no truth
    assert t["digital"] is None and t["general_aim"] is None
    assert G.truth("measure", {"a": {"grade": 3, "digital": 0, "general_aim": "no"}}) is None
    t = G.truth("link", {"a": {"verdict": "yes"}, "b": {"verdict": "yes"}, "c": {"verdict": "unsure"}})
    assert t["lenient"] and not t["strict"]
    t = G.truth("link", {"a": {"verdict": "yes"}, "b": {"verdict": "yes"}, "c": {"verdict": "yes"}})
    assert t["strict"] and t["unanimous"]
    t = G.truth("asset", {"a": {"asset": "fiber", "type": "backbone", "second_asset": "towers", "second_type": "mast"},
                          "b": {"asset": "fiber", "type": "backbone", "second_asset": "towers", "second_type": "none"},
                          "c": {"asset": "none", "type": "none", "second_asset": "none", "second_type": "none"}})
    assert t["asset"] == "fiber" and t["type"] == "backbone" and not t["split"] and t["assets"] == ["fiber", "towers"]
    t = G.truth("asset", {"a": {"asset": "fiber", "type": "x"}, "b": {"asset": "towers", "type": "y"}})
    assert t["split"]
    t = G.truth("types", {"a": {"types": ["site"]}, "b": {"types": ["site", "route"]}, "c": {"types": []}})
    assert t["lenient"] == ["site"] and t["strict"] == []


def test_a_fields_reply_is_read_strictly():
    spec = [["grade", {"max": 3}], ["digital", {"options": ["yes", "no"]}], ["types", {"options": ["a", "b"], "many": True}]]
    q = {"reply": {"form": "fields", "fields": spec}}
    got = chat.parse('{"grade": 2, "digital": "Yes", "types": ["b", "none"]}', q["reply"])
    assert got["grade"] == 2 and got["fields"] == {"grade": 2, "digital": "yes", "types": ["b"]}
    for bad in ('{"grade": 4, "digital": "yes", "types": []}', '{"grade": 2, "types": []}',
                '{"grade": 2, "digital": "maybe", "types": []}', '{"grade": 2, "digital": "no", "types": ["c"]}'):
        with pytest.raises(ValueError):
            chat.parse(bad, q["reply"])


def test_the_measure_grade_is_asked_alone_in_the_rulers_words_and_the_rest_in_a_second_request():
    lab, scale = Q.load("cra")[0][0], Q.load("cra")[1]
    one = Q.grader_measure_question(lab, scale)
    assert one["template"].endswith('Reply with JSON only: {{"grade": 0-3}}') and "digital" not in one["template"]
    assert [f for f, _ in one["reply"]["fields"]] == ["grade"] and one["system"] == Q.GRADER_SYSTEM
    two = Q.grader_measure_extra_question()
    assert "How far is the marked sentence about a digital technology?" in two["template"]
    assert "0: Not at all." in two["template"] and "3: It is what the sentence is about." in two["template"]
    assert [f for f, _ in two["reply"]["fields"]] == ["digital", "general_aim"]
    a = Q.grader_asset_question(*Q.asset_catalogue())
    assert [f for f, _ in a["reply"]["fields"]] == ["asset", "type", "second_asset", "second_type"]
    assert "Pick a second only if the sentence itself names two." in a["template"]


def test_the_grader_truth_counts_the_grades_the_panel_counts(monkeypatch):
    from wbg_portfolio.shared import control_panel
    by = {"a": {"grade": 1}, "b": {"grade": 1}, "c": {"grade": 0}}
    assert not G.truth("measure", by)["lenient"]
    real = control_panel.require
    monkeypatch.setattr(control_panel, "require", lambda k: "1|2|3" if k == "read.grades" else real(k))
    assert G.truth("measure", by)["lenient"]


def test_only_a_measure_missing_from_the_label_files_is_left_out_any_other_load_failure_stops(monkeypatch):
    assert G._Questions()("measure", "no_such_measure_in_any_label_file") is None
    assert G._Questions()("measure", "cra") is not None

    def broken(name):
        raise SystemExit("cra_scale.csv is broken")
    monkeypatch.setattr(Q, "load", broken)
    with pytest.raises(SystemExit, match="broken"):
        G._Questions()("measure", "cra")


def test_a_person_file_that_is_not_there_stops_instead_of_grading_nothing(tmp_path):
    with pytest.raises(SystemExit, match="does not exist"):
        G.read_agreement_sheet(None, str(tmp_path), 1, str(tmp_path / "mistyped.csv"))
