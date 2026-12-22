"""The text embedded for each search unit: cut from the cleaned file by its offsets, checked against the
checksum recorded at cleaning, with its list lead-in (and with --context section its section and
component) in front. src/wbg_portfolio/search/embed.py sends these texts and caches their vectors."""
import hashlib

from wbg_portfolio.shared.paths import where
from wbg_portfolio.search import units


def context_prefix(row, paras):
    """The 'section' design's prefix for a unit, from its paragraph's row."""
    p = paras.get(row.get("paragraph_id", row.get("unit_id")), {})
    parts = []
    if p.get("section_title"):
        parts.append(f"Section: {p['section_title'].strip()}.")
    name = (p.get("subcomponent_name") if row.get("subcomponent_number") else "") or \
        p.get("component_name") or ""
    if name:
        parts.append(f"Component: {name.strip()}.")
    return " ".join(parts)


def resolve(data_dir, rows, max_chars, id_field="unit_id", context="none", paras=None):
    """Unit text pulled back out of the clean files by offset, with the hash recorded at cleaning time
    re-checked against it. A text over max_chars (embed.max_text_chars) stops the run: it is never cut."""
    cache, order, unique, empty = {}, [], {}, []
    for row in rows:
        did = row["doc_id"]
        if did not in cache:
            path = where(data_dir, "text", f"{did}.txt")
            with open(path, encoding="utf-8") as fh:
                cache[did] = fh.read()
        body = cache[did][int(row["char_start"]):int(row["char_end"])]
        sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
        if sha != row["text_sha256"]:
            raise SystemExit(
                f"embed: {row[id_field]} does not match its recorded hash.\n"
                f"  paragraphs.csv and data/appraisal/text/ have diverged - re-run "
                f"src/wbg_portfolio/prepare/paragraphs.py before embedding.")
        if not body.strip():
            empty.append(row[id_field])
            continue
        # A list item is embedded with the sentence that introduces its list
        # (units.lead_ins), so '(b) towers;' carries what the towers are for.
        if row.get("lead_in_start"):
            lead = cache[did][int(row["lead_in_start"]):int(row["lead_in_end"])]
            body = lead + "\n" + body
        if context == "section":
            prefix = context_prefix(row, paras or {})
            if prefix:
                body = prefix + "\n" + body
        sha = hashlib.sha256(body.encode("utf-8")).hexdigest()   # of the text embedded
        if len(body) > max_chars:
            raise SystemExit(
                f"embed: {row[id_field]} is {len(body):,} characters, over "
                f"the {max_chars:,} ceiling. Truncating would cache a vector "
                f"under the hash of text it does not describe; fix the cleaner.")
        order.append((row[id_field], sha))
        unique.setdefault(sha, body)
    return order, unique, empty


def rows_to_embed(data, limit, log):
    """The search units that are neither left out nor a copy of another, each with the units that
    copy it; the first `limit` with --limit."""
    every = units.search_units(data)
    dupes = units.copies(every)
    rows = [dict(u, copies="|".join(dupes.get(u["unit_id"], [])))
            for u in every if not u["left_out"] and not u["copy_of"]]
    why = {}
    for u in every:
        if u["left_out"]:
            why[u["left_out"]] = why.get(u["left_out"], 0) + 1
    log(f"left out:        {sum(why.values()):,} ("
        + (", ".join(f"{k} {n:,}" for k, n in sorted(why.items())) or "none")
        + f"), {sum(1 for u in every if u['copy_of']):,} copies of another unit")
    return rows[:limit] if limit else rows
