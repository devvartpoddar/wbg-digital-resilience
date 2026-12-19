"""A corpus value its column's type cannot read stops the load: loaded, it would be NULL, and a NULL
date or amount reads as "not given" on every page."""
import os

import pytest

from wbg_portfolio.publish import corpus_tables


def test_an_unparseable_value_stops_the_load(pg, tmp_path):
    data = tmp_path / "data"
    os.makedirs(data / "procurement")
    (data / "procurement" / "packages.csv").write_text(
        "package_id,project_id,planned_date,estimated_amount\nP1-1,P1,soon,10\nP1-2,P1,2026-01-01,lots\n")
    with pytest.raises(SystemExit, match=r"packages has values that do not parse.*estimated_amount.*planned_date"):
        corpus_tables.load(pg, str(data), log=lambda *_: None)


def test_parseable_values_pass():
    corpus_tables.refuse_unparseable("packages", {})
