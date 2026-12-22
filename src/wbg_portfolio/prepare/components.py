"""Collect each project's components.

Reads  data/raw/documents.csv, data/appraisal/paragraphs.csv and text/,
       data/raw/pdf/{doc_id}.pdf (only the pages holding a component table)
Writes data/appraisal/components.csv (one row per component or sub-component, per
       document and source: datasheet, restructuring or heading),
       data/reports/components.txt

Sources are not reconciled here. The tables are read by prepare/component_tables.py, the
headings with the rules of prepare/component_tags.py, which also tags each paragraph with its
component.
"""
import argparse, csv, hashlib, json, os, re, sys
from collections import Counter, defaultdict

from wbg_portfolio.prepare import component_tables, component_tags
from wbg_portfolio.prepare.component_tables import read_table_pages, to_millions
from wbg_portfolio.prepare.document_projects import project_at, project_parts
# pdf_layout.py is frozen (its constants key the PDF cache), so its private name is imported as it is.
from wbg_portfolio.prepare.pdf_layout import _title_line
from wbg_portfolio.shared import files, long_steps
from wbg_portfolio.shared.files import write_csv
from wbg_portfolio.shared.join_keys import name_key, number_key, same_component, uses_roman
from wbg_portfolio.shared.paths import data_root, file_sha256, where


def _reader_version():
    """The table reader's identity: the code that reads a table and its headings, the text rules,
    the setting that decides a figure's unit (component.dollars_from) and the pdfplumber version,
    which decides how a table is read."""
    import pdfplumber
    here = os.path.dirname(os.path.abspath(__file__))
    h = hashlib.sha256()
    for name in ("components.py", "component_tables.py", "component_tags.py", "text_rules.py"):
        with open(os.path.join(here, name), "rb") as fh:
            h.update(fh.read())
    h.update(f"dollars_from={component_tables.DOLLARS_FROM}".encode())
    h.update(pdfplumber.__version__.encode())
    return h.hexdigest()[:10]


READER_VERSION = _reader_version()


# name_key (join_keys.name_key) is what the same component shares across documents and with
# procurement: a paragraph and a package under one component meet on it even when a
# restructuring renumbered it.
COMP_COLS = ["project_ids", "doc_id", "doc_kind", "disclosure_date", "source", "level",
             "number", "name", "name_key", "cost_usd_m", "cost_before_usd_m", "action",
             "page"]


US_DOLLARS = {"us$", "usd", "$"}


def heading_cost(cost):
    """US$ millions of the cost in a heading ('(US$5.5 million)', '(US$58,000,000)'), read as a
    table's cost is (to_millions); '' when there is none, when it is not a number, or when the
    heading gives another currency, which is never stored as US dollars."""
    if cost is None or cost.group("currency").lower() not in US_DOLLARS:
        return ""
    try:
        v = float(cost.group("amount").replace(",", "").rstrip("."))
    except ValueError:
        return ""
    unit = (cost.group("unit") or "").lower()
    if unit == "billion":
        return f"{v * 1000:.2f}"
    return to_millions(v)


def read_headings(rows, text):
    """Components and sub-components from body headings in Section II and the
    annexes."""
    out, seen = [], set()
    letters = component_tags.document_letters((text[int(r["char_start"]):int(r["char_end"])], r["block"]) for r in rows)
    for r in rows:
        s = text[int(r["char_start"]):int(r["char_end"])]
        if r["block"] != "heading":
            # A title that leads in a list ('Component 3: Growing the Digital Economy. The
            # proposed changes include:' then its items) heads the paragraph that holds the
            # list: its first line is read.
            first = s.split("\n", 1)[0]
            if r["block"] not in ("narrative", "annex") or first == s \
                    or not _title_line(first):
                continue
            s = first
        m = component_tags.comp_match(s)
        if m and component_tags.is_letter(m.group(1)) and m.group(1).upper() not in letters:
            m = None
        level, number, name = None, None, None
        if m:
            level, number, name = "component", m.group(1), m.group(2)
        else:
            # 'Sub-component 2.1: ...' always; a bare '2.1 Title' only once component 2 has
            # been seen, else it is a numbered section.
            m = component_tags.sub_word_match(s)
            if m and component_tags.is_letter(m.group(1)) and m.group(1).upper() not in letters:
                m = None
            if not m:
                m = component_tags.sub_bare_match(s)
                if m and ("component", m.group(1)) not in seen:
                    m = None
            if m:
                level, number, name = "subcomponent", f"{m.group(1)}.{m.group(2)}", m.group(3)
        if not level or (level, number) in seen:
            continue
        # A results indicator numbered like a component ("2. Number of servers planned ...")
        # is not one, nor an exchange rate read as a sub-component number ("5.72 BRL =
        # US$1").
        if re.match(r"(?:Number|Percentage|Share|Proportion)\s+of\b", name, re.I) \
                or "=" in name:
            continue
        seen.add((level, number))
        value = heading_cost(component_tags.COST_IN_TEXT.search(name))
        name = component_tags.COST_IN_TEXT.split(name)[0].strip(" :-–(")
        out.append({"level": level, "number": number, "name": name,
                    "cost_usd_m": value, "action": "", "page": r["page_from"]})
    return out



def number_by_name(rows):
    """Number the rows of a table that printed no numbers (row order may differ
    from the project's): each takes the number the project's headings and numbered
    tables give the same name, preferring the same document; else its position, or
    the smallest number free. Printed numbers are left alone."""
    by_doc = defaultdict(list)
    for r in rows:
        by_doc[(r["doc_id"], r["project_ids"])].append(r)
    for (did, owners), rs in by_doc.items():
        table = [r for r in rs if r.get("source") in ("datasheet", "restructuring")
                 and r.get("level", "component") == "component" and r["number"]
                 and r.get("number_printed") is False]
        if not table:
            continue
        known = []          # (rank, name_key, number): this document first
        for r in rows:
            if r.get("level", "component") == "component" and r["number"] \
                    and set(r["project_ids"].split("|")) & set(owners.split("|")) \
                    and (r.get("source") == "heading" or r.get("number_printed")):
                known.append((0 if r["doc_id"] == did else 1, r["name_key"], r["number"]))
        known.sort()
        taken, unmatched = set(), []
        for r in table:
            hit = next((n for _, k, n in known if same_component(r["name_key"], k)), None)
            if hit and hit not in taken:
                r["number"] = hit
                taken.add(hit)
            else:
                unmatched.append(r)
        for r in unmatched:
            if r["number"] in taken:
                r["number"] = str(next(i for i in range(1, 100) if str(i) not in taken))
            taken.add(r["number"])



def _documents(data, docs, paras):
    """For each document and each operation it covers (a combined document is split at its data
    sheets, document_projects.project_parts): (doc id, document row, its paragraph rows, its cleaned text,
    the parts, the row base, the operation's project ids, the pages holding a component table,
    the cache key of that read, the PDF's path)."""
    for did in sorted(docs):
        doc = docs[did]
        rows = paras.get(did, [])
        clean_path = where(data, "text", f"{did}.txt")
        if not rows or not os.path.exists(clean_path):
            continue
        with open(clean_path, encoding="utf-8") as fh:
            text = fh.read()
        base = {"doc_id": did, "doc_kind": doc["doc_kind"],
                "disclosure_date": doc["disclosure_date"]}
        parts = project_parts(text, doc["project_ids"], doc.get("doc_kind"))
        # Pages holding a component table, found in the cleaned text so the PDF is opened
        # only at those pages.
        starts = sorted((int(r["char_start"]), int(r["page_from"] or 0)) for r in rows)
        pages_by_part = defaultdict(set)
        for m in re.finditer(r"component\s*name|current component", text, re.I):
            before = [pg for s, pg in starts if s <= m.start()]
            if before and before[-1]:
                pages_by_part[project_at(parts, m.start())].add(before[-1])
        pdf_path = where(data, "pdf", f"{did}.pdf")
        sha = doc.get("pdf_sha256") or (file_sha256(pdf_path, remember=False)
                                        if os.path.exists(pdf_path) else "")
        for owners in dict.fromkeys(p[2] for p in parts):
            pages = sorted(pages_by_part.get(owners, ()))
            # Keyed on the PDF, the pages searched and the reader's code and settings
            # (READER_VERSION), so a change to any of them reads the tables again.
            key = ":".join([sha, ",".join(map(str, pages)), READER_VERSION])
            yield did, doc, rows, text, parts, base, owners, pages, key, pdf_path



def _read_inputs(data):
    """(documents by id, paragraph rows by document id)."""
    with open(where(data, "documents"), newline="", encoding="utf-8") as fh:
        docs = {r["doc_id"]: r for r in csv.DictReader(fh)}
    paras = defaultdict(list)
    with open(where(data, "appraisal", "paragraphs.csv"), newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            paras[r["doc_id"]].append(r)
    return docs, paras


def _read_new_tables(data, docs, paras, cache, cache_path):
    """Read the component tables the cache lacks, each in a child process with a time limit
    (long_steps.limited); the cache is written as each is read, so a stop keeps them. A read that
    fails or runs out of time finds nothing this run and is tried again next run; returns
    [(doc id, why)] of those, for the report."""
    todo = {}
    for did, *_, pages, key, pdf_path in _documents(data, docs, paras):
        if pages and os.path.exists(pdf_path) and key not in cache:
            todo.setdefault(key, (pdf_path, pages, did))
    skipped = []
    progress = long_steps.Progress("components: PDF tables read", len(todo))
    for key, found, err in long_steps.limited(lambda k: read_table_pages(*todo[k][:2]), sorted(todo),
                                              lambda k: long_steps.pdf_seconds(todo[k][0])):
        if err:
            progress.skip(todo[key][2], err[:120])
            skipped.append((todo[key][2], err[:120]))
            continue
        cache[key] = found
        files.write_atomic(cache_path, json.dumps(cache, sort_keys=True))
        progress.step()
    progress.end()
    return skipped


def _collect(data, docs, paras, cache):
    """(component rows of every document, counts by source, the cache reads this corpus uses)."""
    out, stats, used = [], Counter(), {}
    for did, doc, rows, text, parts, base, owners, pages, key, pdf_path in _documents(data, docs, paras):
        found = []
        if pages and os.path.exists(pdf_path):
            found = cache.get(key, [])
            if key in cache:
                used[key] = found
        for c in found:
            c = dict(c, name=component_tags.clean_name(c["name"]) or c["name"])
            out.append(dict(base, project_ids=owners, level="component", **c))
            stats[f"rows_{c['source']}"] += 1
        if found:
            stats[f"docs_{found[0]['source']}"] += 1
        part_rows = [r for r in rows if project_at(parts, int(r["char_start"])) == owners]
        heads = read_headings(part_rows, text)
        heads = [dict(c, name=component_tags.clean_name(c["name"])) for c in heads]
        heads = [c for c in heads if c["name"]]
        for c in heads:
            out.append(dict(base, project_ids=owners, source="heading", **c))
        if heads:
            stats["docs_heading"] += 1
    return out, stats, used


def _write_report(data, docs, out, stats, skipped):
    """data/reports/components.txt; returns (projects with components, all projects)."""
    projects = defaultdict(set)
    for r in out:
        for p in r["project_ids"].split("|"):
            projects[p].add(r["source"])
    all_projects = {p for d in docs.values() for p in d["project_ids"].split("|")}
    with open(where(data, "reports", "components.txt"), "w", encoding="utf-8") as fh:
        fh.write(f"component rows: {len(out)}\n")
        for k in sorted(stats):
            fh.write(f"  {k}: {stats[k]}\n")
        fh.write(f"\nprojects with components from any source: {len(projects)} of "
                 f"{len(all_projects)}\n")
        by = Counter("+".join(sorted(v)) for v in projects.values())
        for k, v in by.most_common():
            fh.write(f"  {v:>4}  {k}\n")
        fh.write("\nprojects with none:\n")
        for p in sorted(all_projects - set(projects)):
            kinds = Counter(d["doc_kind"] for d in docs.values() if p in d["project_ids"].split("|"))
            fh.write(f"  {p}  {dict(kinds)}\n")
        fh.write(f"\ntables not read this run (tried again next run): {len(skipped)}\n")
        for did, why in sorted(skipped):
            fh.write(f"  {did}  {why}\n")
    return projects, all_projects


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=data_root())
    args = ap.parse_args()

    docs, paras = _read_inputs(args.data)
    # Page lookups are cached per document against the PDF checksum.
    cache_path = where(args.data, "cache", "components_cache.json")
    try:
        with open(cache_path, encoding="utf-8") as fh:
            cache = json.load(fh)
    except FileNotFoundError:
        cache = {}
    except (OSError, ValueError) as err:
        print(f"component cache {cache_path} is unreadable ({err}); every component table is read again")
        cache = {}
    skipped = _read_new_tables(args.data, docs, paras, cache, cache_path)
    out, stats, used = _collect(args.data, docs, paras, cache)

    # The cache keeps only the reads this corpus uses, so it does not grow with every change.
    files.write_atomic(cache_path, json.dumps(used, sort_keys=True))

    for r in out:
        r["name_key"] = name_key(r["name"])
    number_by_name(out)
    roman = {}
    for r in out:
        roman.setdefault((r["doc_id"], r["project_ids"]), []).append(r["number"])
    roman = {k: uses_roman(v) for k, v in roman.items()}
    out.sort(key=lambda r: (r["doc_id"], r["project_ids"], r["source"], r["level"],
                            number_key(r["number"], roman[(r["doc_id"], r["project_ids"])])))
    write_csv(where(args.data, "appraisal", "components.csv"), COMP_COLS, out)
    projects, all_projects = _write_report(args.data, docs, out, stats, skipped)
    print(f"{len(out)} component rows; {len(projects)} of {len(all_projects)} projects covered")
    return 0


if __name__ == "__main__":
    sys.exit(long_steps.exit_status(main()))
