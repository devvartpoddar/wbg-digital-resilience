"""How rows get into Postgres (src/wbg_portfolio/publish/postgres.py): typed values, the refusal of
what does not parse, and the schemas a publish may drop tables in."""
import pytest

from wbg_portfolio.publish import postgres, decision_tables
from wbg_portfolio.shared import db


def test_a_value_its_type_cannot_read_is_counted_not_loaded():
    bad = {}
    assert postgres.convert("n", "12", bad, "integer") == 12
    assert postgres.convert("n", "x", bad, "integer") is None
    assert postgres.convert("d", "2026-13", bad, "date") is None
    assert postgres.convert("t", "a|b|", bad, "text[]") == ["a", "b"]
    assert postgres.convert("n", "", bad, "integer") is None
    assert bad == {"n": 1, "d": 1}


def test_unparseable_values_stop_the_load_naming_the_columns():
    postgres.refuse_unparseable("packages", {})
    with pytest.raises(SystemExit, match=r"packages has values.*a: 2.*b: 1"):
        postgres.refuse_unparseable("packages", {"b": 1, "a": 2})


def test_a_decision_table_value_that_does_not_parse_stops_the_publish(pg):
    decision_tables.prepare(pg)
    row = {c: "" for c in decision_tables.QUALITY_COLS}
    row.update(label_set="s", sheet="holdout", question_sha256="q", precision="high")
    with pytest.raises(SystemExit, match="measure_quality has values.*precision"):
        decision_tables.replace_quality(pg, [row], {"holdout"}, "test")


def test_a_row_loads_typed_and_is_recorded(pg):
    decision_tables.prepare(pg)
    n, bad = postgres.load_rows(pg, "flags", ["flag_id", "version"], [{"flag_id": "a", "version": "1"}], "sha")
    assert (n, bad) == (1, {})
    assert postgres.last_sha(pg, "flags") == "sha"


@pytest.mark.parametrize("name", ["public", "information_schema", "pg_catalog"])
def test_a_system_schema_is_refused(pg, monkeypatch, name):
    monkeypatch.setattr(db, "SCHEMA", name)
    with pytest.raises(SystemExit, match="system schema"):
        postgres.refuse_foreign_schema(pg)
    with pytest.raises(SystemExit, match="system schema"):
        decision_tables.prepare(pg)


def test_a_schema_with_tables_that_are_not_the_pipelines_is_refused_and_nothing_is_dropped(pg):
    pg.execute(f"CREATE TABLE {db.SCHEMA}.customers (id integer)")
    pg.execute(f"CREATE TABLE {db.SCHEMA}.flags (id integer)")
    with pytest.raises(SystemExit, match="none of this pipeline's own"):
        decision_tables.prepare(pg)
    with pytest.raises(SystemExit, match="none of this pipeline's own"):
        postgres.create_table(pg, "flags", ["flag_id"])
    assert db.exists(pg, f"{db.SCHEMA}.customers") and db.exists(pg, f"{db.SCHEMA}.flags")


def test_a_new_or_empty_schema_and_one_with_the_pipelines_marker_are_ours(pg):
    postgres.refuse_foreign_schema(pg)
    decision_tables.prepare(pg)
    postgres.refuse_foreign_schema(pg)
    assert db.exists(pg, postgres.loads())


def test_a_lock_that_cannot_be_had_stops_with_who_holds_it(pg, monkeypatch, capsys):
    import psycopg
    from wbg_portfolio.shared import control_panel
    monkeypatch.setattr(control_panel, "require", lambda key: "100ms" if key == "publish.lock_timeout" else None)
    decision_tables.prepare(pg)
    pg.commit()
    other = psycopg.connect(db.DSN)
    try:
        other.execute(f"LOCK TABLE {postgres.loads()} IN ACCESS EXCLUSIVE MODE")
        with pytest.raises(SystemExit):
            with postgres.transaction(pg):
                pg.execute(f"LOCK TABLE {postgres.loads()} IN ACCESS EXCLUSIVE MODE")
    finally:
        other.rollback()
        other.close()
    assert "no lock within 100ms" in capsys.readouterr().out
