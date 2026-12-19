"""Reading and writing the tables every stage shares: CSV files read whole or row by row, a
checksum of a text, and a file written whole or not at all (write_atomic)."""
import contextlib, csv, hashlib, os, threading


def sha_text(s):
    """The SHA-256 hex digest of a string (as UTF-8) or of bytes; None is ''."""
    if not isinstance(s, (bytes, bytearray)):
        s = (s or "").encode("utf-8")
    return hashlib.sha256(s).hexdigest()


def read_csv(path):
    """The rows of a CSV table as dicts. A missing file reads as an empty table (a first run has none yet);
    a table that must exist is read with read_csv_required."""
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def read_csv_required(path, what):
    """The rows of a CSV table that must exist: a missing file stops with a message saying what it is
    and what to run, instead of reading as no rows (read_csv's reading for a table that is optional)."""
    if not os.path.exists(path):
        raise SystemExit(f"{what} is missing: {path}; run `./wbg_portfolio prepare` to make it")
    return read_csv(path)


def iter_csv(path):
    """The rows of a CSV table one at a time, for a table too large to hold as a list of dicts
    (packages_raw.csv: half a million rows); an absent file gives none."""
    if not os.path.exists(path):
        return
    with open(path, newline="", encoding="utf-8") as fh:
        yield from csv.DictReader(fh)


def _part(path):
    """A temporary name beside path, unique to this process and thread, so two writers of one
    file never share it."""
    return f"{path}.{os.getpid()}.{threading.get_ident()}.part"


@contextlib.contextmanager
def _written_aside(path, mode, **how):
    """Open a file beside path to write; it takes path's place only when the block ends without
    error, so a kill part way through leaves the old file (or none), never half a file."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = _part(path)
    try:
        with open(tmp, mode, **how) as fh:
            yield fh
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_atomic(path, data):
    """Write bytes or text to path whole or not at all: written aside, then renamed into
    place, so a kill part way through leaves the old file (or none), never half a file that
    breaks the next start."""
    with _written_aside(path, "wb") as fh:
        fh.write(data if isinstance(data, (bytes, bytearray)) else data.encode("utf-8"))


def write_csv(path, cols, rows):
    """Write rows under cols, atomically; columns a row lacks are blank,
    columns it has beyond cols are left out. Rows go to the file as they come, so a large table
    is never held a second time as text."""
    with _written_aside(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
