#!/usr/bin/env python3
"""Turn appraisal PDFs into clean, addressable paragraphs and sentences.

Reads  data/raw/pdf/{doc_id}.pdf (read by src/wbg_portfolio/prepare/pdf_layout.py), data/raw/documents.csv
Writes data/raw/pdf_text/{doc_id}.txt (as read), data/appraisal/text/{doc_id}.txt (cleaned),
       data/appraisal/cache/{doc_id}.layout.json, data/appraisal/{paragraphs,sentences,
       rejected,document_parts}.csv, data/reports/clean.txt

Tables carry offsets, not text. A PDF that is missing, unreadable or a scan is
not cleaned and is reported. Each read is cached under parser_version(), which
covers the reader's constants and library versions: changing one re-reads every
PDF once.
"""
import argparse, hashlib, os, re, sys
from collections import Counter

from wbg_portfolio.shared.paths import data_root, file_sha256, where  # noqa: E402
from wbg_portfolio.shared import files  # noqa: E402
from wbg_portfolio.shared import control_panel, long_steps  # noqa: E402
from wbg_portfolio.shared.files import read_csv, sha_text, write_csv
from wbg_portfolio.prepare.pdf_layout import SECTION_TITLE_MAX_CHARS  # noqa: E402
from wbg_portfolio.prepare.text_rules import TOKEN, ROMAN, annex_match  # noqa: E402
from wbg_portfolio.prepare.document_projects import project_parts, project_at

# Which project each stretch of a document belongs to (document_projects.project_parts): one part holding
# the interface's listing, or a combined document split at its data sheets.
DOC_PART_COLS = ["doc_id", "part", "char_start", "char_end", "project_ids", "assigned_by",
                 "listed_project_ids"]
PARA_COLS = ["paragraph_id", "doc_id", "project_ids", "ordinal", "section_path",
             "section_title", "block", "char_start", "char_end", "n_tokens",
             "text_sha256", "page_from", "page_to", "parser",
             "for_model", "list_item", "table_id", "raw_start", "raw_end",
             "component_number", "component_name", "subcomponent_number",
             "subcomponent_name", "component_mentions"]
REJ_COLS = ["unit_id", "doc_id", "reason", "n_chars"]


# A PDF whose text layer holds fewer characters than this is a scan, not a document that can
# be read by layout.
PDF_MIN_CHARS = int(control_panel.require("paragraphs.pdf_min_chars"))
# A unit with fewer words than this is dropped (headings and section titles aside).
MIN_TOKENS = int(control_panel.require("paragraphs.min_words"))
# Footnotes are mostly references ('ITU. 2021. Global Cybersecurity Index 2020.'), which a
# sentence splitter can only cut into nonsense.
SENTENCE_BLOCKS = {"narrative", "annex"}
# What the embedding and the decision model are given: the body prose and its footnotes.
MODEL_BLOCKS = {"narrative", "annex", "footnote"}
# A footnote holding a link and fewer words than this is a bibliography entry.
CITATION_MAX_WORDS = int(control_panel.require("paragraphs.citation_max_words"))
# The PDF reader's own version: bump it when prepare/pdf_layout.py or prepare/text_rules.py change how a PDF
# is read in a way their constants do not show.
PARSER = "pdf-layout-3"


def citation_only(text, block):
    """A footnote that is a reference and a link, and nothing else: 'World
    Bank. 2021. Climate Risk Profile. [link]'. It is a bibliography entry, so it
    is kept for reading and left out of what the model is given."""
    if block != "footnote" or "[link]" not in text:
        return False
    return len(re.findall(r"[^\W\d_]{2,}", text.replace("[link]", ""))) < CITATION_MAX_WORDS


def write_if_changed(path, text):
    """Write a file only when its content differs, so a re-run touches nothing."""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            if fh.read() == text:
                return
    files.write_atomic(path, text)


SENT_COLS = ["sentence_id", "paragraph_id", "doc_id", "ordinal", "char_start",
             "char_end", "n_tokens", "text_sha256"]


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
                # Named by the module's own name under the package, as before the modules were
                # put in folders: the name is part of the layout cache's key, and moving a file
                # must not re-read every PDF.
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
    import json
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


def previous_hashes(path):
    """paragraph_id -> (text_sha256, parser) from the last run, if there was one."""
    return {r["paragraph_id"]: (r["text_sha256"], r.get("parser", "")) for r in read_csv(path)}


def translations(docs):
    """{doc_id: the English document's id} for every document that is another language's version of an
    English document of the same kind for one of the same projects. Such a document is not read: it
    would say everything the English one says a second time, as different sentences. A document with
    no English version is read as it is."""
    english = {}
    for d in docs:
        if (d.get("lang") or "").strip().lower() == "english":
            for p in d["project_ids"].split("|"):
                english.setdefault((p, d.get("doc_kind")), d["doc_id"])
    out = {}
    for d in docs:
        if (d.get("lang") or "").strip().lower() not in ("", "english"):
            twin = [english[(p, d.get("doc_kind"))] for p in d["project_ids"].split("|")
                    if (p, d.get("doc_kind")) in english]
            if twin:
                out[d["doc_id"]] = min(twin)
    return out


def check_reparse(paras, before):
    """(changed, gone) against the last run; stops when a paragraph's text moved under an unchanged parser."""
    unstable, changed, gone = [], 0, 0
    now = {p["paragraph_id"]: p for p in paras}
    for pid, (sha, parser) in before.items():
        p = now.get(pid)
        if p is None:
            gone += 1
        elif p["text_sha256"] != sha:
            if parser == p["parser"]:
                unstable.append(pid)
            else:
                changed += 1
    if unstable:
        raise SystemExit(
            f"{len(unstable)} paragraphs changed text with the parser unchanged, "
            f"e.g. {unstable[:3]}: the PDF read is not reproducible. Nothing written.")
    return changed, gone


def write_report(data, version, paras, rejected, sents, doc_parts, per_doc, not_cleaned, stats, changed, gone):
    """Write reports/clean.txt and return the paragraphs-by-block counter."""
    blocks = Counter(p["block"] for p in paras)
    sections = Counter(p["section_path"] for p in paras)
    with open(where(data, "reports", "clean.txt"), "w", encoding="utf-8") as fh:
        fh.write(f"parser: {version}\n")
        fh.write(f"documents cleaned: {len(per_doc)}\n")
        fh.write(f"documents not cleaned: {len(not_cleaned)}\n")
        for d, why in not_cleaned:
            fh.write(f"  {d}  {why}\n")
        moved = [r for r in doc_parts if r["assigned_by"] == "datasheet_other_operation"]
        fh.write(f"documents given to the operation their data sheet names: {len(moved)}\n")
        for r in moved:
            fh.write(f"  {r['doc_id']}  listed under {r['listed_project_ids']}, "
                     f"data sheet names {r['project_ids']}\n")
        fh.write(f"paragraphs kept:   {len(paras)}\n")
        fh.write(f"  given to the model (for_model): "
                 f"{sum(p['for_model'] == 'true' for p in paras)}\n")
        fh.write(f"paragraphs dropped:{len(rejected)}\n")
        fh.write(f"sentences:         {len(sents)}\n")
        fh.write(f"since the last run: {changed} paragraphs changed text under a new "
                 f"parser, {gone} no longer exist\n\n")
        fh.write("counters:\n")
        for k in sorted(stats):
            fh.write(f"  {k}: {stats[k]}\n")
        fh.write("\nby block:\n")
        for k, v in blocks.most_common():
            fh.write(f"  {v:>7}  {k}\n")
        fh.write("\ntop section paths:\n")
        for k, v in sections.most_common(30):
            fh.write(f"  {v:>7}  {k or '(none)'}\n")
        fh.write("\ndocuments with no narrative paragraphs:\n")
        for d, kind, total, kept, narr, pct in per_doc:
            if narr == 0:
                fh.write(f"  {d}  kind={kind}  spans={total} kept={kept}\n")
        low = sorted((pct, d, kind) for d, kind, t, kp, nr, pct in per_doc)
        fh.write("\ntext retention against the PDF's own text, lowest 15:\n")
        for pct, d, kind in low[:15]:
            fh.write(f"  {pct:5.1f}%  {d}  {kind}\n")
        if low:
            fh.write(f"  median {sorted(p for p, *_ in low)[len(low)//2]:.1f}%\n")
    return blocks


def print_warnings(per_doc, not_cleaned):
    """Say on the run's own output what read empty or was not read."""
    # An appraisal document read with no narrative at all gives the pipeline nothing to ask about:
    # its section headings were not recognised (or it is not in a language the reader handles). Said
    # here, on the run's own output, so it is seen without opening reports/clean.txt.
    empty = sorted(d for d, kind, _t, _k, narr, _p in per_doc if narr == 0 and kind in ("pad", "additional_financing"))
    if empty:
        print(f"  clean: {len(empty)} appraisal document(s) read with no narrative paragraph, so nothing in them "
              f"is searched or asked (reports/clean.txt lists them): {', '.join(empty[:20])}"
              + (" ..." if len(empty) > 20 else ""))
    by_reason = Counter(why.split(" of English document")[0].split(": ")[0] for _d, why in not_cleaned)
    if not_cleaned:
        print("  clean: not read: " + "; ".join(f"{n} {why}" for why, n in by_reason.most_common()))


def main():
    from wbg_portfolio.prepare import sentences
    from wbg_portfolio.prepare import component_tags
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=data_root())
    ap.add_argument("--workers", type=int, default=3,
                    help="PDF reading processes; the box has four cores")
    args = ap.parse_args()

    clean_dir = where(args.data, "text")
    for d in (clean_dir, where(args.data, "cache"), where(args.data, "reports"),
              where(args.data, "pdf_text")):
        os.makedirs(d, exist_ok=True)

    docs_path = where(args.data, "documents")
    if not os.path.exists(docs_path):
        raise SystemExit(f"clean: {docs_path} is missing; run src/wbg_portfolio/fetch/documents.py first")
    docs = read_csv(docs_path)
    twins = translations(docs)

    layouts = layout_cached(args.data, [d for d in docs if d["doc_id"] not in twins], args.workers)
    version = parser_version()
    paras_path = where(args.data, "appraisal", "paragraphs.csv")
    before = previous_hashes(paras_path)

    paras, rejected, sents, stats = [], [], [], Counter()
    doc_parts = []
    per_doc, not_cleaned = [], []
    # The text files are written only once every check below has passed, so a run that stops
    # writes nothing: the tables and the text files always belong to the same read.
    staged = []

    for n, doc in enumerate(docs, 1):
        did = doc["doc_id"]
        if did in twins:
            not_cleaned.append((did, f"translation ({doc.get('lang') or 'language not recorded'}) of English document {twins[did]}"))
            continue
        lay = layouts.get(did)
        if lay is None:
            not_cleaned.append((did, "no PDF"))
            continue
        text, spans, lstats, err, raw = lay
        if err:
            not_cleaned.append((did, f"unreadable: {err}"))
            continue
        if len(re.sub(r"\s", "", raw)) < PDF_MIN_CHARS:
            not_cleaned.append((did, "no text layer (a scan)"))
            continue
        for k, v in lstats.items():
            stats[k] += v
        clean = text
        staged.append((where(args.data, "pdf_text", f"{did}.txt"), raw))
        staged.append((os.path.join(clean_dir, f"{did}.txt"), clean))

        # Which project each stretch of the document belongs to: a combined appraisal
        # document is split at its data sheets (prepare/document_projects.py).
        parts = project_parts(clean, doc["project_ids"], doc.get("doc_kind"))
        for k, (start, end, owners, how) in enumerate(parts, 1):
            doc_parts.append({"doc_id": did, "part": k, "char_start": start,
                              "char_end": end, "project_ids": owners, "assigned_by": how,
                              "listed_project_ids": doc["project_ids"]})
        kept, doc_paras = 0, []
        tagger = component_tags.Tagger(letters=component_tags.document_letters(
            (clean[a:b], block) for a, b, _p, _t, block, *_ in spans))
        for ordinal, (a, b, path, title, block, p0, p1, meta) in enumerate(spans, 1):
            body = clean[a:b]
            pid = f"{did}:p{ordinal:05d}"
            comp, sub = tagger.see(body, block, path)
            ntok = len(TOKEN.findall(body))
            if ntok < MIN_TOKENS and block != "heading" \
                    and not (ROMAN.match(body) or annex_match(body)):
                rejected.append({"unit_id": pid, "doc_id": did,
                                 "reason": "too_short", "n_chars": len(body)})
                stats["too_short"] += 1
                continue
            src = meta.get("src") or ["", ""]
            doc_paras.append({
                "paragraph_id": pid, "doc_id": did,
                "project_ids": project_at(parts, a), "ordinal": ordinal,
                "section_path": path, "section_title": title[:SECTION_TITLE_MAX_CHARS], "block": block,
                "char_start": a, "char_end": b, "n_tokens": ntok,
                "text_sha256": sha_text(body),
                "page_from": p0, "page_to": p1, "parser": version,
                "for_model": str(block in MODEL_BLOCKS
                                 and not citation_only(body, block)).lower(),
                "list_item": str(bool(meta.get("list_item"))).lower(),
                "table_id": f"{did}:t{meta['table']:03d}" if "table" in meta else "",
                "raw_start": src[0], "raw_end": src[1],
                "component_number": comp,
                "component_name": tagger.comp_name if comp else "",
                "subcomponent_number": sub,
                "subcomponent_name": tagger.sub_name if sub else "",
                "component_mentions": "|".join(component_tags.mentions(body)),
            })
            kept += 1
            if block in SENTENCE_BLOCKS:
                for k, (sa, sb) in enumerate(sentences.split(body), 1):
                    st = body[sa:sb]
                    sents.append({
                        "sentence_id": f"{pid}:s{k:03d}", "paragraph_id": pid,
                        "doc_id": did, "ordinal": k,
                        "char_start": a + sa, "char_end": a + sb,
                        "n_tokens": len(TOKEN.findall(st)),
                        "text_sha256": sha_text(st),
                    })
        paras.extend(doc_paras)
        # Retention: how much of the PDF's text survives cleaning.
        rn = len(re.sub(r"\s", "", raw))
        cn = len(re.sub(r"\s", "", clean))
        per_doc.append((did, doc["doc_kind"], len(spans), kept,
                        sum(1 for s in spans if s[4] == "narrative"),
                        100.0 * cn / rn if rn else 0.0))
        if n % 25 == 0:
            print(f"  ...{n}/{len(docs)} documents, {len(paras)} paragraphs", flush=True)

    # A shared regional document serves several projects.
    dupes = [k for k, v in Counter(p["paragraph_id"] for p in paras).items() if v > 1]
    if dupes:
        raise SystemExit(
            f"{len(dupes)} duplicate paragraph_id values, e.g. {dupes[:3]}. "
            "documents.csv must hold one row per doc_id, with project_ids pipe-delimited.")

    changed, gone = check_reparse(paras, before)

    for path, body in staged:
        write_if_changed(path, body)
    doc_parts.sort(key=lambda r: (r["doc_id"], r["part"]))
    for name, rows, cols in (("paragraphs.csv", paras, PARA_COLS),
                             ("rejected.csv", rejected, REJ_COLS),
                             ("sentences.csv", sents, SENT_COLS),
                             ("document_parts.csv", doc_parts, DOC_PART_COLS)):
        write_csv(where(args.data, "appraisal", name), cols, rows)

    blocks = write_report(args.data, version, paras, rejected, sents, doc_parts, per_doc,
                          not_cleaned, stats, changed, gone)

    print(f"\n{len(paras)} paragraphs, {len(sents)} sentences from {len(per_doc)} documents "
          f"({len(rejected)} dropped; {len(not_cleaned)} documents not cleaned)")
    print("  blocks: " + "  ".join(f"{k}={v}" for k, v in blocks.most_common()))
    print_warnings(per_doc, not_cleaned)
    return 0


if __name__ == "__main__":
    sys.exit(long_steps.exit_status(main()))
