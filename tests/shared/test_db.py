"""$WBG_STORE: a run can write its scores into one schema and read its stored
answers from another (src/wbg_portfolio/shared/db.py)."""
import os
import subprocess
import sys


SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "src")


def _names(**env):
    base = {k: v for k, v in os.environ.items() if k not in ("WBG_SCHEMA", "WBG_STORE")}
    out = subprocess.run([sys.executable, "-c", "from wbg_portfolio.shared import db; print(db.SCHEMA, db.STORE)"],
                         env={**base, "PYTHONPATH": SRC, **env}, capture_output=True, text=True, check=True)
    return out.stdout.split()


def test_the_store_is_derived_from_the_schema_unless_named():
    assert _names() == ["wbg", "wbg_store"]
    assert _names(WBG_SCHEMA="wbg_v2") == ["wbg_v2", "wbg_v2_store"]
    assert _names(WBG_SCHEMA="wbg_v2", WBG_STORE="wbg_store") == ["wbg_v2", "wbg_store"]


def test_the_presentation_schema_cannot_be_a_store():
    """A publish drops tables in WBG_SCHEMA; set to the store's own name it would drop the paid answers."""
    import pytest
    from wbg_portfolio.shared import db
    with pytest.raises(SystemExit, match="names a store"):
        db.refuse_store_as_schema("wbg_store", "wbg_store")
    with pytest.raises(SystemExit, match="names a store"):
        db.refuse_store_as_schema("wbg_store", "wbg_store_store")
    db.refuse_store_as_schema("wbg_v2", "wbg_store")
    with pytest.raises(SystemExit, match="names a store"):
        db.refuse_store_as_schema("WBG_STORE", "wbg_store")      # Postgres folds the name
    with pytest.raises(SystemExit, match="names a store"):
        db.refuse_store_as_schema("Wbg_V2", "WBG_V2")
    with pytest.raises(SystemExit, match="names a store"):
        db.refuse_store_as_schema("wbg_v2", "wbg")               # the store takes the presentation name
    for env in ({"WBG_SCHEMA": "wbg_store"}, {"WBG_SCHEMA": "wbg_v2", "WBG_STORE": "wbg_v2"}):
        base = {k: v for k, v in os.environ.items() if k not in ("WBG_SCHEMA", "WBG_STORE")}
        out = subprocess.run([sys.executable, "-c", "from wbg_portfolio.shared import db"],
                             env={**base, "PYTHONPATH": SRC, **env}, capture_output=True, text=True)
        assert out.returncode != 0 and "names a store" in out.stderr
