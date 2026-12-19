"""The vocabulary the procurement cleaning and its defect checks share."""
from wbg_portfolio.prepare import spacing


def test_the_procurement_vocabulary_counts_every_description_of_every_raw_table():
    packages = [{"description": "Supply of fibre cable"}]
    notices = [{"description": "Supply of fibre cable"}, {"description": ""}]
    awards = [{"description": "Cable laying works"}]
    vocab, names = spacing.procurement_vocab([packages, notices, awards])
    assert vocab["cable"] == 2 and vocab["laying"] == 1
    assert names is None


def test_stops_when_the_cleaned_appraisal_text_is_missing(tmp_path):
    import pytest
    with pytest.raises(SystemExit, match="appraisal text"):
        spacing.corpus_vocab(["Supply of cable"], str(tmp_path))
