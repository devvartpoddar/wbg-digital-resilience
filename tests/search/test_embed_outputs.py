"""The files an embedding run writes beside the vector cache (src/wbg_portfolio/search/embed_outputs.py): the
matrix in index order, its index, the manifest and the report. Invented three-number vectors."""
import csv
import json
import types

import numpy

from wbg_portfolio.search import embed_outputs as O
from wbg_portfolio.shared.spend import tokens

DIM = 3
VECTORS = {"sha_a": [1, 0, 0], "sha_b": [0, 1, 0], "sha_c": [0, 0, 1]}


def _cached(root, sha, dim):
    return numpy.array(VECTORS[sha], dtype="<f4").tobytes()


def test_the_matrix_holds_one_row_a_unit_in_index_order(tmp_path):
    path = str(tmp_path / "m.npy")
    O.assemble(path, [("u1", "sha_c"), ("u2", "sha_a"), ("u3", "sha_c")], "root", DIM, lambda line: None, _cached)
    assert numpy.load(path).tolist() == [[0, 0, 1], [1, 0, 0], [0, 0, 1]]
    assert [p.name for p in tmp_path.iterdir()] == ["m.npy"]


def test_the_index_has_a_row_a_vector_in_matrix_order_with_the_unit_s_context(tmp_path):
    path = str(tmp_path / "i.csv")
    rows = [{"unit_id": "u1", "paragraph_id": "p1", "embedded_sha256": ""},
            {"unit_id": "u2", "paragraph_id": "p1", "embedded_sha256": ""}]
    O.write_index(path, ["row", "unit_id", "paragraph_id", "embedded_sha256"], rows, [("u2", "sha_b"), ("u1", "sha_a")])
    with open(path, newline="", encoding="utf-8") as fh:
        got = list(csv.DictReader(fh))
    assert [(r["row"], r["unit_id"], r["embedded_sha256"]) for r in got] == [("0", "u2", "sha_b"), ("1", "u1", "sha_a")]


def _args(tmp_path, limit=0):
    return types.SimpleNamespace(data=str(tmp_path), dim=DIM, limit=limit)


def test_a_limited_run_writes_smoke_files_beside_the_real_ones(tmp_path):
    rows = [{"unit_id": "u1", "paragraph_id": "p1", "embedded_sha256": ""}]
    cols = ["row", "unit_id", "paragraph_id", "embedded_sha256"]
    stats = {"stored": 1}
    paths = O.write_matrix(_args(tmp_path, limit=5), rows, [("u1", "sha_a")], "root", cols, stats, lambda line: None, _cached)
    assert all(p.rsplit("/", 1)[1].startswith("smoke_") for p in paths.values())
    assert numpy.load(paths["matrix"]).shape == (1, DIM)


def test_an_unchanged_index_with_nothing_fetched_leaves_the_matrix_alone(tmp_path):
    rows = [{"unit_id": "u1", "paragraph_id": "p1", "embedded_sha256": ""}]
    cols = ["row", "unit_id", "paragraph_id", "embedded_sha256"]
    said = []
    paths = O.write_matrix(_args(tmp_path), rows, [("u1", "sha_a")], "root", cols, {"stored": 1}, said.append, _cached)
    before = numpy.load(paths["matrix"]).tolist()
    def refuse(*a):
        raise AssertionError("the matrix was assembled again")
    O.write_matrix(_args(tmp_path), rows, [("u1", "sha_a")], "root", cols, {"stored": 0}, said.append, refuse)
    assert numpy.load(paths["matrix"]).tolist() == before and any("unchanged" in s for s in said)


def test_a_run_that_paid_for_nothing_keeps_the_manifest_it_has(tmp_path):
    path = str(tmp_path / "man.json")
    args = types.SimpleNamespace(model="m", dim=DIM, base_url="u", context="none")
    stats = {"served_model": "m", "tokens": 5, "cost": 0.5, "requests": 1, "rate_limit": {}}
    O.write_manifest(args, path, [1, 2], {"x": 1}, [1], [], stats, 0.13, {}, str(tmp_path), lambda line: None)
    first = json.load(open(path))
    assert first["rows_embedded"] == 1 and first["usd_spent"] == 0.5 and first["sentences"] == 2
    said = []
    O.write_manifest(args, path, [1, 2], {"x": 1}, [1], [], dict(stats, requests=0, cost=0), 0.13, {}, str(tmp_path), said.append)
    assert json.load(open(path)) == first and "kept" in said[0]


def test_the_report_names_the_units_left_without_a_vector_and_the_texts_that_failed():
    args = types.SimpleNamespace(dim=DIM)
    stats = {"requests": 2, "retried_singly": 0, "stored": 3, "tokens": 40, "cost": 0.01, "rate_limit": {}}
    text = O.report(args, [1, 2, 3], {"a": 1}, [1, 2], ["u3"], [], [("abcdef0123456789", "too long")], stats, 60, {"a"}, 0.13,
                    "m.npy")
    assert "search units with no vector:" in text and "u3" in text
    assert "texts that failed after retries (1):" in text and "abcdef012345  too long" in text
    assert "rows in m.npy: 2 x 3" in text


def test_a_range_is_written_with_thousands_separators():
    assert O.fmt_range(1200, 34567, " tokens") == "1,200 - 34,567 tokens"
    assert O.token_range(1000, 4000) == (1300, int(tokens(4000)))      # 1.3 tokens a word; the chars rule of spend.tokens
