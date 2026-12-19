"""A file's checksum is remembered beside it when the file is large and forgotten when its bytes change
(src/wbg_portfolio/shared/paths.py)."""
import time

from wbg_portfolio.shared.paths import file_sha256


def test_a_checksum_is_remembered_and_forgotten_when_the_file_changes(tmp_path, monkeypatch):
    from wbg_portfolio.shared import paths
    monkeypatch.setattr(paths, "REMEMBER_MIN_BYTES", 0)
    f = tmp_path / "big.bin"
    f.write_bytes(b"a" * 1000)
    first = file_sha256(str(f))
    side = tmp_path / "big.bin.sha256"
    assert side.exists() and first in side.read_text()
    # A stale sidecar that lies is ignored once the bytes change.
    time.sleep(0.01)
    f.write_bytes(b"b" * 1001)
    assert file_sha256(str(f)) != first
    # The same bytes written again with a new mtime hash the same, and the
    # sidecar is trusted on the next call.
    f.write_bytes(b"a" * 1000)
    assert file_sha256(str(f)) == first
    side.write_text(side.read_text().replace(first, "0" * 64))
    assert file_sha256(str(f)) == "0" * 64   # trusted: size and mtime match (by design)
    f.write_bytes(b"a" * 999)
    assert file_sha256(str(f)) != "0" * 64


def test_a_small_file_gets_no_sidecar(tmp_path):
    """Hand-kept inputs are small; hashing one must not write beside it."""
    f = tmp_path / "labels.csv"
    f.write_text("id,name\n1,a\n")
    assert file_sha256(str(f)) == file_sha256(str(f), remember=False)
    assert not (tmp_path / "labels.csv.sha256").exists()
