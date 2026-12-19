"""Writing a fetched file without losing an earlier, different copy of it (src/wbg_portfolio/fetch/stored_files.py)."""
import os

from wbg_portfolio.fetch.stored_files import store_keeping_old
from wbg_portfolio.shared.files import sha_text


def test_a_new_file_is_written_whole(tmp_path):
    path = str(tmp_path / "plans" / "a.pdf")
    store_keeping_old(path, b"first")
    assert open(path, "rb").read() == b"first" and os.listdir(tmp_path / "plans") == ["a.pdf"]


def test_the_same_bytes_again_change_nothing(tmp_path):
    path = str(tmp_path / "a.pdf")
    store_keeping_old(path, b"first")
    store_keeping_old(path, b"first")
    assert os.listdir(tmp_path) == ["a.pdf"]


def test_a_different_copy_keeps_the_old_one_beside_it_named_by_its_checksum(tmp_path):
    path = str(tmp_path / "a.pdf")
    store_keeping_old(path, b"first")
    store_keeping_old(path, b"second")
    kept = f"a.{sha_text(b'first')[:12]}.pdf.old"
    assert sorted(os.listdir(tmp_path)) == sorted(["a.pdf", kept])
    assert open(path, "rb").read() == b"second" and open(tmp_path / kept, "rb").read() == b"first"
