"""Join keys shared by several stages (src/wbg_portfolio/shared/join_keys.py). Invented names."""
from wbg_portfolio.shared import join_keys


def test_name_key_ignores_number_case_and_punctuation():
    assert join_keys.name_key("Sub-component 2.1: Data Centre") == join_keys.name_key("data centre")


def test_the_top_level_component_reads_digits_roman_numerals_and_letters():
    assert join_keys.top_component("Component 2.1") == "2"
    assert join_keys.top_component("iii)") == "3"
    assert join_keys.top_component("C1") == "C"
    assert join_keys.top_component("Component ICT") == ""
