"""The populations the sample is drawn from (src/wbg_portfolio/evaluate/populations.py)."""
import pytest

from wbg_portfolio.evaluate import populations


def test_a_missing_package_list_is_an_error_not_an_empty_sample(tmp_path):
    with pytest.raises(SystemExit, match="packages.csv"):
        populations.load_packages(str(tmp_path))
