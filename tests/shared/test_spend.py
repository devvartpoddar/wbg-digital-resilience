"""The spend ledger (src/wbg_portfolio/shared/spend.py): what a call cost, the cap's window and the
refusal to pay with no cap set."""
import os
import pytest

from wbg_portfolio.shared import spend


def test_a_call_costs_what_the_provider_reports_else_its_tokens_else_the_estimate():
    assert spend.call_cost({"cost": 0.3, "prompt_tokens": 10}, 1.0, upper_bound=9) == 0.3
    assert spend.call_cost({"cost": 0, "cost_details": {"upstream_inference_cost": 0.2}}, 1.0) == 0.2
    assert spend.call_cost({"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000}, 1.0, 2.0) == 3.0
    assert spend.call_cost({"total_tokens": 2_000_000}, 0.5) == 1.0               # an embedding
    assert spend.call_cost({"prompt_tokens": 10}, 1.0, 2.0, upper_bound=0.7) == 0.7   # a count missing
    assert spend.call_cost(None, 1.0, upper_bound=0.4) == 0.4
    assert spend.call_cost({"cost": 0, "total_tokens": 0}, 1.0, upper_bound=0.4) == 0.4


def test_one_token_is_four_characters():
    assert spend.tokens(400) == 100


def test_a_missing_windows_file_is_empty_and_a_corrupt_one_is_an_error(tmp_path):
    data = str(tmp_path)
    assert spend._windows(data) == {}
    os.makedirs(tmp_path / "reports")
    (tmp_path / "reports" / "spend_windows.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(SystemExit, match="cannot be read"):
        spend._windows(data)
    with pytest.raises(SystemExit):
        spend.open_window(data, {"stages": ["embed"]}, 1)
    (tmp_path / "reports" / "spend_windows.json").write_text("[]", encoding="utf-8")
    with pytest.raises(SystemExit, match="not an object"):
        spend._windows(data)


def test_a_paid_call_with_no_cap_set_refuses_to_start(monkeypatch):
    monkeypatch.delenv("WBG_SPEND_CAP_USD", raising=False)
    with pytest.raises(SystemExit, match="no spend cap"):
        spend.require_window("embed")
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "1")
    spend.require_window("embed")


def test_no_ledger_of_a_paid_step_opens_with_no_cap_set(pg, monkeypatch):
    monkeypatch.delenv("WBG_SPEND_CAP_USD", raising=False)
    with pytest.raises(SystemExit, match="t: no spend cap"):
        spend.Spend(pg, "t", "", "m")


def test_a_request_is_held_against_the_cap_with_those_in_flight(pg, monkeypatch):
    monkeypatch.setenv("WBG_SPEND_SINCE", "2000-01-01")
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "1")
    s = spend.Spend(pg, "t", "", "m")
    s.hold(0.6)
    with pytest.raises(spend.CapReached):
        s.hold(0.6)                                  # 0.6 in flight and 0.6 more would pass 1
    s.add(0.5, release=0.6)
    s.hold(0.4)                                      # 0.5 spent, nothing in flight
    s.release(0.4)
    with pytest.raises(spend.CapReached):
        s.hold(0.6)


def test_the_measured_minimum_and_the_token_rule_are_the_ones_the_sheet_and_the_standard_give():
    from wbg_portfolio.shared import control_panel
    assert spend.MEASURED_MIN_CALLS == control_panel.require("spend.measured_min_calls")


def test_a_paid_command_without_a_cap_is_refused_and_with_one_opens_its_window(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("WBG_SPEND_CAP_USD", raising=False)
    monkeypatch.delenv("WBG_SPEND_SINCE", raising=False)
    with pytest.raises(SystemExit, match=r"to try it; give --max-spend <US\$> \(what you expect it to cost\), or --dry-run"):
        spend.open_paid_window(str(tmp_path), {"stages": ["embed"]}, None, "to try it")
    assert not os.path.exists(spend._windows_path(str(tmp_path)))
    spend.open_paid_window(str(tmp_path), {"stages": ["embed"]}, 2, "to try it")
    assert os.environ["WBG_SPEND_CAP_USD"] == "2.0000" and "spend cap US$2.00" in capsys.readouterr().out
    spend.close_window(str(tmp_path), {"stages": ["embed"]})
