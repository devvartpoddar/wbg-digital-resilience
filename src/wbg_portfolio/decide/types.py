"""A measure's types: the finer kind of commitment inside a measure (docs/method/measures.md).

  propose       where the written types leave a gap, the chat model proposes types (marked OTH)
  types         every committed, digital unit x the measure's listed types (and the OTH types
                the gap step proposed): fit (yes, unsure, no)
  place_types   a sentence no type reached on its own is placed under one, or a new one
  types_of, type_places, type_winners   how a rule reads them"""
import csv, json, os, random, re
from collections import defaultdict

from wbg_portfolio.decide import ask, kept, scores
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.shared import control_panel, labels
from wbg_portfolio.shared import http
from wbg_portfolio.shared.paths import where


def types_of(conn, corpus, name):
    """{unit_id: {type_id: posterior}} of a measure's type scores."""
    tq = Q.type_questions(name)
    qshas = {t: Q.sha(q) for ts in tq.values() for t, q in ts.items()}
    p = scores.posterior(conn, "type", name, qshas, corpus.vector)
    out = defaultdict(dict)
    for lset, tid, uid, score in scores.scores(conn, "type", name, light=True):
        out[uid][tid] = p(tid, uid, score)
    return out


def type_places(conn, name):
    """{unit_id: type_id} of the sentences the chat model placed under one type of a measure
    (kind type_place; types.place_types): only a sentence no type reached on its own is asked, and
    one answered "none" is left out."""
    return {uid: t for (uid, _), t in scores.choices(conn, "type_place", name).items() if t != Q.NO_TYPE_FITS}


def type_winners(probs):
    """The types that count, likeliest first: the listed types at
    floor.types (every one with types.multiple, else the best); the OTH
    types only where no listed type counts."""
    fl, multiple = float(control_panel.require("floor.types")), control_panel.flag("types.multiple")
    pick = lambda d: sorted((t for t, q in d.items() if q >= fl), key=lambda t: (-d[t], t))
    win = pick({t: q for t, q in probs.items() if not t.startswith(Q.OTH)})
    if not win:
        win = pick({t: q for t, q in probs.items() if t.startswith(Q.OTH)})
    return win if multiple else win[:1]


MAX_UNITS = int(control_panel.require("types.propose_max_sentences"))   # sentences one type proposal reads
PROPOSE_PROMPT = """You are helping an analyst sort sentences from World Bank project appraisal documents.
Every sentence below was judged to commit the project to the measure "{name}", defined as: {definition}

Propose the distinct TYPES of this measure that these sentences show. Rules:
- Between 2 and {max_types} types. Fewer, well-separated types are better than many overlapping ones.
- A type is defined by WHAT is done and FOR WHAT, not by which country or project.
- Each type: a short id (lowercase, underscores), a name of at most six words, a one-sentence definition an analyst could apply to a new sentence, and the numbers of up to three example sentences.
- Do not invent types the sentences do not show. Do not add an "other" type.

Answer with JSON only, no prose: {{"types": [{{"type_id": "...", "type_name": "...", "definition": "...", "examples": [1, 2]}}]}}

Sentences:
{units}
"""
GAP_PROMPT = """You are helping an analyst sort sentences from World Bank project appraisal documents.
Every sentence below was judged to commit the project to the measure "{name}", defined as: {definition}
The measure's existing types are:
{existing}
None of these types fits the sentences below. Propose NEW types that these sentences show and the existing types do not cover. Rules:
- A new type must not restate or overlap an existing type.
- Define a type by WHAT the project does. Do not define it by the asset or facility it concerns (towers, data centres, schools, clinics), by whether it is a project-wide requirement or a single investment, or by another climate measure.
- Stay within the measure's definition; do not widen it.
- Propose a type only if at least {min_units} sentences show it; at most {max_types} types. If none qualifies, answer with an empty list.
- Each type: a short id (lowercase, underscores), a name of at most six words, a one-sentence definition an analyst could apply to a new sentence, and the numbers of up to three example sentences.

Answer with JSON only, no prose: {{"types": [{{"type_id": "...", "type_name": "...", "definition": "...", "examples": [1, 2]}}]}}

Sentences:
{units}
"""


# ---------------------------------------------------------------- types

def generate(conn, prompt, api_key, dry_run, stage="types:generate", label_set="", log=print):
    """A generative answer to one prompt (a type proposal, a gap proposal, a scratch expansion), asked
    through the chat asker like every chat question: the chat model (second.model), the same answer
    store (keyed on the prompt and the model), the spend cap and ledger, an empty reply asked again. Its
    own request size (chat.GENERATE_REQUEST), so a long proposal is never cut. Returns the text; None on
    a dry run with nothing stored; http.Transport when the request failed or was refused."""
    from wbg_portfolio.decide import chat
    mdl = chat.model()
    state, q = {"prompt": prompt}, {"type": "generate", "model": mdl}
    got, st = chat.ask(conn, [("g", state, q)], stage=stage, label_set=label_set, api_key=api_key,
                       dry_run=dry_run, workers=1, log=log, mdl=mdl, request=chat.GENERATE_REQUEST)
    if "g" in got:
        return got["g"]["text"]
    if dry_run:
        return None
    raise http.Transport("; ".join(st["failures"][:1]) or "the provider refused it or gave no usable reply")


def parse_types(text, allow_empty=False):
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        types = json.loads(m.group(0))["types"] if m else None
    except (ValueError, KeyError, TypeError):
        types = None
    if types is None:
        raise http.Transport(f"completion is not the expected JSON: {(text or '')[:200]}")
    out = []
    for t in types:
        if not all(k in t for k in ("type_id", "type_name", "definition")):
            raise http.Transport(f"a type lacks a field: {t}")
        out.append({"type_id": re.sub(r"[^a-z0-9_]+", "_", str(t["type_id"]).lower()).strip("_"),
                    "type_name": " ".join(str(t["type_name"]).split()),
                    "definition": " ".join(str(t["definition"]).split())})
    if not out and not allow_empty:
        raise http.Transport("no types proposed")
    return out


def oth_path(data, name):
    return where(data, "types", f"{name}_oth_types.csv")


def propose(conn, data, corpus, name, *, api_key="", dry_run=False, log=print, max_types=8, projects=None):
    """For a measure with no type list a person wrote: propose one from its
    committed sentences and write it as data/types/<set>_types.csv (the list
    until a person writes analysis/labels/<set>_types.csv). A run over named projects
    proposes nothing (a list is the cohort's, never one project's) and asks nothing."""
    if os.path.exists(os.path.join(labels.folder(name), f"{name}_types.csv")):
        return "person's list"
    if projects:
        log(f"{name}: a run over named projects proposes no types; the list already written is used")
        return None
    labs, _ = Q.load(name)
    units = kept.committed_digital_units(conn, corpus, [name])
    if not units:
        log(f"{name}: no committed unit; no types proposed")
        return None
    rng = random.Random(f"{name}:propose")
    chosen = sorted(rng.sample(units, MAX_UNITS)) if len(units) > MAX_UNITS else units
    listing = "\n".join(f"{i}. {' '.join(corpus.texts[u].split())}" for i, u in enumerate(chosen, 1))
    prompt = PROPOSE_PROMPT.format(name=labs[0]["name"], definition=labs[0]["definition"], max_types=max_types,
                                   units=listing)
    try:
        text = generate(conn, prompt, api_key, dry_run, label_set=name, log=log)
    except http.Transport as exc:
        log(f"{name}: proposal request failed ({str(exc)[:120]}); no types proposed")
        return None
    if text is None:
        log(f"{name}: one proposal call to the chat model to make; --dry-run: nothing asked")
        return None
    try:
        found = parse_types(text)
    except http.Transport as exc:
        log(f"{name}: the proposal is not usable ({str(exc)[:120]}); no types proposed")
        return None
    rows = [{"measure_id": name, "type_id": t["type_id"], "type_name": t["type_name"],
             "definition": t["definition"], "active": "true", "source": "proposed"} for t in found]
    path = where(data, "types", f"{name}_types.csv")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    os.replace(path + ".part", path)
    log(f"{name}: {len(rows)} types proposed -> {path}")
    return path


def types(conn, data, corpus, name, *, model=Q.MODEL, api_key="", dry_run=False, workers=ask.WORKERS,
          log=print, projects=None):
    """Every committed, digital unit asked each listed type's fit
    question; the units no listed type reaches at floor.types asked the OTH
    types (re-proposed first when types.gaps is on). Writes kind 'type'. With projects, only
    those projects' sentences are asked and only their rows replaced, and no OTH type is
    proposed (the proposals already written are asked)."""
    tq = Q.type_questions(name)
    units = [u for u in kept.committed_digital_units(conn, corpus, [name]) if corpus.in_scope(u, projects)]
    scope = {r["unit_id"] for r in corpus.index if corpus.in_scope(r["unit_id"], projects)} if projects else None
    labs, _ = Q.load(name)
    lab = labs[0]
    approved = tq.get(lab["id"], {})
    if not approved:
        log(f"{name}: no types listed (no person's list and no proposed list yet); skipped")
        return None
    items = [(u, corpus.state(u), approved) for u in units]
    log(f"types {name}: {len(units):,} committed units x {len(approved)} types")
    got = scores.answers(conn, model, items, f"types:{name}", name, api_key, dry_run, workers, log, data)
    if got is None:
        return None
    units = [u for u in units if u in got]               # an item the provider refused is left out
    fl = float(control_panel.require("floor.types"))
    none = [u for u in units if not any(Q.score(a, fit=True) >= fl for a in got[u].values())]
    # the OTH types a gap proposal wrote (the type loop's own, source "loop", are placement-only:
    # they are kept in the file and never asked here, so a second run asks what the first did)
    rows = Q.oth_types(name, data)
    oth, proposed = [t for t in rows if t.get("source") != LOOP], None
    if not projects and control_panel.flag("types.gaps") and len(none) >= int(control_panel.require("types.gap_min_units")):
        listed = [{"id": t["type_id"], "name": t["type_name"], "definition": t["definition"]}
                  for t in sorted(labels.load_types(name), key=lambda t: t["type_id"])]
        found = _propose_oth(conn, corpus, name, lab, none, listed, "gap", f"{name}:gaps", api_key, log)
        if found is not None:
            oth, proposed = found, len(found)
            _write_oth(data, name, oth + [t for t in rows if t.get("source") == LOOP])
    oth_q = {t["type_id"]: Q.type_question(lab, t) for t in oth if t.get("label_id", lab["id"]) == lab["id"]}
    got2 = {}
    if oth_q and none:
        got2 = scores.answers(conn, model, [(u, corpus.state(u), oth_q) for u in none], f"types:{name}:oth", name,
                    api_key, False, workers, log, data)
        if got2 is None:
            return None
    rows = []
    for u in units:
        for tid, a in got[u].items():
            rows.append(scores.row("type", name, tid, u, corpus.state(u), approved[tid], a))
        for tid, a in got2.get(u, {}).items():
            rows.append(scores.row("type", name, tid, u, corpus.state(u), oth_q[tid], a))
    scores.write_scoped(conn, "type", name, rows, scope)
    log(f"  {len(rows):,} type scores written; {len(none):,} units no listed type reaches"
        + (f"; {proposed} OTH type(s) proposed" if proposed is not None else
           f"; {len(oth)} OTH type(s) kept from earlier"))
    return len(rows)

# ---------------------------------------------------------------- the type loop

OTH_COLS = ["measure_id", "label_id", "type_id", "type_name", "definition", "active", "source"]
LOOP = "loop"           # the source of an OTH type the type loop proposed (a gap proposal's is "gap")


def _write_oth(data, name, rows):
    """The measure's OTH file, written whole: the one place it is written."""
    path = oth_path(data, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=OTH_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows([{c: r.get(c, "") for c in OTH_COLS} for r in rows])
    os.replace(path + ".part", path)


def _propose_oth(conn, corpus, name, lab, units, listed, source, seed, api_key, log):
    """OTH types proposed from sentences no type of `listed` ([{id, name, definition}]) fits: the one
    proposal both the gap step of types() and the type loop make. Returns the rows (an id already
    listed, an empty id and an id given twice are left out; [] when nothing qualifies), or None when
    the request failed or the reply was not the JSON asked for, so the caller keeps what it had."""
    existing = "\n".join(f"- {t['name']}: {t['definition']}" for t in listed)
    rng = random.Random(seed)
    chosen = sorted(rng.sample(units, MAX_UNITS)) if len(units) > MAX_UNITS else units
    prompt = GAP_PROMPT.format(
        name=lab["name"], definition=lab["definition"], existing=existing,
        min_units=control_panel.require("types.gap_min_units"), max_types=5,
        units="\n".join(f"{i}. {' '.join(corpus.texts[u].split())}" for i, u in enumerate(chosen, 1)))
    try:
        found = parse_types(generate(conn, prompt, api_key, False, label_set=name, log=log), allow_empty=True)
    except http.Transport as exc:
        # a request that failed or a reply that is not the JSON asked for proposes nothing
        log(f"  {name}: type proposal not usable ({str(exc)[:120]}); none proposed this run")
        return None
    taken, out = {t["id"].removeprefix(Q.OTH) for t in listed}, []
    for t in found:
        if t["type_id"] and t["type_id"] not in taken:
            taken.add(t["type_id"])
            out.append({"measure_id": name, "label_id": lab["id"], "type_id": Q.OTH + t["type_id"],
                        "type_name": f"{Q.OTH} {t['type_name']}", "definition": t["definition"],
                        "active": "true", "source": source})
    return out


def place_types(conn, data, corpus, name, *, api_key="", dry_run=False, workers=ask.WORKERS, log=print,
                projects=None, **_):
    """The type loop, after types(): every kept, digital sentence of a measure that no type reached
    when each was asked on its own is shown the whole list once and placed under one type, or none
    (the chat model, with the paragraph; Q.type_place_question). From the sentences answered none,
    further types are proposed (source "loop") and the loop asks again against the longer list, every
    sentence under the one current question, so what is stored is one reading. It stops when a round
    proposes nothing, when fewer than types.gap_min_units are left, or after types.place_rounds rounds.

    Every run replays the rounds from the list without the loop's own types, so a second run on the
    same input reads every answer from the store and ends with the same list and the same rows. The
    OTH file and the rows (kind type_place, label the measure, score 1) are written only when the
    loop has ended: a failed request leaves both as the last finished run left them, like every
    question asked through this module (scores.answers). A run over named projects asks one round
    against the cohort's list and proposes nothing. With types.place_rounds 0 the measure's
    placements and the loop's types are removed. Returns the sentences placed, None when a request
    failed or on a dry run."""
    from wbg_portfolio.decide import chat
    rounds = int(control_panel.require("types.place_rounds"))
    labs, _ = Q.load(name)
    lab = labs[0]
    every = kept.committed_digital_units(conn, corpus, [name])
    scope = {u for u in every if corpus.in_scope(u, projects)} if projects else None
    file_rows = Q.oth_types(name, data)
    base = [t for t in file_rows if t.get("source") != LOOP]
    if rounds <= 0:
        if not dry_run:
            scores.write_scoped(conn, "type_place", name, [], scope)
            if not projects and len(base) != len(file_rows):
                _write_oth(data, name, base)
        return 0
    if scores.cannot_estimate(conn, dry_run, log, f"type loop {name}", ("type", "types")):
        return None
    tps = types_of(conn, corpus, name)
    units = [u for u in every if corpus.in_scope(u, projects) and not type_winners(tps.get(u, {}))]
    gaps = not projects and control_panel.flag("types.gaps")
    least = int(control_panel.require("types.gap_min_units"))
    oth = list(file_rows) if projects else list(base)       # named projects: the cohort's list as it stands
    got, q, placed = {}, None, 0
    for rnd in range(1, rounds + 1):
        listed = Q.placement_types(name, lab, oth=oth)
        if not units or not listed:
            break
        q = Q.type_place_question(lab, listed)
        log(f"type loop {name}, round {rnd}: {len(units):,} kept sentence(s) with no type x {len(listed)} types")
        got, ok = chat.asked(conn, [(u, corpus.context_state(u), q) for u in units], "type_place", name,
                             api_key, dry_run, workers, log)
        if dry_run or not ok:
            return None
        left = [u for u in units if u in got and (got[u].get("labels") or [Q.NO_TYPE_FITS])[0] == Q.NO_TYPE_FITS]
        placed = len(got) - len(left)
        log(f"  {placed:,} placed under a type, {len(left):,} fit none")
        if rnd == rounds or not gaps or len(left) < least:
            break
        added = _propose_oth(conn, corpus, name, lab, left, listed, LOOP, f"{name}:place:{len(listed)}",
                             api_key, log)
        if not added:
            break
        oth += added
        log(f"  {len(added)} type(s) proposed from the sentences that fit none; asking again against the longer list")
    if not projects and oth != file_rows:
        _write_oth(data, name, oth)
    rows = [scores.row("type_place", name, lab["id"], u, corpus.context_state(u), q, a, score=1) for u, a in got.items()]
    scores.write_scoped(conn, "type_place", name, rows, scope)
    return placed
