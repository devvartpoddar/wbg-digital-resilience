"""The embedding run on a synthetic, invented corpus with no network: an autouse
fixture replaces requests inside src/wbg_portfolio/shared/http.py with an object that fails on any use,
so everything outside embed_texts() runs against a stub and the transport seam is
what the suite proves."""
import csv
import hashlib
import json
from pathlib import Path
import os
import sys
import threading
import time
import numpy
import pytest

from wbg_portfolio.shared import files, http, openrouter
from wbg_portfolio.shared.spend import CapReached
from wbg_portfolio.search import embed as E


DIM = 8
MODEL = "test/embedder"          # no known native size, so any DIM is allowed
REAL_MODEL = "openai/text-embedding-3-large"
FAKE_KEY = "test-key-not-a-credential"

DOCS = {
    "D001": [
        "The towers were sited above the recorded flood line in every district.",
        "Backhaul follows the trunk road, which is itself raised in two places.",
        "Boilerplate that appears in more than one document.",
    ],
    "D002": [
        "Boilerplate that appears in more than one document.",
        "A separate operation extends the regulatory framework to landing stations.",
        "Redundant power is provided at each of the twelve aggregation points.",
    ],
}


# ----------------------------------------------------------------- the seam

class _NoNetwork:
    """Anything reaching for the network fails here rather than at a socket."""

    def __getattr__(self, name):
        raise AssertionError(
            f"the network (requests.{name}) was reached during a test. Everything "
            f"outside embed_texts() must be transport-agnostic, or the batch "
            f"endpoint will not drop in as one function.")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(http, "requests", _NoNetwork())
    monkeypatch.setenv(openrouter.KEY_VAR, FAKE_KEY)


# ------------------------------------------------------------- the fixtures

def vector_for(text, dim=DIM):
    """A deterministic unit vector per text, so a stored vector can be checked
    against the text it is supposed to describe."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    vec = [0.0] * dim
    vec[digest[0] % dim] = 1.0
    return vec


def build_corpus(root, docs=DOCS):
    """Write clean files, paragraphs.csv and sentences.csv (a paragraph is one sentence) as
    src/wbg_portfolio/prepare/paragraphs.py would."""
    data = os.path.join(root, "data")
    os.makedirs(os.path.join(data, "appraisal", "text"), exist_ok=True)
    rows = []
    for doc_id, paras in docs.items():
        text, offsets = "", []
        for para in paras:
            start = len(text)
            text += para
            offsets.append((start, len(text)))
            text += "\n\n"
        with open(os.path.join(data, "appraisal", "text", f"{doc_id}.txt"), "w", encoding="utf-8") as fh:
            fh.write(text)
        for i, ((a, b), para) in enumerate(zip(offsets, paras), 1):
            rows.append({
                "paragraph_id": f"{doc_id}:p{i:05d}", "doc_id": doc_id,
                "project_ids": "P000001", "ordinal": i, "section_path": "I.A",
                "section_title": "Background", "block": "narrative",
                "char_start": a, "char_end": b, "n_tokens": len(para.split()),
                "text_sha256": hashlib.sha256(para.encode("utf-8")).hexdigest(),
                "for_model": "true",
            })
    sents = [{"sentence_id": r["paragraph_id"] + ":s001", "paragraph_id": r["paragraph_id"],
              "doc_id": r["doc_id"], "ordinal": 1, "char_start": r["char_start"],
              "char_end": r["char_end"], "n_tokens": r["n_tokens"],
              "text_sha256": r["text_sha256"]} for r in rows]
    files.write_csv(os.path.join(data, "appraisal", "paragraphs.csv"), [
        "paragraph_id", "doc_id", "project_ids", "ordinal", "section_path",
        "section_title", "block", "char_start", "char_end", "n_tokens",
        "text_sha256", "for_model"], rows)
    files.write_csv(os.path.join(data, "appraisal", "sentences.csv"), list(sents[0]), sents)
    files.write_csv(os.path.join(data, "appraisal", "components.csv"),
                    ["doc_id", "source", "level", "number", "name_key"], [])
    return data


class Stub:
    """Stands in for embed_texts(). Records every call, so "was this text sent"
    is a question the tests can answer rather than assume."""

    def __init__(self, *, fail_on=(), wrong_dim_for=(), dim=DIM):
        self.calls, self.seen = [], []
        self.fail_on = set(fail_on)
        self.wrong_dim_for = set(wrong_dim_for)
        self.dim = dim

    def __call__(self, texts, *, model, api_key, base_url=None, **kw):
        assert api_key == FAKE_KEY, "the key must come from the environment"
        self.calls.append(list(texts))
        self.seen.extend(texts)
        hit = self.fail_on & set(texts)
        if hit:
            raise E.TransportError(f"stub refusing {len(hit)} text(s)")
        vectors = []
        for t in texts:
            vec = vector_for(t, self.dim)
            if t in self.wrong_dim_for:
                vec = vec[:-1]
            vectors.append(vec)
        return vectors, {"tokens": sum(len(t.split()) for t in texts), "cost": 0.0001,
                         "model": model,
                         "rate_limit": {"x-ratelimit-remaining-tokens": "999999"}}


@pytest.fixture(autouse=True)
def _ledger(pg, monkeypatch):
    """Embedding is paid: its ledger rows go into a test store, never the real one, under a cap."""
    monkeypatch.setenv("WBG_SPEND_SINCE", "2000-01-01")
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "100")
    return pg


def run(tmp_path, stub, monkeypatch, *extra):
    data = os.path.join(str(tmp_path), "data")
    monkeypatch.setattr(E, "embed_texts", stub)
    monkeypatch.setattr(sys, "argv", [
        "search/embed.py", "--data", data, "--dim", str(DIM),
        "--model", MODEL, *extra])
    return E.main()


@pytest.fixture
def corpus(tmp_path):
    build_corpus(str(tmp_path))
    return tmp_path


def read_index(data):
    with open(os.path.join(data, "embeddings", "sentence_index.csv"), newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


# -------------------------------------------------------------------- basics

def test_dry_run_makes_no_request(corpus, monkeypatch):
    stub = Stub()
    assert run(corpus, stub, monkeypatch, "--dry-run") == 0
    assert stub.calls == [], "--dry-run must not call the transport"
    assert not os.path.exists(os.path.join(str(corpus), "data", "embeddings", "sentence_emb.npy"))


def uid(doc, i):
    return f"{doc}:p{i:05d}:s001"


def test_every_search_unit_gets_a_row_but_a_copy(corpus, monkeypatch):
    data = os.path.join(str(corpus), "data")
    assert run(corpus, Stub(), monkeypatch) == 0
    index = read_index(data)
    assert len(index) == 5, "six units, of which the second print of the boilerplate is a copy"
    assert uid("D002", 1) not in {r["unit_id"] for r in index}
    boiler = next(r for r in index if r["unit_id"] == uid("D001", 3))
    assert boiler["copies"] == uid("D002", 1), "the copy is named on the unit that stands for it"
    arr = numpy.load(os.path.join(data, "embeddings", "sentence_emb.npy"), mmap_mode="r")
    assert arr.shape == (5, DIM)


def test_duplicate_text_is_embedded_once(corpus, monkeypatch):
    """The same boilerplate appears in both documents and must be paid for once,
    through the one unit that stands for both."""
    stub = Stub()
    run(corpus, stub, monkeypatch)
    boiler = DOCS["D001"][2]
    assert stub.seen.count(boiler) == 1, "deduplication did not hold"
    assert len(stub.seen) == 5, "five unique texts across six units"


# --------------------------------------------------------------------- cache

def test_second_run_requests_nothing(corpus, monkeypatch):
    run(corpus, Stub(), monkeypatch)
    again = Stub()
    assert run(corpus, again, monkeypatch) == 0
    assert again.calls == [], "a cached corpus must cost nothing to re-run"


def test_cache_is_keyed_on_text_and_dimension(corpus, monkeypatch):
    data = os.path.join(str(corpus), "data")
    run(corpus, Stub(), monkeypatch)
    root = E.cache_root(data, MODEL, DIM)
    assert f".{DIM}" in os.path.basename(root), "dimension must be part of the cache key"
    sha = hashlib.sha256(DOCS["D001"][0].encode("utf-8")).hexdigest()
    path = E.cache_path(root, sha)
    assert os.path.exists(path), "vector not stored under the hash of its text"
    assert os.path.getsize(path) == DIM * 4
    assert os.path.basename(os.path.dirname(path)) == sha[:2], "shard on the first byte"


def test_a_torn_cache_file_is_refetched_not_trusted(corpus, monkeypatch):
    data = os.path.join(str(corpus), "data")
    run(corpus, Stub(), monkeypatch)
    sha = hashlib.sha256(DOCS["D001"][0].encode("utf-8")).hexdigest()
    path = E.cache_path(E.cache_root(data, MODEL, DIM), sha)
    with open(path, "wb") as fh:
        fh.write(b"\x00" * (DIM * 4 - 3))      # an interrupted write
    again = Stub()
    run(corpus, again, monkeypatch)
    assert DOCS["D001"][0] in again.seen, "a short cache file must not be read as data"
    assert os.path.getsize(path) == DIM * 4


def test_no_part_files_survive(corpus, monkeypatch):
    data = os.path.join(str(corpus), "data")
    run(corpus, Stub(), monkeypatch)
    leftover = [os.path.join(dirpath, f)
                for dirpath, _d, files in os.walk(data) for f in files
                if f.endswith(".part")]
    assert leftover == [], f"temporary files left behind: {leftover}"


# ------------------------------------------------------------------ failures

def test_a_failed_text_is_omitted_never_zeroed(corpus, monkeypatch):
    """The failure this guards against is a row of zeros sitting in the matrix
    looking like a vector. A paragraph with no vector has no row."""
    data = os.path.join(str(corpus), "data")
    bad = DOCS["D002"][1]
    stub = Stub(fail_on=[bad])
    assert run(corpus, stub, monkeypatch) == 1, "a failure must show in the exit code"

    index = read_index(data)
    assert len(index) == 4, "the failed unit should not be indexed"
    assert all(r["text_sha256"] != hashlib.sha256(bad.encode()).hexdigest() for r in index)

    root = E.cache_root(data, MODEL, DIM)
    assert not os.path.exists(E.cache_path(root, hashlib.sha256(bad.encode()).hexdigest()))

    arr = numpy.load(os.path.join(data, "embeddings", "sentence_emb.npy"))
    norms = numpy.linalg.norm(arr, axis=1)
    assert (norms > 0.9).all(), "a zero row reached the matrix"


def test_one_bad_text_does_not_cost_the_rest_their_vectors(corpus, monkeypatch):
    """A chunk that fails is retried one text at a time, so the good ones in it
    are not collateral damage."""
    data = os.path.join(str(corpus), "data")
    bad = DOCS["D002"][1]
    monkeypatch.setattr(E, "CHUNK_ITEMS", 96)     # all five in one chunk
    stub = Stub(fail_on=[bad])
    run(corpus, stub, monkeypatch)
    assert len(stub.calls) > 1, "the failed chunk was not split"
    index = read_index(data)
    for doc, paras in DOCS.items():
        for i, para in enumerate(paras, 1):
            pid = uid(doc, i)
            present = any(r["unit_id"] == pid for r in index)
            assert present == (para != bad and pid != uid("D002", 1)), \
                f"{pid} wrongly {'kept' if present else 'dropped'}"


def test_failures_are_named_in_the_report(corpus, monkeypatch):
    data = os.path.join(str(corpus), "data")
    run(corpus, Stub(fail_on=[DOCS["D002"][1]]), monkeypatch)
    report = open(os.path.join(data, "reports", "embed_sentences.txt"), encoding="utf-8").read()
    assert "failed after retries (1)" in report
    assert "search units with no vector:1" in report


def test_wrong_dimension_is_never_stored(corpus, monkeypatch):
    data = os.path.join(str(corpus), "data")
    bad = DOCS["D001"][1]
    run(corpus, Stub(wrong_dim_for=[bad]), monkeypatch)
    root = E.cache_root(data, MODEL, DIM)
    assert not os.path.exists(E.cache_path(root, hashlib.sha256(bad.encode()).hexdigest()))
    arr = numpy.load(os.path.join(data, "embeddings", "sentence_emb.npy"))
    assert arr.shape == (4, DIM)


# ---------------------------------------------------------------- pack rules

@pytest.mark.parametrize("vec, why", [
    ([1.0] * (DIM - 1), "short vector"),
    ([1.0] * (DIM + 1), "long vector"),
    ([0.0] * DIM, "zero vector"),
    ([float("nan")] + [0.0] * (DIM - 1), "not a number"),
    ([float("inf")] + [0.0] * (DIM - 1), "infinity"),
    ([3.0] + [0.0] * (DIM - 1), "norm far from one"),
])
def test_pack_refuses(vec, why):
    with pytest.raises(E.TransportError):
        E.pack(vec, DIM)


def test_pack_accepts_a_unit_vector():
    blob = E.pack(vector_for("anything"), DIM)
    assert len(blob) == DIM * 4
    assert abs(float(numpy.linalg.norm(numpy.frombuffer(blob, dtype="<f4"))) - 1.0) < 1e-6


# ----------------------------------------------------------------- assembly

def test_row_order_matches_the_index(corpus, monkeypatch):
    """emb_index.csv is the only thing that says which row is which paragraph.
    If it drifts from the matrix, every downstream lookup is silently wrong."""
    data = os.path.join(str(corpus), "data")
    run(corpus, Stub(), monkeypatch)
    arr = numpy.load(os.path.join(data, "embeddings", "sentence_emb.npy"))
    by_pid = {}
    for doc, paras in DOCS.items():
        for i, para in enumerate(paras, 1):
            by_pid[uid(doc, i)] = para
    for row in read_index(data):
        expected = numpy.asarray(vector_for(by_pid[row["unit_id"]]), dtype="float32")
        assert numpy.allclose(arr[int(row["row"])], expected), \
            f"row {row['row']} does not hold {row['unit_id']}'s vector"


def test_index_rows_are_contiguous_from_zero(corpus, monkeypatch):
    data = os.path.join(str(corpus), "data")
    run(corpus, Stub(fail_on=[DOCS["D002"][1]]), monkeypatch)
    rows = [int(r["row"]) for r in read_index(data)]
    assert rows == list(range(len(rows))), "a dropped paragraph must not leave a gap"


# ----------------------------------------------------------------- provenance

def test_manifest_records_what_was_run(corpus, monkeypatch):
    run(corpus, Stub(), monkeypatch)
    manifest = json.loads(Path(corpus, "data", "embeddings", "sentence_embedding_manifest.json")
                          .read_text(encoding="utf-8"))
    assert manifest["model_requested"] == MODEL
    assert manifest["dimensions"] == DIM
    assert manifest["rows_embedded"] == 5
    assert manifest["unique_texts"] == 5
    assert manifest["sentences"] == 5
    assert manifest["tokens_reported"] > 0, "actual usage, not an estimate"
    assert manifest["provider_pin"] == {"order": ["openai"], "allow_fallbacks": False}
    assert manifest["rate_limit_headers"], "rate limits size the next cohort"
    assert FAKE_KEY not in json.dumps(manifest), "no credential in the manifest"


def test_manifest_counts_units_left_without_a_vector(corpus, monkeypatch):
    run(corpus, Stub(fail_on=[DOCS["D002"][1]]), monkeypatch)
    manifest = json.loads(Path(corpus, "data", "embeddings", "sentence_embedding_manifest.json")
                          .read_text(encoding="utf-8"))
    assert manifest["sentences_without_a_vector"] == 1
    assert manifest["rows_embedded"] == 4


# ------------------------------------------------------------------- guards

def test_a_changed_clean_file_aborts_the_run(corpus, monkeypatch):
    """paragraphs.csv stores offsets, not text. If the clean files are
    regenerated the offsets still parse and still yield something - just not
    what was audited. That has to stop the run, not colour the corpus."""
    path = os.path.join(str(corpus), "data", "appraisal", "text", "D001.txt")
    body = Path(path).read_text(encoding="utf-8")
    open(path, "w", encoding="utf-8").write("x" + body[1:])
    with pytest.raises(SystemExit) as exc:
        run(corpus, Stub(), monkeypatch)
    assert "recorded hash" in str(exc.value)


def test_missing_key_aborts_before_any_request(corpus, monkeypatch):
    monkeypatch.delenv(openrouter.KEY_VAR, raising=False)
    monkeypatch.setattr(openrouter, "main_checkout", lambda: str(corpus))
    stub = Stub()
    with pytest.raises(SystemExit) as exc:
        run(corpus, stub, monkeypatch)
    assert openrouter.KEY_VAR in str(exc.value)
    assert stub.calls == []


def test_an_oversized_paragraph_aborts_rather_than_being_truncated(tmp_path, monkeypatch):
    build_corpus(str(tmp_path), {"D001": ["word " * 20_000]})
    with pytest.raises(SystemExit) as exc:
        run(tmp_path, Stub(), monkeypatch)
    assert "ceiling" in str(exc.value)


def test_limit_writes_smoke_artifacts_and_leaves_the_real_ones(corpus, monkeypatch):
    data = os.path.join(str(corpus), "data")
    run(corpus, Stub(), monkeypatch)
    full = numpy.load(os.path.join(data, "embeddings", "sentence_emb.npy")).shape
    assert full == (5, DIM)
    run(corpus, Stub(), monkeypatch, "--limit", "2")
    assert numpy.load(os.path.join(data, "embeddings", "sentence_emb.npy")).shape == full, \
        "a smoke run overwrote the full matrix"
    assert numpy.load(os.path.join(data, "embeddings", "smoke_sentence_emb.npy")).shape == (2, DIM)
    assert os.path.exists(os.path.join(data, "embeddings", "smoke_sentence_embedding_manifest.json"))


# ------------------------------------------------------------------ chunking

def test_chunks_respect_both_caps(monkeypatch):
    monkeypatch.setattr(E, "CHUNK_ITEMS", 3)
    monkeypatch.setattr(E, "CHUNK_CHARS", 100)
    unique = {f"s{i}": "x" * 40 for i in range(7)}
    batches = list(E.chunked(list(unique), unique))
    assert all(len(b) <= 3 for b in batches), "item cap ignored"
    assert all(sum(len(unique[s]) for s in b) <= 100 or len(b) == 1
               for b in batches), "character cap ignored"
    assert [s for b in batches for s in b] == list(unique), "chunking lost or reordered texts"


# ----------------------------------------------- response parsing, no network

class FakeResponse:
    def __init__(self, payload, headers=None):
        self._payload, self.headers, self.text = payload, headers or {}, "-"

    def json(self):
        return self._payload


def _payload(vectors, model=MODEL, shuffle=False):
    data = [{"index": i, "embedding": v} for i, v in enumerate(vectors)]
    if shuffle:
        data = list(reversed(data))
    return {"data": data, "model": model, "usage": {"total_tokens": 42}}


def test_parse_orders_by_index_not_arrival():
    """The response carries an explicit index. Trusting arrival order would put
    the wrong vector under the right paragraph and nothing would look broken."""
    vectors = [vector_for("a"), vector_for("b"), vector_for("c")]
    got, _meta = E._parse(FakeResponse(_payload(vectors, shuffle=True)), 3, MODEL)
    assert got == vectors


def test_parse_rejects_a_short_response():
    with pytest.raises(E.TransportError):
        E._parse(FakeResponse(_payload([vector_for("a")])), 2, MODEL)


def test_parse_rejects_a_repeated_index():
    payload = _payload([vector_for("a"), vector_for("b")])
    payload["data"][1]["index"] = 0
    with pytest.raises(E.TransportError):
        E._parse(FakeResponse(payload), 2, MODEL)


def test_parse_aborts_when_a_different_model_was_served():
    """The provider pin failing is not a retryable error - it means the cache is
    about to mix vectors from two models, which no later check would catch."""
    with pytest.raises(SystemExit):
        E._parse(FakeResponse(_payload([vector_for("a")], model="cohere/embed-v3")),
                 1, MODEL)


def test_parse_accepts_the_same_model_reached_by_a_different_route():
    """OpenAI direct answers 'text-embedding-3-large'; OpenRouter answers
    'openai/text-embedding-3-large'. Same model, two spellings."""
    _got, meta = E._parse(
        FakeResponse(_payload([vector_for("a")], model="text-embedding-3-large")),
        1, REAL_MODEL)
    assert meta["model"] == "text-embedding-3-large"


def test_parse_captures_usage_and_rate_limit_headers():
    _got, meta = E._parse(
        FakeResponse(_payload([vector_for("a")]),
                     headers={"x-ratelimit-remaining-tokens": "12345",
                              "content-type": "application/json"}),
        1, MODEL)
    assert meta["tokens"] == 42
    assert meta["rate_limit"] == {"x-ratelimit-remaining-tokens": "12345"}


def test_a_partly_stored_chunk_is_not_paid_for_twice(corpus, monkeypatch):
    """A chunk whose vectors fail validation partway is retried one text at a
    time. The ones already validated and cached before the failure must not be
    sent again - that is money spent on vectors already on disk."""
    monkeypatch.setattr(E, "CHUNK_ITEMS", 96)          # one chunk for everything
    stub = Stub(wrong_dim_for=[DOCS["D002"][2]])       # fails late in the chunk
    run(corpus, stub, monkeypatch)
    resent = [t for t in set(stub.seen) if stub.seen.count(t) > 1]
    stored = [t for t in resent
              if t != DOCS["D002"][2]]
    assert not stored, f"already-cached texts were re-embedded: {stored}"


# ------------------------------------------------------------------ the key

def test_a_world_readable_key_file_is_refused(corpus, monkeypatch, tmp_path):
    """A credential left readable by others stops the run before it is used."""
    monkeypatch.delenv(openrouter.KEY_VAR, raising=False)
    monkeypatch.setattr(openrouter, "main_checkout", lambda: str(tmp_path))
    path = tmp_path / openrouter.KEY_FILE
    path.parent.mkdir()
    path.write_text(FAKE_KEY)
    os.chmod(path, 0o644)
    stub = Stub()
    with pytest.raises(SystemExit) as exc:
        run(corpus, stub, monkeypatch)
    assert "chmod 600" in str(exc.value)
    assert stub.calls == [], "the key was used before its mode was checked"


def test_the_embeddings_request_pins_the_provider_and_retries_by_status(monkeypatch):
    sent = []

    class R:
        def __init__(self, status, body):
            self.status_code, self._body, self.headers = status, body, {}
            self.text = json.dumps(body)

        def json(self):
            return self._body

        def raise_for_status(self):
            pass

    answers = [R(429, {}), R(200, {"model": MODEL, "usage": {"total_tokens": 3},
                                   "data": [{"index": 0, "embedding": [1.0]}]})]

    class Net:
        def request(self, method, url, **kw):
            sent.append((method, url, kw["json"]))
            return answers.pop(0)
    monkeypatch.setattr(http, "requests", Net())
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    vecs, meta = E.embed_texts(["a"], model=MODEL, api_key=FAKE_KEY)
    assert vecs == [[1.0]] and meta["tokens"] == 3 and len(sent) == 2
    assert sent[0][1] == E.DEFAULT_BASE + "/embeddings"
    assert sent[0][2] == {"model": MODEL, "input": ["a"],
                          "provider": {"order": ["openai"], "allow_fallbacks": False}}


def test_the_credential_never_reaches_disk(corpus, monkeypatch):
    """Whatever else goes wrong, the key must not end up in an artifact. This
    walks everything the run wrote."""
    data = os.path.join(str(corpus), "data")
    run(corpus, Stub(), monkeypatch)
    checked = []
    for dirpath, _d, names in os.walk(data):
        for name in names:
            if name.endswith(".f32") or name.endswith(".npy"):
                continue
            body = open(os.path.join(dirpath, name), encoding="utf-8", errors="ignore").read()
            assert FAKE_KEY not in body, f"credential written into {name}"
            checked.append(name)
    assert {"sentence_embedding_manifest.json", "embed_sentences.txt", "sentence_index.csv"} <= set(checked), \
        "the walk read none of the run's files"


def test_only_paragraphs_marked_for_the_model_give_units(tmp_path, monkeypatch):
    """Front matter, tables and headings are kept in paragraphs.csv but marked
    for_model=false; the embedding must leave them out."""
    data = build_corpus(str(tmp_path))
    path = os.path.join(data, "appraisal", "paragraphs.csv")
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for i, r in enumerate(rows):
        r["for_model"] = "false" if i == 0 else "true"
    files.write_csv(path, list(rows[0]), rows)
    run(tmp_path, Stub(), monkeypatch)
    ids = {r["unit_id"] for r in read_index(data)}
    assert rows[0]["paragraph_id"] + ":s001" not in ids
    assert {r["paragraph_id"] + ":s001" for r in rows[1:]} - {uid("D002", 1)} <= ids


def test_the_key_is_read_from_the_project_key_file_when_the_variable_is_unset(
        tmp_path, monkeypatch):
    monkeypatch.delenv(openrouter.KEY_VAR, raising=False)
    monkeypatch.setattr(openrouter, "main_checkout", lambda: str(tmp_path))
    path = tmp_path / openrouter.KEY_FILE
    path.parent.mkdir()
    path.write_text("sk-test\n")
    os.chmod(path, 0o600)
    assert openrouter.key() == "sk-test"
    os.chmod(path, 0o644)
    with pytest.raises(SystemExit):
        openrouter.key()          # readable beyond its owner: refused


def test_the_cap_stops_embedding_before_a_request_and_the_ledger_holds_what_was_paid(corpus, monkeypatch, _ledger):
    """Embedding is paid like any question: under --max-spend nothing is asked when the estimate
    would pass the cap, and what is asked is in the ledger as each request is paid."""
    from wbg_portfolio.shared import db
    monkeypatch.setenv("WBG_SPEND_SINCE", "2000-01-01")
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "0.0000000001")
    stub = Stub()
    with pytest.raises(CapReached):
        run(corpus, stub, monkeypatch)
    assert stub.calls == []
    monkeypatch.setenv("WBG_SPEND_CAP_USD", "1")
    assert run(corpus, stub, monkeypatch) == 0
    calls, cost = db.one(_ledger, f"SELECT sum(calls), sum(cost_usd) FROM {db.STORE}.spend WHERE stage = 'embed'")
    assert calls == len(stub.calls) and float(cost) > 0


def test_a_run_by_itself_with_no_cap_set_refuses_before_any_request(corpus, monkeypatch):
    monkeypatch.delenv("WBG_SPEND_CAP_USD", raising=False)
    stub = Stub()
    with pytest.raises(SystemExit, match="no spend cap"):
        run(corpus, stub, monkeypatch)
    assert stub.calls == []


def test_an_embedding_costs_what_the_provider_reports_else_its_tokens_else_the_estimate(monkeypatch):
    class R:
        headers = {}

        def __init__(self, usage):
            self.body = {"data": [{"index": 0, "embedding": [1.0]}], "model": MODEL, "usage": usage}

        def json(self):
            return self.body
    assert E._parse(R({"cost": 0.5, "total_tokens": 3}), 1, MODEL, 40)[1]["cost"] == 0.5
    assert E._parse(R({"total_tokens": 1_000_000}), 1, MODEL, 40)[1]["cost"] == pytest.approx(E.PRICE_PER_MTOK)
    assert E._parse(R({}), 1, MODEL, 4_000_000)[1]["cost"] == pytest.approx(E.PRICE_PER_MTOK)
    assert E.estimate_usd(4_000_000) == pytest.approx(E.PRICE_PER_MTOK)       # four characters a token


# ------------------------------------------------- the setting, and money held

def test_dimensions_that_the_model_does_not_return_stop_the_run_before_any_request(corpus, monkeypatch):
    stub = Stub()
    with pytest.raises(SystemExit, match="embed.dimensions is 8, but openai/text-embedding-3-large returns 3072"):
        run(corpus, stub, monkeypatch, "--model", REAL_MODEL)
    assert stub.calls == []


def test_a_response_of_another_length_than_the_setting_stops_after_one_request(corpus, monkeypatch, _ledger):
    from wbg_portfolio.shared import db
    stub = Stub(dim=DIM - 1)                    # the model returns shorter vectors than embed.dimensions
    with pytest.raises(SystemExit, match="embed.dimensions is 8"):
        run(corpus, stub, monkeypatch)
    assert len(stub.calls) == 1, "every text was sent again one at a time, and paid for again"
    assert db.one(_ledger, f"SELECT sum(calls) FROM {db.STORE}.spend WHERE stage = 'embed'")[0] == 1


def test_a_request_is_held_at_its_worst_case_including_the_retry_before_it_is_sent(corpus, monkeypatch):
    from wbg_portfolio.shared import spend
    texts = {t for paras in DOCS.values() for t in paras}
    worst = sum(len(t.encode("utf-8")) for t in texts) * E.PRICE_PER_MTOK / 1e6
    monkeypatch.setenv("WBG_SPEND_SINCE", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    monkeypatch.setenv("WBG_SPEND_CAP_USD", str(1.5 * worst))      # the plain estimate is a quarter of this
    stub = Stub()
    with pytest.raises(spend.CapReached):
        run(corpus, stub, monkeypatch)
    assert stub.calls == []


def test_requests_in_flight_are_in_the_ledger_when_another_is_refused(corpus, monkeypatch, _ledger):
    from wbg_portfolio.shared import db
    monkeypatch.setattr(E, "CHUNK_ITEMS", 1)
    gate = threading.Event()

    class Refused(Stub):
        def __call__(self, texts, **kw):
            if DOCS["D001"][0] in texts:
                raise SystemExit("embed: refused")
            gate.wait(5)
            return super().__call__(texts, **kw)
    stub = Refused()
    timer = threading.Timer(0.3, gate.set)
    timer.start()
    with pytest.raises(SystemExit, match="refused"):
        run(corpus, stub, monkeypatch)
    timer.cancel()
    calls = db.one(_ledger, f"SELECT sum(calls) FROM {db.STORE}.spend WHERE stage = 'embed'")[0]
    assert calls == len(stub.calls) >= 1, "requests paid while another was refused never reached the ledger"


def test_failed_texts_are_listed_in_one_order(corpus, monkeypatch):
    monkeypatch.setattr(E, "CHUNK_ITEMS", 1)
    run(corpus, Stub(fail_on=[DOCS["D001"][0], DOCS["D001"][1], DOCS["D002"][1]]), monkeypatch)
    report = open(os.path.join(str(corpus), "data", "reports", "embed_sentences.txt"), encoding="utf-8").read()
    listed = [line.split()[0] for line in report.split("after retries")[1].split("\n\n")[0].splitlines()[1:]]
    assert len(listed) == 3 and listed == sorted(listed)


def test_the_log_says_why_units_are_left_out(tmp_path, monkeypatch, capsys):
    build_corpus(str(tmp_path), {"D001": ["Too short.", DOCS["D001"][0]]})
    run(tmp_path, Stub(), monkeypatch)
    assert "left out:        1 (fragment 1)" in capsys.readouterr().out


def test_a_paid_reply_whose_vectors_cannot_be_written_is_in_the_ledger_and_stops_the_queue(
        corpus, monkeypatch, _ledger):
    from wbg_portfolio.shared import db
    monkeypatch.setattr(E, "CHUNK_ITEMS", 1)
    monkeypatch.setattr(E.fetch_missing, "__kwdefaults__", {"workers": 1})

    def disk_full(root, sha, blob):
        raise OSError("no space left on device")
    monkeypatch.setattr(E, "write_cached", disk_full)
    stub = Stub()
    with pytest.raises(OSError, match="no space"):
        run(corpus, stub, monkeypatch)
    calls = db.one(_ledger, f"SELECT sum(calls) FROM {db.STORE}.spend WHERE stage = 'embed'")[0]
    assert calls == len(stub.calls) >= 1, "a paid request never reached the ledger"
    assert len(stub.calls) < 5, "the queue went on after the failure"


def test_a_one_text_request_with_a_vector_of_the_wrong_length_is_not_paid_for_twice(corpus, monkeypatch):
    monkeypatch.setattr(E, "CHUNK_ITEMS", 1)
    bad = DOCS["D002"][1]
    stub = Stub(wrong_dim_for=[bad])
    assert run(corpus, stub, monkeypatch) == 1
    assert stub.seen.count(bad) == 1


def test_the_provider_is_a_panel_line_and_the_request_body_is_what_it_was(monkeypatch):
    assert E.PROVIDER_PIN == {"order": ["openai"], "allow_fallbacks": False}
    sent = []

    class R:
        status_code, headers, text = 200, {}, ""

        def json(self):
            return {"model": MODEL, "data": [{"index": 0, "embedding": [1.0]}]}

        def raise_for_status(self):
            pass

    class Net:
        def request(self, method, url, **kw):
            sent.append(kw["json"])
            return R()
    monkeypatch.setattr(http, "requests", Net())
    E.embed_texts(["a"], model=MODEL, api_key=FAKE_KEY)
    assert json.dumps(sent[0]) == ('{"model": "test/embedder", "input": ["a"], '
                                   '"provider": {"order": ["openai"], "allow_fallbacks": false}}')


@pytest.mark.parametrize("name", ["paragraphs.csv", "sentences.csv", "components.csv"])
def test_a_missing_appraisal_table_stops_the_run_and_leaves_the_matrix_alone(corpus, monkeypatch, name):
    data = os.path.join(str(corpus), "data")
    run(corpus, Stub(), monkeypatch)
    matrix = os.path.join(data, "embeddings", "sentence_emb.npy")
    before = open(matrix, "rb").read()
    os.remove(os.path.join(data, "appraisal", name))
    for cache in Path(data, "cache").glob("search_units-*.json"):
        cache.unlink()
    with pytest.raises(SystemExit, match=name):
        run(corpus, Stub(), monkeypatch)
    assert open(matrix, "rb").read() == before


def test_the_manifest_of_a_run_that_embeds_nothing_describes_the_matrix_on_disk(corpus, monkeypatch):
    path = Path(corpus, "data", "embeddings", "sentence_embedding_manifest.json")
    run(corpus, Stub(), monkeypatch, "--context", "section")
    first = json.loads(path.read_text(encoding="utf-8"))
    run(corpus, Stub(), monkeypatch, "--context", "none")      # the vectors of the unprefixed text are new
    run(corpus, Stub(), monkeypatch, "--context", "section")
    again = json.loads(path.read_text(encoding="utf-8"))
    assert again["context"] == "section"
    run(corpus, Stub(), monkeypatch, "--context", "none")
    third = json.loads(path.read_text(encoding="utf-8"))
    assert third["context"] == "none"
    assert third["created_at"] == again["created_at"] and third["usd_spent"] == again["usd_spent"], \
        "what the run that paid did stays with it"
    assert first["context"] == "section"
