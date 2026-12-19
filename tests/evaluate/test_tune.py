"""The tuning run (src/wbg_portfolio/evaluate/tune.py). Everything here is invented."""
import json
import math
from collections import Counter

import pytest

from wbg_portfolio.evaluate import tune


def test_an_undefined_number_is_written_as_null_never_as_the_invalid_token_nan():
    assert tune._without_nan({"a": [float("nan"), (1.0, float("nan"))], "b": 2.0}) == {"a": [None, [1.0, None]], "b": 2.0}
    assert not math.isnan(json.loads(json.dumps(tune._without_nan({"x": float("nan")}), allow_nan=False)).get("x") or 0)


def _holdout_rows():
    return [{"set": "holdout", "label_set": "cra", "score_first": 0.95, "score_context": 0.9, "second_grade": 3,
             "digital_p": 0.9, "weight": 1.0, "project": "P", "truth": {"lenient": True, "strict": True, "digital": True}}]


def test_a_partly_graded_seed_does_not_replace_the_rows_the_app_quotes_unless_asked(tmp_path, monkeypatch):
    saved = []
    monkeypatch.setattr(tune, "load", lambda *a: ({"measure": _holdout_rows()}, Counter(measure=2), 0))
    monkeypatch.setattr(tune, "write_quality", lambda conn, rows: saved.append(rows))
    with pytest.raises(SystemExit, match="no truth yet"):
        tune.tune(None, str(tmp_path), 1, log=lambda *_: None)
    assert saved == [] and (tmp_path / "reports" / "evaluation_s1.md").exists()     # the report is still written
    tune.tune(None, str(tmp_path), 1, log=lambda *_: None, replace_partly_graded=True)
    assert len(saved) == 1


def test_a_fully_graded_seed_replaces_the_rows(tmp_path, monkeypatch):
    saved = []
    monkeypatch.setattr(tune, "load", lambda *a: ({"measure": _holdout_rows()}, Counter(), 0))
    monkeypatch.setattr(tune, "write_quality", lambda conn, rows: saved.append(rows))
    tune.tune(None, str(tmp_path), 1, log=lambda *_: None)
    assert len(saved) == 1
    json.loads((tmp_path / "reports" / "holdout_s1.json").read_text())          # valid JSON
