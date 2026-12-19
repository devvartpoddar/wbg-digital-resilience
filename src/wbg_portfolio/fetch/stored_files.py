"""Writing a fetched file without losing an earlier, different copy of it."""
import os

from wbg_portfolio.shared.files import sha_text, write_atomic


def store_keeping_old(path, blob):
    """Write a fetched file. When one is already there with different bytes -
    a re-published plan, a changed interface response - the old one is kept
    beside it, named by its own checksum, never overwritten."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        with open(path, "rb") as fh:
            old = fh.read()
        if old == blob:
            return
        stem, ext = os.path.splitext(path)
        keep = f"{stem}.{sha_text(old)[:12]}{ext}.old"
        if not os.path.exists(keep):
            os.replace(path, keep)
    write_atomic(path, blob)
