"""Read each PDF by layout, and keep each read under the parser's version.

Reads  data/raw/pdf/{doc_id}.pdf (read by prepare/pdf_layout.py)
Writes data/appraisal/cache/{doc_id}.layout.json

parser_version() covers the reader's constants and library versions: changing one re-reads every
PDF once. The tables built from the reads are in prepare/paragraphs.py.
"""
import hashlib, json, os, re

from wbg_portfolio.shared import files, long_steps
from wbg_portfolio.shared.paths import file_sha256, where

# The PDF reader's own version: bump it when prepare/pdf_layout.py or prepare/text_rules.py change how a PDF
# is read in a way their constants do not show.
PARSER = "pdf-layout-3"



def _canon(value):
    """A constant as a stable string: patterns by text and flags, sets sorted."""
    if isinstance(value, re.Pattern):
        return f"re({value.pattern!r},{value.flags})"
    if isinstance(value, (set, frozenset)):
        return "{" + ",".join(sorted(_canon(v) for v in value)) + "}"
    if isinstance(value, dict):
        return "{" + ",".join(f"{_canon(k)}:{_canon(v)}" for k, v in
                              sorted(value.items(), key=lambda kv: repr(kv[0]))) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_canon(v) for v in value) + "]"
    return repr(value)


def heuristics(*modules):
    """{module.NAME: canonical value} of the upper-case module constants that
    shape the PDF read."""
    out = {}
    for m in modules:
        for k, v in vars(m).items():
            if re.fullmatch(r"[A-Z][A-Z0-9_]*", k) and \
                    isinstance(v, (int, float, str, tuple, list, dict, set, frozenset, re.Pattern)):
                # The name is part of the layout cache's key and is fixed as wbg_portfolio.<module>,
                # whatever folder the file is in, so moving a file does not re-read every PDF.
                out[f"wbg_portfolio.{m.__name__.rsplit('.', 1)[-1]}.{k}"] = _canon(v)
    return out


def parser_version():
    """The PDF reader's identity: PARSER, a checksum of the constants of
    prepare/pdf_layout.py and prepare/text_rules.py, and the pdfplumber and pdfminer versions.
    It keys the layout cache and is recorded on every row, so a changed
    heuristic or library re-reads every PDF once, and an edit elsewhere does not."""
    import pdfminer
    import pdfplumber
    from wbg_portfolio.prepare import pdf_layout
    from wbg_portfolio.prepare import text_rules
    consts = heuristics(pdf_layout, text_rules)
    h = hashlib.sha256("\n".join(f"{k}={consts[k]}" for k in sorted(consts)).encode())
    return (f"{PARSER}-{h.hexdigest()[:10]}/pdfplumber-{pdfplumber.__version__}"
            f"/pdfminer-{pdfminer.__version__}")


def _layout_job(path):
    """Read one PDF by layout (run in a child process, long_steps.limited)."""
    import pdfplumber
    from wbg_portfolio.prepare import pdf_layout
    raw = []
    with pdfplumber.open(path) as pdf:
        text, spans, stats = pdf_layout.extract(pdf, raw)
    return text, [list(s) for s in spans], dict(stats), raw[0]


def layout_cached(data, docs, workers):
    """{doc_id: (text, spans, stats, error, raw)} for every document with a PDF;
    raw is the PDF's text as read, before cleaning.

    Each PDF is read in a child process with a time limit (long_steps.limited, long_steps.pdf_seconds),
    up to `workers` at once, and its read is cached as soon as it finishes, so a stop keeps
    every PDF already read. A PDF that cannot be read or is not read in time is reported with
    its error and tried again on the next run; a steady "n of total" line is logged."""
    version = parser_version()
    out, todo = {}, []
    for doc in docs:
        pdf = where(data, "pdf", f"{doc['doc_id']}.pdf")
        if not os.path.exists(pdf):
            continue
        sha = doc.get("pdf_sha256") or file_sha256(pdf, remember=False)
        cache = where(data, "cache", f"{doc['doc_id']}.layout.json")
        if os.path.exists(cache):
            try:
                with open(cache, encoding="utf-8") as fh:
                    c = json.load(fh)
            except ValueError:
                c = {}                             # unreadable: read the PDF again
            if c.get("pdf_sha256") == sha and c.get("parser") == version:
                out[doc["doc_id"]] = (c["text"], c["spans"], c["stats"], c.get("error", ""),
                                      c.get("raw", ""))
                continue
        todo.append((doc["doc_id"], pdf, sha, cache))
    if todo:
        long_steps.say(f"  reading {len(todo)} PDFs with {workers} workers ({len(out)} cached)")
        progress = long_steps.Progress("  clean: PDFs read", len(todo))
        for (did, pdf, sha, cache), got, err in long_steps.limited(
                lambda t: _layout_job(t[1]), todo, lambda t: long_steps.pdf_seconds(t[1]), workers):
            if err:
                # Not cached: a failed read may be the box, not the PDF (memory, a half-
                # written file), and is tried again.
                out[did] = ("", [], {}, err, "")
                progress.skip(did, err[:120])
                continue
            text, spans, stats, raw = got
            out[did] = (text, spans, stats, "", raw)
            files.write_atomic(cache, json.dumps({"pdf_sha256": sha, "parser": version, "text": text,
                                                   "spans": spans, "stats": stats, "raw": raw}))
            progress.step(did)
        progress.end()
    return out
