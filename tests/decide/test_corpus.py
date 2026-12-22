"""The paragraph a context question sends is centred on the sentence and always holds it
(corpus.window, Corpus.paragraph_window); the graders' marked paragraph uses the same window."""
import pytest

from wbg_portfolio.decide import questions as Q
from wbg_portfolio.decide.corpus import Corpus, window
from wbg_portfolio.evaluate import sample


@pytest.mark.parametrize("length,start,end,chars", [
    (5000, 4900, 4990, 1800),        # the sentence at the end of a long paragraph
    (5000, 0, 80, 1800),             # at the start
    (5000, 2400, 2500, 1800),        # in the middle
    (900, 400, 500, 1800),           # a paragraph shorter than the window
    (5000, 1000, 3500, 1800),        # a sentence longer than the window
])
def test_the_window_holds_the_sentence_and_is_centred(length, start, end, chars):
    lo, hi = window(length, start, end, chars)
    assert lo <= start and end <= hi <= length
    assert hi - lo == max(min(chars, length), end - start)
    if chars <= length and end - start < chars and chars // 2 < start < length - chars // 2:
        assert abs((start - lo) - (hi - end)) <= 1


def test_the_context_field_of_a_long_paragraph_holds_its_last_sentence(corpus, monkeypatch):
    c = Corpus(corpus)
    u = next(r["unit_id"] for r in c.index if c.texts[r["unit_id"]].endswith("The road will be widened."))
    text = c.paragraph_text(c.row(u)["paragraph_id"])
    monkeypatch.setattr(Q.control_panel, "require", lambda key: 20 if key == "second.context_chars" else None)
    ctx = c.context_state(u)["context"]
    assert "The road will be widened." in ctx and len(ctx) == 25      # the paragraph's last sentence
    assert not text.startswith(ctx)                   # not the paragraph's first characters


def test_the_graders_mark_uses_the_same_window():
    p = "x" * 6000 + " The sentence. " + "y" * 100
    out = sample.mark(p, "The sentence.")
    assert ">>> The sentence. <<<" in out and len(out) <= sample.PARAGRAPH_CHARS + 8


def test_a_missing_vector_file_stops_the_corpus_unless_vectors_are_not_wanted(corpus):
    import os
    os.remove(os.path.join(corpus, "embeddings", "sentence_emb.npy"))
    with pytest.raises(SystemExit, match="sentence_emb.npy is missing"):
        Corpus(corpus)
    assert Corpus(corpus, vectors=False).matrix is None


def test_a_missing_components_file_stops_the_corpus_loudly(corpus):
    import os
    os.remove(os.path.join(corpus, "appraisal", "components.csv"))
    with pytest.raises(SystemExit, match="components.csv is missing"):
        Corpus(corpus)


def test_a_sentence_not_found_in_its_paragraph_is_counted_and_logged_once(corpus):
    c = Corpus(corpus)
    u = c.index[0]["unit_id"]
    c.spans.pop(u)
    c.texts[u] = "words that are nowhere in the paragraph"
    text = c.paragraph_text(c.row(u)["paragraph_id"])
    assert c.paragraph_window(u, 20) == text[:20] and c.unplaced == {u}
    lines = []
    c.note_unplaced(lines.append)
    c.note_unplaced(lines.append)
    assert len(lines) == 1 and "1 sentence(s) not found in their paragraph" in lines[0]


def test_a_sentences_state_checksum_is_the_one_its_answers_are_stored_under():
    from wbg_portfolio.decide import questions as Q
    c = Corpus.__new__(Corpus)
    c._state_shas = {}
    c.state = lambda u: {"section": "", "sentence": f"text of {u}", "component": "Données"}
    assert c.state_sha("u1") == Q.sha(c.state("u1"))
    c.state = lambda u: {"sentence": "changed"}
    assert c.state_sha("u1") == Q.sha({"section": "", "sentence": "text of u1", "component": "Données"})   # worked out once
