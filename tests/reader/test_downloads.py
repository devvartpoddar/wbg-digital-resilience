"""The Excel downloads' rows and notes (reader/downloads.py) on an invented dataset published into the test schema."""
import pytest

from wbg_portfolio.reader import downloads, lists

import demo_seed
from fixtures import query


@pytest.fixture
def demo(pg):
    demo_seed.publish(pg, demo_seed.Demo(seed=3, n_projects=14).build().finish_tables(), log=lambda *_: None)
    pg.commit()
    return query(pg)


def test_downloads_have_fixed_columns_whatever_the_filters(demo):
    for level in downloads.DOWNLOAD_LEVELS:
        full = downloads.download(demo, level, "climate")
        narrow = downloads.download(demo, level, "climate", instrument="policy", region="Africa")
        assert list(full.columns) == list(narrow.columns) and len(narrow) <= len(full)
        if level != "project_flags":
            assert list(full.columns) == downloads.DOWNLOAD_COLUMNS[level]
    flags = downloads.download(demo, "project_flags", "climate")
    climate = lists.families(demo).query("family == 'climate'")["label_set"].tolist()
    assert set(climate) <= set(flags.columns) and len(flags.columns) == 6 + len(climate)
    assert set(flags[climate].stack().unique()) <= {0, 1} and flags[climate].sum().sum() > 0
    proj = downloads.download(demo, "project", "climate")
    acts = downloads.download(demo, "commitment", "climate")
    assert proj["commitments"].sum() == len(acts) and proj["investment"].sum() + proj["policy"].sum() <= len(acts)
    assert len(downloads.download(demo, "project")) == len(flags) == len(lists.projects(demo))
    # sentences counts distinct wordings (the summary's definition); the sentence download lists every copy
    sents = downloads.download(demo, "sentence", "climate")
    wordings = sents.assign(w=sents["sentence"].str.lower().str.split().str.join(" "))
    assert wordings.drop_duplicates(["commitment_id", "w"]).shape[0] == acts["sentences"].sum() <= len(sents)
    only = downloads.download(demo, "project_flags", "climate", measure="cra")
    assert len(only) and (only["cra"] == 1).all() and len(only) < len(flags)
    # a measure filter keeps that measure's commitments only, so no other measure is flagged
    assert (only[[c for c in climate if c != "cra"]] == 0).all().all()
    with pytest.raises(ValueError):
        downloads.download(demo, "nonsense")


def test_the_notes_say_what_each_column_means_and_carry_the_standing_statements(demo):
    for level in downloads.DOWNLOAD_LEVELS:
        df = downloads.download(demo, level, "climate", instrument="policy")
        notes = downloads.download_notes(demo, level, "climate", {"instrument": "policy", "region": None})
        assert list(notes.columns) == ["section", "item", "text"]
        cols = notes[notes["section"] == "Column"]
        assert list(cols["item"]) == list(df.columns) and cols["text"].str.len().gt(10).all()
        assert set(notes[notes["section"] == "Measure"]["item"]) == set(
            lists.families(demo).query("family == 'climate'")["label_set"])
        assert notes[notes["section"] == "Measure"]["text"].str.len().gt(40).all()
        assert notes[notes["section"] == "Filter"][["item", "text"]].values.tolist() == [
            ["family", "climate"], ["instrument", "policy"]]
        assert notes[notes["section"] == "Data date"]["text"].str.match(r"\d{4}-\d{2}-\d{2}").all()
        assert notes[notes["section"] == "Statement"]["text"].tolist() == list(downloads.STATEMENTS)
    assert downloads.download_notes(demo, "commitment")[lambda d: d["section"] == "Filter"]["item"].tolist() == ["none"]
