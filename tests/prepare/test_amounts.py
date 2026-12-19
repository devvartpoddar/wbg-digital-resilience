"""How an amount's figure is read (src/wbg_portfolio/prepare/amounts.py): which separator is a
thousands mark and which a decimal point."""
import pytest

from wbg_portfolio.prepare import amounts


@pytest.mark.parametrize("figure,scale,value", [
    ("1.500", "", 1500.0),             # a dot before exactly three digits: thousands
    ("12.500", "", 12500.0),
    ("1.500.000", "", 1500000.0),
    ("1.500,00", "", 1500.0),          # a decimal comma after dotted groups
    ("1,500.00", "", 1500.0),
    ("1,500", "", 1500.0),
    ("1.5", "", 1.5),
    ("12.50", "", 12.5),
    ("1,5", "", 1.5),
    ("0.500", "", 0.5),                # a leading zero is a decimal, not a thousands group
    ("1.500", "million", 1500000.0),   # with a scale word the dot stays a decimal point
    ("1.5", "million", 1500000.0),
])
def test_figure_separators(figure, scale, value):
    assert amounts.money_value(figure, scale) == value


def test_a_dotted_thousand_in_a_description_is_not_cut_to_cents():
    assert amounts.extract_amount_and_date("Supply of servers US$ 1.500")[0] == "1500.00"
    assert amounts.extract_amount_and_date("Supply of servers US$ 12.500")[0] == "12500.00"
