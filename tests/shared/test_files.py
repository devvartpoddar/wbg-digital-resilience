"""Reading and writing the shared tables (src/wbg_portfolio/shared/files.py)."""
import os

import pytest

from wbg_portfolio.shared import files


def test_a_missing_csv_reads_as_an_empty_table_and_iterates_as_none(tmp_path):
    assert files.read_csv(str(tmp_path / "none.csv")) == []
    assert list(files.iter_csv(str(tmp_path / "none.csv"))) == []


def test_a_csv_written_reads_back_with_missing_columns_blank_and_extras_left_out(tmp_path):
    path = str(tmp_path / "sub" / "t.csv")
    files.write_csv(path, ["a", "b"], [{"a": "1"}, {"a": "2", "b": "x", "c": "dropped"}])
    assert files.read_csv(path) == [{"a": "1", "b": ""}, {"a": "2", "b": "x"}]
    assert [r["a"] for r in files.iter_csv(path)] == ["1", "2"]


def test_a_failed_write_leaves_the_old_file_and_no_part_file(tmp_path, monkeypatch):
    path = str(tmp_path / "f.txt")
    files.write_atomic(path, "old")

    def boom(src, dst):
        raise OSError("disk")
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        files.write_atomic(path, "new")
    assert open(path, encoding="utf-8").read() == "old"
    assert os.listdir(tmp_path) == ["f.txt"]


def test_write_atomic_takes_bytes_or_text(tmp_path):
    files.write_atomic(str(tmp_path / "b"), b"\x00\x01")
    files.write_atomic(str(tmp_path / "t"), "é")
    assert (tmp_path / "b").read_bytes() == b"\x00\x01"
    assert (tmp_path / "t").read_text(encoding="utf-8") == "é"


def test_the_checksum_of_text_and_bytes_agree_and_none_is_empty():
    assert files.sha_text("abc") == files.sha_text(b"abc")
    assert files.sha_text(None) == files.sha_text("")


def test_a_write_stopped_part_way_leaves_the_old_file_and_no_temporary(tmp_path, monkeypatch):
    path = tmp_path / "t.csv"
    files.write_csv(str(path), ["a"], [{"a": "1"}])

    def killed(*a):
        raise KeyboardInterrupt("killed here")
    monkeypatch.setattr(os, "replace", killed)
    with pytest.raises(KeyboardInterrupt):
        files.write_csv(str(path), ["a"], [{"a": "2"}])
    with pytest.raises(KeyboardInterrupt):
        files.write_atomic(str(path), "a\n3\n")
    assert path.read_text() == "a\n1\n"
    assert os.listdir(tmp_path) == ["t.csv"]


# ------------------------------------------------------------ the appraisal PDFs

