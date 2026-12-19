"""What the published copy looks like (src/wbg_portfolio/publish/schema.py): names, types, and a comment only
for a column the table has."""
from wbg_portfolio.publish import schema as S, decision_tables


def test_names_and_types_follow_the_rules():
    assert S.rename("measure_findings", "sent") == "was_sent_to_model"
    assert S.rename("labels", "name") == "label_name"
    assert S.col_type("estimated_amount_usd") == "numeric"
    assert S.col_type("project_ids") == "text[]"
    assert S.col_type("planned_date") == "date" and S.col_type("fetched_at") == "timestamptz"
    assert S.col_type("anything_else") == "text"


def test_every_commented_column_of_a_decision_table_exists_in_it():
    """A comment for a column the table does not have is never applied and goes stale unseen."""
    for table, cols in decision_tables.DECISION_TABLES.items():
        have = {S.rename(table, c) for c in cols}
        assert set(S.TABLES[table]["columns"]) <= have, (table, sorted(set(S.TABLES[table]["columns"]) - have))


def test_a_key_names_columns_the_table_has():
    for table, cols in decision_tables.DECISION_TABLES.items():
        if S.TABLES[table]["key"]:
            assert set(S.TABLES[table]["key"]) <= {S.rename(table, c) for c in cols}, table


def test_no_table_declares_a_foreign_key_nothing_applies():
    assert all(set(spec) == {"key", "comment", "columns"} for spec in S.TABLES.values())
