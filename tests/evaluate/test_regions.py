"""The regions of the sample's units (src/wbg_portfolio/evaluate/regions.py)."""

import pytest

from wbg_portfolio.evaluate import regions
from wbg_portfolio.shared import join_keys


def test_component_numbers_are_compared_at_the_top_level_and_the_link_regions_follow_the_published_level():
    assert join_keys.top_component("Component 2.1: Data") == "2"
    assert join_keys.top_component("2b") == "2"
    assert join_keys.top_component("II. Platforms") == "2"
    assert join_keys.top_component("IV") == "4"
    assert join_keys.top_component("") == ""
    assert regions.link_region("type_and_component", "same") == "2 same type, same component"
    assert regions.link_region("asset", "unknown") == "5 same asset, component unknown"
    assert regions.link_region("asset", "different") == "6 same asset, component differs"


def test_a_link_with_a_missing_component_relation_has_no_region_rather_than_differs():
    for relation in (None, "", "same"):
        with pytest.raises(SystemExit, match="no region"):
            regions.link_region("asset", relation)
    with pytest.raises(SystemExit, match="no region"):
        regions.link_region("surprise", "unknown")


def test_a_bin_includes_its_lower_edge():
    assert regions.measure_region(0.3, None, None, None) == "first0.3-0.5"
    assert regions.asset_band(0.5) == "0.5-0.8"
