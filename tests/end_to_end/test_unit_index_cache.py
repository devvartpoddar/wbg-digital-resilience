"""The search-unit index is cached on disk per state of its inputs (src/wbg_portfolio/search/units.py).
Invented data only."""
import csv
import time


def test_the_unit_index_is_computed_once_per_state_of_its_inputs(tmp_path, monkeypatch):
    from wbg_portfolio.search import units
    data = tmp_path / "data"
    (data / "appraisal" / "text").mkdir(parents=True)
    text = "The project will finance ten towers. A hazard assessment will be made."
    (data / "appraisal" / "text" / "D.txt").write_text(text)
    from wbg_portfolio.prepare.paragraphs import PARA_COLS
    with open(data / "appraisal" / "paragraphs.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=PARA_COLS)
        w.writeheader()
        w.writerow({c: "" for c in PARA_COLS} | {
            "paragraph_id": "D:p00001", "doc_id": "D", "project_ids": "P1", "block": "narrative",
            "for_model": "true", "char_start": 0, "char_end": len(text),
            "section_title": "Components", "n_tokens": 12, "text_sha256": "x"})
    with open(data / "appraisal" / "sentences.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["sentence_id", "paragraph_id", "doc_id", "char_start",
                                           "char_end", "n_tokens", "text_sha256"])
        w.writeheader()
        w.writerow({"sentence_id": "D:p00001:s001", "paragraph_id": "D:p00001", "doc_id": "D",
                    "char_start": 0, "char_end": 36, "n_tokens": 6, "text_sha256": "a"})
    (data / "appraisal" / "components.csv").write_text("doc_id,source,number,name_key\n")
    calls = []
    real = units._search_units
    monkeypatch.setattr(units, "_search_units", lambda d: calls.append(d) or real(d))
    a = units.search_units(str(data))
    b = units.search_units(str(data))
    assert a == b and len(calls) == 1
    cached = list((data / "appraisal" / "cache").glob("search_units-*.json"))
    assert len(cached) == 1
    # A changed sentences table is a new key, computed again.
    time.sleep(0.01)
    with open(data / "appraisal" / "sentences.csv", "a", newline="") as fh:
        fh.write("D:p00001:s002,D:p00001,D,37,70,6,b\n")
    c = units.search_units(str(data))
    assert len(calls) == 2 and len(c) == len(a) + 1
