"""Search units (src/wbg_portfolio/search/units.py) on an invented store.

template_scores against a plain count: a unit's share is the part of its word runs that
enough other projects print."""
import csv
import os
import random

import pytest

from wbg_portfolio.search import units
from wbg_portfolio.prepare.paragraphs import PARA_COLS, SENT_COLS


def _write(path, cols, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})


def test_units_are_model_sentences_and_whole_footnotes_with_their_context(tmp_path):
    data = str(tmp_path)
    ap = os.path.join(data, "appraisal")
    _write(os.path.join(ap, "paragraphs.csv"), PARA_COLS, [
        {"paragraph_id": "D:p00001", "doc_id": "D", "project_ids": "P1", "block": "narrative",
         "for_model": "true", "component_number": "2", "char_start": 0, "char_end": 40},
        {"paragraph_id": "D:p00002", "doc_id": "D", "project_ids": "P1", "block": "footnote",
         "for_model": "true", "char_start": 41, "char_end": 60, "n_tokens": 3,
         "text_sha256": "f"},
        {"paragraph_id": "D:p00003", "doc_id": "D", "project_ids": "P1", "block": "table",
         "for_model": "false", "char_start": 61, "char_end": 70}])
    _write(os.path.join(ap, "sentences.csv"), SENT_COLS, [
        {"sentence_id": "D:p00001:s001", "paragraph_id": "D:p00001", "doc_id": "D",
         "char_start": 0, "char_end": 20, "n_tokens": 4, "text_sha256": "a"},
        {"sentence_id": "D:p00003:s001", "paragraph_id": "D:p00003", "doc_id": "D",
         "char_start": 61, "char_end": 70, "n_tokens": 2, "text_sha256": "b"}])
    _write(os.path.join(ap, "components.csv"), ["doc_id", "source", "level", "number",
                                                "name_key"], [
        {"doc_id": "D", "source": "heading", "level": "component", "number": "2",
         "name_key": "masts"},
        {"doc_id": "D", "source": "datasheet", "level": "component", "number": "",
         "name_key": "unallocated"}])
    os.makedirs(os.path.join(ap, "text"))
    with open(os.path.join(ap, "text", "D.txt"), "w") as fh:
        fh.write("x" * 80)
    got = units.search_units(data)
    assert [(u["unit_id"], u["kind"], u["component_key"]) for u in got] == [
        ("D:p00001:s001", "sentence", "masts"),
        # A footnote is one unit; untagged, it takes no unnumbered component's key.
        ("D:p00002", "footnote", "")]


def test_a_list_item_carries_its_lead_in():
    text = "36. Sub-component 1.2 will finance:\n(a) towers;\n(b) fiber. It also pays staff."
    para = {"char_start": "0", "char_end": str(len(text)), "list_item": "false"}

    def sent(i, piece):
        a = text.index(piece)
        return {"sentence_id": f"s{i}", "char_start": str(a), "char_end": str(a + len(piece))}
    sents = [sent(1, "36. Sub-component 1.2 will finance:"), sent(2, "(a) towers;"),
             sent(3, "(b) fiber."), sent(4, "It also pays staff.")]
    lead = (0, len("36. Sub-component 1.2 will finance:"))
    assert units.lead_ins(para, sents, text) == {"s2": lead, "s3": lead, "s4": lead}
    # An inline list: the sentence before the enumerators is the lead-in.
    text = "The project draws on: (a) civil registration; (b) national ID."
    para = {"char_start": "0", "char_end": str(len(text)), "list_item": "false"}
    sents = [sent(1, "The project draws on:"), sent(2, "(a) civil registration;"),
             sent(3, "(b) national ID.")]
    assert units.lead_ins(para, sents, text) == {"s2": (0, 21), "s3": (0, 21)}
    # A paragraph that is itself a list item has no lead-in.
    assert units.lead_ins(dict(para, list_item="true"), sents, text) == {}


def test_references_and_fragments_are_left_out_but_commitments_never():
    assert units.left_out("footnote", "World Bank. 2021. Climate Risk Country Profile: Rwanda. [link]", False) == "reference"
    assert units.left_out("footnote", "Caribbean Digital Transformation Project (P171528)", False) == "reference"
    # A footnote saying what the project will do is searched, however short.
    assert units.left_out("footnote", "Survey work will take account of climate-related risks.", False) == ""
    assert units.left_out("footnote", "Tier 3 data centres are designed for 99.98 percent availability "
                          "and have redundant power and cooling paths throughout.", False) == ""
    assert units.left_out("sentence", "14. Project Risk Assessment and Mitigation.", False) == "fragment"
    assert units.left_out("sentence", "(iii) governance.", False) == "fragment"
    assert units.left_out("sentence", "Upgrade the National and Disaster Recovery Data Centers.",
                          False) == ""
    # A list item is read with its lead-in, so it is never a fragment.
    assert units.left_out("sentence", "(b) towers;", True) == ""
    assert units.left_out("sentence", "Towers will be raised.", False) == ""


def test_a_repeated_text_is_searched_once_and_its_copies_are_named(tmp_path):
    data = str(tmp_path)
    ap = os.path.join(data, "appraisal")
    line = "The project will bury fibre cables along flood-prone routes."
    os.makedirs(os.path.join(ap, "text"))
    for d in ("A", "B"):
        with open(os.path.join(ap, "text", f"{d}.txt"), "w") as fh:
            fh.write(line)
    _write(os.path.join(ap, "paragraphs.csv"), PARA_COLS, [
        {"paragraph_id": f"{d}:p00001", "doc_id": d, "project_ids": "P1", "block": "narrative",
         "for_model": "true", "char_start": 0, "char_end": len(line)} for d in ("A", "B")])
    _write(os.path.join(ap, "sentences.csv"), SENT_COLS, [
        {"sentence_id": f"{d}:p00001:s001", "paragraph_id": f"{d}:p00001", "doc_id": d,
         "char_start": 0, "char_end": len(line), "n_tokens": 10, "text_sha256": "a"}
        for d in ("A", "B")])
    got = units.search_units(data)
    assert [(u["unit_id"], u["left_out"], u["copy_of"]) for u in got] == [
        ("A:p00001:s001", "", ""), ("B:p00001:s001", "", "A:p00001:s001")]
    assert units.copies(got) == {"A:p00001:s001": ["B:p00001:s001"]}


def test_a_table_row_is_searched_when_its_cells_read_as_prose():
    assert units.prose_row("Climate Action — Activity: Areas covered by the programme will target "
                           "provinces most affected by floods and droughts, with resilient designs for towers.")
    assert not units.prose_row("Table 1. Project Costs — Component 1: 2.4 13.3 9.8 0.0 11.0 0.0 2.4 24.3")
    assert not units.prose_row("Results — Indicator: Share of schools connected (Percentage)")


def test_a_long_prose_table_row_is_searched_sentence_by_sentence_with_its_caption():
    caption = "Climate Action — Activity"
    cell = ("A mapping atlas will be purchased for the telecoms regulator to map climate risk areas. "
            "TA will be provided to the regulator to enable Government to push out emergency weather "
            "alerts through operators' networks. TA will be provided to ministries to define a Digital "
            "and Climate Strategy with an interministerial committee and dedicated support for climate "
            "adaptation and mitigation across government agencies and sectors.")
    text = f"{caption}: {cell}"
    p = {"paragraph_id": "D:p00009", "char_start": "0", "char_end": str(len(text)),
         "n_tokens": "70", "text_sha256": "x"}
    got = units.table_units(p, text)
    assert [u["unit_id"] for u in got] == ["D:p00009:t001", "D:p00009:t002", "D:p00009:t003"]
    # Later sentences carry the caption as their lead-in; the first holds it already.
    assert got[0]["lead_in_start"] == "" and text[got[1]["lead_in_start"]:got[1]["lead_in_end"]] == "Climate Action"
    assert text[got[1]["char_start"]:got[1]["char_end"]].startswith("TA will be provided to the regulator")
    # A short row stays whole.
    short = {"paragraph_id": "D:p00010", "char_start": "0", "char_end": "40", "n_tokens": "8",
             "text_sha256": "y"}
    assert [u["unit_id"] for u in units.table_units(short, "Results — Indicator: schools connected")] == ["D:p00010"]


def test_a_list_item_in_any_enumerator_form_carries_its_lead_in():
    text = "The project draws on: a) civil registration; b. national ID; ii. privacy law."
    para = {"char_start": "0", "char_end": str(len(text)), "list_item": "false"}
    spans = units.split_sentences(text)
    sents = [{"sentence_id": f"s{i}", "char_start": str(a), "char_end": str(b)}
             for i, (a, b) in enumerate(spans, 1)]
    assert text[spans[0][0]:spans[0][1]] == "The project draws on:"
    lead = (0, len("The project draws on:"))
    assert units.lead_ins(para, sents, text) == {"s2": lead, "s3": lead, "s4": lead}
    # A later line opening 'c. ...' after a sentence is an item too.
    text = "The project draws on these systems.\nc. Civil registry, where records are kept."
    para = dict(para, char_end=str(len(text)))
    sents = [{"sentence_id": f"s{i}", "char_start": str(a), "char_end": str(b)}
             for i, (a, b) in enumerate(units.split_sentences(text), 1)]
    assert units.lead_ins(para, sents, text) == {"s2": (0, 35)}


def test_a_long_table_row_of_unpunctuated_cells_is_cut_at_its_cells_and_bullets():
    caption = "Climate Co-benefits — Activity"
    cell = ("Activity: Resilient towers will be built in the flood-prone districts of the north "
            "with raised plinths and backup power for every site in the programme area · "
            "Adaptation: The data centre will be designed to the higher flood standard with "
            "cooling sized for hotter summers and a second site in another region • A disaster "
            "recovery plan will be tested every year with the operators and the regulator")
    text = f"{caption}: {cell}"
    p = {"paragraph_id": "D:p00011", "char_start": "0", "char_end": str(len(text)),
         "n_tokens": "70", "text_sha256": "x"}
    got = units.table_units(p, text)
    bodies = [text[int(u["char_start"]):int(u["char_end"])] for u in got]
    assert len(bodies) == 3
    assert bodies[1].startswith("Adaptation: The data centre") and bodies[1].endswith("another region")
    assert bodies[2].startswith("A disaster recovery plan")
    assert all(text[int(u["lead_in_start"]):int(u["lead_in_end"])] == "Climate Co-benefits"
               for u in got[1:])


def plain(rows, texts):
    runs, own = [], []
    for u in rows:
        t = texts(u["doc_id"])
        body = t[int(u["char_start"]):int(u["char_end"])]
        if u["lead_in_start"]:
            body = t[int(u["lead_in_start"]):int(u["lead_in_end"])] + "\n" + body
        w = units.WORD.findall(body.lower())
        runs.append([" ".join(w[i:i + units.TEMPLATE_SHINGLE])
                     for i in range(max(0, len(w) - units.TEMPLATE_SHINGLE + 1))])
        own.append({p for p in u["project_ids"].split("|") if p})
    printed = {}
    for r, o in zip(runs, own):
        for x in r:
            printed.setdefault(x, set()).update(o)
    out = []
    for r, o in zip(runs, own):
        hit = sum(1 for x in set(r) if o and len(printed[x]) - len(o) >= units.TEMPLATE_MIN_PROJECTS)
        out.append(f"{hit / len(r):.2f}" if r else "0.00")
    return out


def test_shares_match_a_plain_count():
    rng = random.Random(3)
    vocab = ["".join(rng.choice("abcdefgh") for _ in range(3)) for _ in range(60)]
    shared = [" ".join(rng.choice(vocab) for _ in range(rng.randint(8, 20))) for _ in range(10)]
    docs, rows = {}, []
    for d in range(6):
        sents = shared + [" ".join(rng.choice(vocab) for _ in range(rng.randint(0, 25)))
                          for _ in range(30)]
        docs[str(d)] = "\n".join(sents)
        pos = 0
        for k, s in enumerate(sents):
            rows.append({"doc_id": str(d), "char_start": str(pos), "char_end": str(pos + len(s)),
                          "lead_in_start": "0" if k % 7 == 0 else "",
                          "lead_in_end": "5" if k % 7 == 0 else "",
                          "project_ids": "|".join(rng.sample(["P1", "P2", "P3", "P4", "P5"],
                                                             rng.randint(0, 3)))})
            pos += len(s) + 1
    want = plain(rows, lambda d: docs[d])
    units.template_scores(rows, lambda d: docs[d])
    assert [u["template_share"] for u in rows] == want
    assert any(s != "0.00" for s in want)


def _small_store(tmp_path, texts):
    data = str(tmp_path)
    ap = os.path.join(data, "appraisal")
    paras, sents, offset, body = [], [], 0, ""
    for i, t in enumerate(texts, 1):
        pid = f"D:p{i:05d}"
        paras.append({"paragraph_id": pid, "doc_id": "D", "project_ids": "P1", "block": "narrative",
                      "for_model": "true", "char_start": offset, "char_end": offset + len(t),
                      "n_tokens": len(t.split()), "text_sha256": "x"})
        sents.append({"sentence_id": pid + ":s001", "paragraph_id": pid, "doc_id": "D",
                      "char_start": offset, "char_end": offset + len(t), "n_tokens": len(t.split()),
                      "text_sha256": "x"})
        body += t + "\n\n"
        offset += len(t) + 2
    _write(os.path.join(ap, "paragraphs.csv"), PARA_COLS, paras)
    _write(os.path.join(ap, "sentences.csv"), SENT_COLS, sents)
    _write(os.path.join(ap, "components.csv"), ["doc_id", "source", "level", "number", "name_key"], [])
    return data, ap, body


def test_a_missing_cleaned_text_stops_the_run_instead_of_reading_as_empty(tmp_path):
    data, _ap, _body = _small_store(tmp_path, ["The masts are raised above the flood line."])
    with pytest.raises(SystemExit, match="cleaned text .* is missing"):
        units.search_units(data)


def test_a_changed_setting_that_shapes_a_unit_is_a_new_unit_cache(tmp_path, monkeypatch):
    data, ap, body = _small_store(tmp_path, ["Three little words."])
    os.makedirs(os.path.join(ap, "text"))
    with open(os.path.join(ap, "text", "D.txt"), "w") as fh:
        fh.write(body)
    first = units.search_units(data)
    assert first[0]["left_out"] == "fragment"
    monkeypatch.setattr(units, "MIN_WORDS", 3)
    assert units.search_units(data)[0]["left_out"] == "", "the old cache was read under a new min_words"
    monkeypatch.setattr(units, "TEMPLATE_MIN_PROJECTS", 9)
    n = len(os.listdir(os.path.join(ap, "cache")))
    units.search_units(data)
    assert len(os.listdir(os.path.join(ap, "cache"))) == n + 1, "template_min_projects is not in the key"
