#!/usr/bin/env python3
"""The pipeline's command line and the one place its stages are ordered.

    ./wbg_portfolio run [--from S] [--to S] [--only S] [--measures a b] [--max-spend US$] [--dry-run]
        fetch > prepare > embed > search > classify > measure > link > publish (> audit)
    ./wbg_portfolio add <set>...        a measure from its files to Postgres (run --from search --to measure)
    ./wbg_portfolio publish             every decision read again from the scores, then the views
    ./wbg_portfolio check draw|fill|evaluate|spotcheck|import   the grading cycle (src/wbg_portfolio/grading.py)
    ./wbg_portfolio check sample|grade|tune --seed n             the evaluation sample: draw it, have three models
        grade it (--max-spend), tune on one part and report on the other (docs/method/evaluation.md)
    ./wbg_portfolio list|prepare|summary [filters]              the cohort, the corpus, where each project stands
    ./wbg_portfolio try <slug> --expand "..." | --definition ... --phrase ...   a scratch measure in minutes (src/wbg_portfolio/scratch.py)
    ./wbg_portfolio status | release | audit | sensitivity

Projects are selected from inputs/config/cohort.csv (included rows), kept by
people and only read here. The corpus stages (fetch, prepare) skip what is up
to date by fingerprint (data/reports/stages.json); the model stages ask only
what the answer store lacks (src/wbg_portfolio/ask.py). Every threshold is a line of the
control panel; no option here moves a number.
"""
import argparse, csv, datetime, glob, hashlib, json, os, re, subprocess, sys
from collections import Counter, defaultdict

from wbg_portfolio.paths import REPO as ROOT, cohort_path, data_root, where
from wbg_portfolio import common

SRC = os.path.dirname(os.path.abspath(__file__))

UPCOMING = ("Pending", "Pending Implementation", "Under Review", "Planned")


# ------------------------------------------------------------------ selection

class Selection:
    """A set of cohort projects, with a name for its outputs."""

    def __init__(self, rows, name):
        self.rows = rows
        self.name = name
        self.ids = [r["project_id"] for r in rows]
        self._ids = set(self.ids)

    def __len__(self):
        return len(self.ids)

    def __contains__(self, pid):
        return pid in self._ids

    def __repr__(self):
        return f"Selection({self.name!r}, {len(self)} projects)"


def cohort(path=None):
    from wbg_portfolio.paths import cohort_path
    with open(path or cohort_path(), newline="", encoding="utf-8") as fh:
        return [r for r in csv.DictReader(fh) if r["included"].strip().lower() == "true"]


def _as_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        return [x.strip() for x in v.split(",") if x.strip()]
    return [str(x).strip() for x in v if str(x).strip()]


# Columns a selection row takes from data/projects/projects.csv. Region,
# country and approval year come from the cohort, and from the projects
# interface only where the cohort is blank.
PROJECT_COLS = ("project_name", "status", "closing_date", "practice", "practice_code",
                "managing_unit", "unit_code")
FALLBACK = ("region", "country_code", "approval_fy")


def _projects(data):
    path = where(data or data_root(), "projects")
    if not os.path.exists(path):
        return None
    with open(path, newline="", encoding="utf-8") as fh:
        return {r["project_id"]: r for r in csv.DictReader(fh)}


def _has(values, *fields):
    """Does any value occur, without regard to case, in any of the fields?"""
    text = " | ".join(f.lower() for f in fields)
    return any(v in text for v in values)


def select(project=None, country=None, region=None, fy=None, practice=None, unit=None,
           cohort_set=None, path=None, data=None):
    """Cohort projects matching every filter given; all of them when none is.

    cohort_set  the cohort's own set ('digital': operations whose object is a
                digital asset; 'digital_contributor': operations where a
                digital asset contributes to another sector's object; 'sectoral': an
                investment project of a sector read in full)
    project   project ids, a list or comma-separated ('P171528,P176932')
    country   country codes ('KE', '3W')
    region    region names, or part of one, without regard to case ('western')
    fy        approval fiscal years ('2024')
    practice  Global Practice name or code, or part of one ('digital', 'transport')
    unit      managing unit or its code, or part of one ('IDD04', 'AFR EAST')

    Region, country and year are the cohort's, or the projects interface's
    where the cohort records none. Practice and unit come from the projects
    table (src/wbg_portfolio/projects.py), so they need a prepared store. A project with no
    value for a filter is not matched by it."""
    rows = [dict(r) for r in cohort(path)]
    info = _projects(data)
    for r in rows:
        p = (info or {}).get(r["project_id"], {})
        for col in FALLBACK:
            r[col] = r.get(col) or p.get(col, "")
        for col in PROJECT_COLS:
            r[col] = p.get(col, "")
    given = {"project": project, "country": country, "region": region, "fy": fy,
             "practice": practice, "unit": unit, "set": cohort_set}
    blank = [k for k, v in given.items() if v is not None and not _as_list(v)]
    if blank:
        raise SystemExit(f"empty filter: --{', --'.join(blank)}")
    projects = [p.upper() for p in _as_list(project)]
    countries = [c.upper() for c in _as_list(country)]
    regions = [r.lower() for r in _as_list(region)]
    years = [re.sub(r"(?i)^fy\s*", "", y) for y in _as_list(fy)]
    years = [f"20{y}" if len(y) == 2 and y.isdigit() else y for y in years]
    pracs, units = [x.lower() for x in _as_list(practice)], [x.lower() for x in _as_list(unit)]
    sets = [x.lower() for x in _as_list(cohort_set)]
    known_sets = {r.get("cohort_set", "").lower() for r in rows}
    if sets and not set(sets) <= known_sets:
        raise SystemExit(f"no such cohort set: {', '.join(sorted(set(sets) - known_sets))} "
                         f"(the cohort has {', '.join(sorted(known_sets))})")
    if (pracs or units) and info is None:
        raise SystemExit("no projects table yet: run ./wbg_portfolio prepare first")
    unknown = sorted(set(projects) - {r["project_id"] for r in rows})
    if unknown:
        raise SystemExit(f"not in the cohort (or not included): {', '.join(unknown)}")
    out = [r for r in rows
           if (not projects or r["project_id"] in projects)
           and (not countries or any(c in countries for c in r["country_code"].upper().split("|")))
           and (not regions or _has(regions, r["region"]))
           and (not years or r["approval_fy"] in years)
           and (not sets or r.get("cohort_set", "").lower() in sets)
           and (not pracs or _has(pracs, r["practice"], r["practice_code"]))
           and (not units or _has(units, r["managing_unit"], r["unit_code"]))]
    # Each value carries its filter's name, so '--practice digital' and
    # '--unit digital' do not share a folder; a long name keeps a hash of
    # the whole.
    parts = [*[f"project-{x}" for x in projects], *[f"country-{x}" for x in countries],
             *[f"region-{x}" for x in regions], *[f"fy{y}" for y in years],
             *[f"practice-{x}" for x in pracs], *[f"unit-{x}" for x in units],
             *[f"set-{x}" for x in sets]]
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", "-".join(parts)).strip("-").lower() or "all"
    if len(name) > 80:
        name = name[:71].rstrip("-") + "-" + hashlib.sha256(name.encode()).hexdigest()[:8]
    return Selection(out, name)


# ------------------------------------------------------------------ preparing

# Each stage after fetching: the script, the code it depends on, and the files
# it reads. It runs when any of those changed since it last ran.
STAGES = [
    ("projects", "projects.py", ["projects.py", "fetch.py"],
     [("projects_json", "*.json"), ("documents",), ("cohort",)],
     [("projects",)]),
    ("clean", "clean.py",
     ["clean.py", "pdf_layout.py", "text_rules.py", "components.py", "sentences.py",
      "keys.py"],
     [("documents",), ("pdf", "*.pdf")],
     [("appraisal", "paragraphs.csv"), ("appraisal", "sentences.csv"),
      ("appraisal", "document_parts.csv")]),
    ("components", "components.py", ["components.py", "pdf_layout.py", "text_rules.py",
                                     "keys.py"],
     [("documents",), ("appraisal", "paragraphs.csv")],
     [("appraisal", "components.csv")]),
    ("clean_procurement", "clean_procurement.py",
     ["clean_procurement.py", "glue.py", "text_rules.py", "plan_table.py", "plan_pdf.py",
      "links.py", "keys.py", "procurement_vocab.json"],
     [("procurement", "packages_raw.csv"), ("procurement", "notices_raw.csv"),
      ("procurement", "awards_raw.csv"), ("appraisal", "components.csv"),
      ("appraisal", "paragraphs.csv"), ("plan_pdf", "*.pdf")],
     [("procurement", "packages.csv"), ("procurement", "notices.csv"),
      ("procurement", "awards.csv"), ("procurement", "superseded_packages.csv"),
      ("procurement", "plan_pdf_rows.csv")]),
]


def _library_versions():
    """The PDF reader's version: an upgrade changes how text is read, so
    every stage after it must run again (AGENTS.md rule 7)."""
    try:
        from importlib.metadata import version
        return f"pdfplumber={version('pdfplumber')}"
    except Exception:
        return "pdfplumber=unknown"


def _parallel(jobs, names, commands, data):
    """Run commands (name -> [[script, *args], ...]) for several names at
    once, each name's commands in order in its own process. Prints each
    name's output when it finishes. Returns the names that failed."""
    import time
    from concurrent.futures import ThreadPoolExecutor
    env = _env(data)

    def one(name):
        t0, log = time.time(), []
        for script, *extra in commands(name):
            cmd = [*_stage_cmd(script), *extra]
            done = subprocess.run(cmd, env=env, cwd=ROOT, capture_output=True, text=True)
            log.append(f"== {script} {' '.join(extra)}\n{done.stdout.rstrip()}")
            if done.returncode:
                log.append(done.stderr.rstrip())
                return name, time.time() - t0, False, "\n".join(log)
        return name, time.time() - t0, True, "\n".join(log)

    failed = []
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        for name, secs, ok, log in pool.map(one, names):
            print(log, flush=True)
            print(f"-- {name}: {'done' if ok else 'FAILED'} in {secs:.0f}s", flush=True)
            if not ok:
                failed.append(name)
    return failed


def _python():
    box = "/opt/yggdrasil/venvs/work/bin/python"
    return os.environ.get("WBG_PY") or (box if os.path.exists(box) else sys.executable)


def _stage_cmd(script):
    """A stage's file run as a module of the package: clean.py is
    python -m wbg_portfolio.clean."""
    return [_python(), "-m", "wbg_portfolio." + script[:-len(".py")]]


def _env(data):
    """The stages' environment: the data folder, src/ on the import path so the
    box's worker Python finds the package without installing it, and unbuffered
    output, so a stage's lines reach a log file or a service's journal as they are
    printed (a watcher tells a working stage from a stuck one by them)."""
    path = [os.path.dirname(SRC)] + [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]
    return dict(os.environ, WBG_DATA=data, PYTHONPATH=os.pathsep.join(path), PYTHONUNBUFFERED="1")


def _run(script, *args, data, tail=0):
    """Run one stage. tail=N shows only the last N lines of its output (the
    audits print their whole report; it is in data/reports/ anyway). Returns 0, or
    common.PARTIAL when the stage finished but left items out; any other failure
    raises CalledProcessError."""
    env = _env(data)
    cmd = [*_stage_cmd(script), *args]
    print(f"== {script} {' '.join(args)}".rstrip(), flush=True)
    if not tail:
        code = subprocess.run(cmd, env=env, cwd=ROOT).returncode
        if code not in (0, common.PARTIAL):
            raise subprocess.CalledProcessError(code, cmd)
        return code
    done = subprocess.run(cmd, env=env, cwd=ROOT, capture_output=True, text=True)
    print("\n".join(done.stdout.rstrip().splitlines()[-tail:]), flush=True)
    if done.returncode not in (0, common.PARTIAL):
        sys.stderr.write(done.stderr)
        raise subprocess.CalledProcessError(done.returncode, cmd)
    return done.returncode

def _fingerprint(data, code, inputs):
    """SHA-256 over the stage's code and the bytes of its input files. A PDF
    matched by a pattern is fingerprinted by name and size, which is enough:
    its content checksum is in documents.csv, also an input. Any other file
    matched by a pattern is read whole."""
    h = hashlib.sha256()
    h.update(_library_versions().encode())
    for name in code:
        with open(os.path.join(SRC, name), "rb") as fh:
            h.update(name.encode() + fh.read())
    if "plan_pdf.py" in code:
        # The one setting that decides what this stage reads: switching it on reads the plans left out.
        from wbg_portfolio import panel
        h.update(f"plan_pdf.read_new={panel.flag('plan_pdf.read_new')}".encode())
    for spec in inputs:
        # ("cohort",) is the hand-kept cohort file, outside the data folder.
        path = cohort_path() if spec == ("cohort",) else where(data, *spec)
        label = "cohort" if spec == ("cohort",) else os.path.relpath(path, data)
        if "*" in path:
            for p in sorted(glob.glob(path)):
                h.update(f"{os.path.basename(p)}:{os.path.getsize(p)}".encode())
                if not p.endswith(".pdf"):
                    with open(p, "rb") as fh:
                        h.update(fh.read())
        elif os.path.exists(path):
            # The path relative to the data folder: moving the folder is not
            # a change to any stage's input.
            h.update(label.encode())
            with open(path, "rb") as fh:
                for block in iter(lambda: fh.read(1 << 20), b""):
                    h.update(block)
        else:
            h.update(f"{label}:missing".encode())
    return h.hexdigest()


def _outputs(data, outputs):
    """SHA-256 over a stage's output files, or None if any is missing: a
    stage whose output was removed or replaced is not up to date, whatever
    its inputs say."""
    h = hashlib.sha256()
    for spec in outputs:
        path = where(data, *spec)
        if not os.path.exists(path):
            return None
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
    return h.hexdigest()


def _state_path(data):
    return where(data, "reports", "stages.json")


def _load_state(data):
    """What each stage last ran on. A store that predates this file starts from
    what it already holds: a project with documents is counted as fetched, so
    the first prepare does not fetch the whole cohort again."""
    try:
        with open(_state_path(data), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        pass
    seen = {"appraisal": set(), "procurement": set(), "projects": set()}
    for r in _read(where(data, "documents")):
        seen["appraisal"].update(p for p in r["project_ids"].split("|") if p)
    for name in ("packages_raw.csv", "notices_raw.csv", "awards_raw.csv"):
        seen["procurement"].update(r["project_id"] for r in
                                   _read(where(data, "procurement", name)))
    seen["projects"].update(os.path.basename(p)[:-5] for p in
                            glob.glob(where(data, "projects_json", "P*.json")))
    stamp = "before stages.json"
    return {"fetched": {k: {p: stamp for p in sorted(v)} for k, v in seen.items()}}


def _fetch_status(data, kind, asked):
    """(ok, failed) from the fetch's status file; everything asked counts as
    ok when the fetcher wrote none."""
    try:
        with open(where(data, "fetch_status", f"{kind}.json"), encoding="utf-8") as fh:
            s = json.load(fh)
    except (OSError, ValueError):
        return list(asked), []
    ok = set(s.get("ok", []))
    return [p for p in asked if p in ok], [p for p in asked if p not in ok]


def _save_state(data, state):
    path = _state_path(data)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".part", "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=1, sort_keys=True)
    os.replace(path + ".part", path)


def stale_stages(data=None):
    """The stages whose code, inputs or outputs differ from when they last
    ran: what ./wbg_portfolio prepare would run now."""
    data = data or data_root()
    recorded = _load_state(data).get("stages", {})
    out = []
    for name, _script, code, inputs, outputs in STAGES:
        rec = recorded.get(name)
        if isinstance(rec, str):
            rec = {"in": rec, "out": None}
        out_now = _outputs(data, outputs)
        if not rec or rec["in"] != _fingerprint(data, code, inputs) or out_now is None \
                or rec["out"] not in (None, out_now):
            out.append(name)
    return out


PROJECT_REFRESH_DAYS = 7


def _record_due(pid, fetched_on, today, data, _status={}):
    """Whether a project's record is old enough to fetch again: fetched
    PROJECT_REFRESH_DAYS ago or more (or before dates were recorded), and the
    project not Closed."""
    if not _status.get(data):
        _status[data] = {r["project_id"]: r.get("status", "")
                         for r in _read(where(data, "projects"))}
    if _status[data].get(pid) == "Closed":
        return False
    try:
        age = (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(fetched_on)).days
    except ValueError:
        return True
    return age >= PROJECT_REFRESH_DAYS



def prepare(sel=None, update=False, data=None, fetch=True, refresh_projects=False):
    """Bring the store up to date for a selection.

    2. Fetching: each selected project not fetched before - or every selected
       project with update=True - is fetched (appraisal documents, then
       procurement plans, notices and awards).
    3. Every later stage runs over the whole store, from its caches, only if
       its code or inputs changed since it last ran.

    Returns the names of the stages that ran."""
    data = data or data_root()
    sel = sel if sel is not None else select()
    state = _load_state(data)
    ran, new_procurement = [], []
    if fetch:
        # UTC, like every other timestamp the pipeline records.
        today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        for kind, script in (("appraisal", "fetch.py"), ("procurement", "fetch_procurement.py"),
                             ("projects", "fetch_projects.py")):
            done = state.setdefault("fetched", {}).setdefault(kind, {})
            # Project records (status, closing date, commitment) change under a
            # restructuring or an extension: an open project's record is
            # fetched again once it is PROJECT_REFRESH_DAYS old; a closed
            # one's is not. Documents and procurement are fetched once, and
            # again with --update.
            failed = state.setdefault("failed", {}).setdefault(kind, {})
            todo = [p for p in sel.ids if update or p not in done
                    or (kind == "projects" and (refresh_projects
                                                or _record_due(p, done[p], today, data)))]
            # A project whose fetch failed today is not fetched again today: a restart does
            # not go back to the interface (and rewrite the fetched tables) for it, again and
            # again. It is tried on the next day's run, or now with --update.
            waiting = [p for p in todo if not update and p not in done and failed.get(p) == today]
            if waiting:
                print(f"{script}: {len(waiting)} project(s) failed earlier today and are tried "
                      f"again tomorrow (or now with --update): {', '.join(waiting[:20])}"
                      + (" ..." if len(waiting) > 20 else ""), flush=True)
            todo = [p for p in todo if p not in waiting]
            if not todo:
                continue
            args = ["--projects", ",".join(todo)]
            if kind == "procurement":
                new_procurement = list(todo)
            if update and kind == "procurement":
                args.append("--refresh-records")      # notices and awards change
            _run(script, *args, data=data)
            # Only what the fetch says it fully read counts as fetched; a
            # project whose request failed is tried again (above).
            ok, not_ok = _fetch_status(data, kind, todo)
            for p in ok:
                done[p] = today
                failed.pop(p, None)
            for p in not_ok:
                failed[p] = today
            if not_ok:
                print(f"{script}: {len(not_ok)} of {len(todo)} project(s) not fully fetched "
                      f"(why: reports/{script[:-3]}.txt): {', '.join(not_ok[:20])}"
                      + (" ..." if len(not_ok) > 20 else ""), flush=True)
            _save_state(data, state)
            ran.append(script)
    def stages():
        for name, script, code, inputs, outputs in STAGES:
            fp = _fingerprint(data, code, inputs)
            rec = state.get("stages", {}).get(name)
            if isinstance(rec, str):                 # a state file from before outputs
                rec = {"in": rec, "out": None}
            out = _outputs(data, outputs)
            if rec and rec["in"] == fp and out is not None and rec["out"] in (None, out):
                if rec["out"] is None:
                    state["stages"][name] = {"in": fp, "out": out}
                    _save_state(data, state)
                continue
            if _run(script, data=data) == common.PARTIAL:
                # Finished, but left items out (each named in its output): the next run runs it
                # again, which reads only those items (the rest come from its caches).
                print(f"-- {name}: some items were left out; this stage runs again next time", flush=True)
                state.setdefault("stages", {}).pop(name, None)
            else:
                state.setdefault("stages", {})[name] = {"in": _fingerprint(data, code, inputs),
                                                        "out": _outputs(data, outputs)}
            _save_state(data, state)
            ran.append(name)

    stages()
    # A plan's PDF is downloaded only once the cleaned packages draw on that plan, which they cannot
    # before their first clean. So when procurement was fetched for projects in this run and the clean
    # then ran, the plan PDFs are fetched now (the listings come from disk) and the stages that read
    # them run once more, instead of leaving them for a later --update that may never come.
    if new_procurement and "clean_procurement" in ran:
        _run("fetch_procurement.py", "--plan-pdfs-only", "--projects", ",".join(new_procurement), data=data)
        stages()
    if not ran and not state.get("load_pending"):
        print("nothing to do: every stage is up to date", flush=True)
        return ran
    if not ran:
        print("the stages are up to date but the last load into Postgres did not finish: loading", flush=True)
    # The corpus changed: record it and put it where it is read, in one go. The load is marked as owed
    # before it starts and cleared only when it ends, so a load that failed or was stopped runs again
    # on the next run even though every stage's files are up to date.
    state["load_pending"] = True
    _save_state(data, state)
    _run("release.py", data=data)
    _run("load_pg.py", data=data)
    state.pop("load_pending", None)
    _save_state(data, state)
    return ran or ["load"]


# ------------------------------------------------------------------ reading

from wbg_portfolio.common import read_csv as _read  # noqa: E402



def _in(sel, ids):
    want = set(sel.ids)
    return any(p in want for p in (ids or "").split("|"))


def tables(sel=None, data=None, text=False):
    """The cleaned tables, cut to the selection, as lists of rows (dicts).

    projects, documents, paragraphs, sentences, components, packages,
    superseded_packages, notices, awards. With text=True each paragraph also carries its text (the
    tables themselves store offsets, not text)."""
    data = data or data_root()
    sel = sel if sel is not None else select()
    # A document belongs to the projects its parts belong to
    # (document_parts.csv): its listing, or, for a combined appraisal
    # document, the operations its data sheets name.
    owners = defaultdict(list)
    for r in _read(where(data, "appraisal", "document_parts.csv")):
        for p in r["project_ids"].split("|"):
            if p not in owners[r["doc_id"]]:
                owners[r["doc_id"]].append(p)
    docs = [dict(r, listed_project_ids=r["project_ids"],
                 project_ids="|".join(sorted(owners[r["doc_id"]])) if owners.get(r["doc_id"])
                 else r["project_ids"])
            for r in _read(where(data, "documents"))]
    out = {
        "projects": [r for r in _read(where(data, "projects")) if r["project_id"] in sel],
        "documents": [r for r in docs if _in(sel, r["project_ids"])],
        "paragraphs": [r for r in _read(where(data, "appraisal", "paragraphs.csv"))
                       if _in(sel, r["project_ids"])],
        "components": [r for r in _read(where(data, "appraisal", "components.csv"))
                       if _in(sel, r["project_ids"])],
    }
    # By paragraph, not document: a shared document's other parts belong to
    # other projects.
    paras = {r["paragraph_id"] for r in out["paragraphs"]}
    out["sentences"] = [r for r in _read(where(data, "appraisal", "sentences.csv"))
                        if r["paragraph_id"] in paras]
    for name in ("packages", "superseded_packages", "notices", "awards"):
        out[name] = [r for r in _read(where(data, "procurement", f"{name}.csv"))
                     if r["project_id"] in sel]
    if text:
        cache = {}
        for r in out["paragraphs"]:
            d = r["doc_id"]
            if d not in cache:
                with open(where(data, "text", f"{d}.txt"), encoding="utf-8") as fh:
                    cache[d] = fh.read()
            r["text"] = cache[d][int(r["char_start"]):int(r["char_end"])]
    return out


def _amount(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def summary(sel=None, data=None, today=None, t=None):
    """One row per selected project: what the store holds and where it stands.

    Documents and the latest appraisal-side disclosure; components and their
    cost; the latest procurement plan; packages by STEP status; what is still
    to come (Pending, Pending Implementation, Under Review, Planned) with its
    estimated value, how many are planned for a date already past, and the
    next planned date; notices, and those still open
    (deadline today or later); signed contracts and their value. Dates are
    ISO; amounts are US dollars as the plans and the awards interface give
    them. A project with no procurement plan has blank plan columns."""
    data = data or data_root()
    sel = sel if sel is not None else select()
    today = today or datetime.date.today().isoformat()
    t = t or tables(sel, data)
    by = defaultdict(lambda: defaultdict(list))
    for name in ("documents", "components"):
        for r in t[name]:
            for p in r["project_ids"].split("|"):
                by[p][name].append(r)
    for name in ("packages", "notices", "awards"):
        for r in t[name]:
            by[r["project_id"]][name].append(r)
    rows = []
    for c in sel.rows:
        p = c["project_id"]
        g = by[p]
        docs = g["documents"]
        kinds = Counter(d["doc_kind"] for d in docs)
        comps = _latest_components(g["components"])
        pk = g["packages"]
        statuses = Counter(r["status"] for r in pk)
        up = [r for r in pk if r["status"] in UPCOMING]
        next_dates = sorted(r["planned_date"] for r in up if r["planned_date"] >= today)
        open_n = [n for n in g["notices"] if n["deadline_date"] and n["deadline_date"] >= today]
        rows.append({
            "project_id": p, "project_name": c.get("project_name", ""),
            "country_code": c["country_code"], "region": c["region"],
            "approval_fy": c["approval_fy"], "status": c.get("status", ""),
            "closing_date": c.get("closing_date", ""), "practice": c.get("practice", ""),
            "managing_unit": c.get("managing_unit", ""),
            "documents": len(docs),
            "documents_by_kind": "; ".join(f"{k} {v}" for k, v in sorted(kinds.items())),
            "latest_document_date": max((d["disclosure_date"] for d in docs), default=""),
            "components": "; ".join(f"{n}. {name}" + (f" (US${cost}m)" if cost else "")
                                    for n, name, cost in comps),
            "components_cost_usd_m": f"{sum(_amount(x[2]) for x in comps):.2f}" if comps else "",
            "latest_plan_date": max((r["plan_disclosure_date"] for r in pk), default=""),
            "packages": len(pk),
            "packages_by_status": "; ".join(f"{k} {v}" for k, v in statuses.most_common()),
            "upcoming_packages": len(up),
            # Of those, how many the project's latest plan no longer lists:
            # their status is from an older plan (packages.in_latest_plan).
            "upcoming_not_in_latest_plan": sum(1 for r in up
                                               if r.get("in_latest_plan") == "false"),
            "upcoming_estimated_usd": f"{sum(_amount(r['estimated_amount']) for r in up):.2f}",
            # Still to come, but planned for a date already past: the plan has
            # not been updated, or the package is late. Either is worth a question.
            "upcoming_planned_date_passed": sum(1 for r in up if r["planned_date"]
                                                and r["planned_date"] < today),
            "next_planned_date": next_dates[0] if next_dates else "",
            "notices": len(g["notices"]),
            "open_notices": len(open_n),
            "latest_notice_date": max((n["publication_date"] for n in g["notices"]), default=""),
            "contracts_signed": len(g["awards"]),
            "contracts_value_usd": f"{sum(_amount(a['total_amount']) for a in g['awards']):.2f}",
            "latest_contract_date": max((a["signed_date"] for a in g["awards"]), default=""),
        })
    return rows


def _latest_components(rows):
    """(number, name, cost) of top-level components, from the most recent
    document that lists them; the data sheet's list where it has one."""
    tops = [r for r in rows if r["level"] == "component" and r["number"]]
    if not tops:
        return []
    latest = max(r["disclosure_date"] for r in tops)
    pick = [r for r in tops if r["disclosure_date"] == latest]
    pref = [r for r in pick if r["source"] in ("datasheet", "restructuring")] or pick
    seen, out = set(), []
    from wbg_portfolio.keys import number_key, uses_roman
    roman = uses_roman(r["number"] for r in pref)
    for r in sorted(pref, key=lambda r: number_key(r["number"], roman)):
        if r["number"] not in seen:
            seen.add(r["number"])
            out.append((r["number"], r["name"], r["cost_usd_m"]))
    return out


def upcoming(sel=None, data=None, t=None):
    """Packages still to come, one row each, soonest planned date first, with
    the notices linked to each (links.py): how many, and the latest one's
    publication date and deadline."""
    t = t or tables(sel, data)
    cols = ("project_id", "package_id", "borrower_ref", "description_clean", "category",
            "method", "method_name", "market_approach", "component_number", "component",
            "status", "status_source", "status_as_of", "planned_date", "revised_date",
            "estimated_amount", "currency", "amount_source", "plan_disclosure_date",
            "in_latest_plan")
    notices = defaultdict(list)
    for n in t["notices"]:
        if n.get("package_id"):
            notices[n["package_id"]].append(n)
    rows = []
    for r in t["packages"]:
        if r["status"] not in UPCOMING:
            continue
        row = {k: r.get(k, "") for k in cols}
        mine = sorted(notices[r["package_id"]], key=lambda n: n["publication_date"])
        row["notices"] = len(mine)
        row["latest_notice_date"] = mine[-1]["publication_date"] if mine else ""
        row["latest_notice_deadline"] = mine[-1]["deadline_date"] if mine else ""
        rows.append(row)
    return sorted(rows, key=lambda r: (r["planned_date"] or "9999", r["project_id"],
                                       r["package_id"]))


# ------------------------------------------------------------------ command line

def _filters(ap):
    ap.add_argument("--project", action="append", help="project id (repeat or comma-separate)")
    ap.add_argument("--set", action="append", dest="cohort_set",
                    help="the cohort's set: digital, digital_contributor or sectoral")
    ap.add_argument("--country", action="append", help="country code as in the cohort")
    ap.add_argument("--region", action="append", help="region name, or part of one")
    ap.add_argument("--fy", action="append", help="approval fiscal year")
    ap.add_argument("--practice", action="append",
                    help="Global Practice name or code, or part of one ('digital')")
    ap.add_argument("--unit", action="append",
                    help="managing unit or its code, or part of one ('IDD04')")


def _scope(args):
    """['--projects', 'P1,P2'] when a selection filter was given, else []."""
    if not any(getattr(args, k, None) for k in
               ("project", "cohort_set", "country", "region", "fy", "practice", "unit")):
        return []
    return ["--projects", ",".join(_sel(args).ids)]


def _sel(args):
    return select(project=args.project and ",".join(args.project),
                  country=args.country and ",".join(args.country),
                  region=args.region and ",".join(args.region),
                  fy=args.fy and ",".join(args.fy),
                  cohort_set=args.cohort_set and ",".join(args.cohort_set),
                  practice=args.practice and ",".join(args.practice),
                  unit=args.unit and ",".join(args.unit))


def _print_rows(rows, cols):
    if not rows:
        print("(none)")
        return
    width = {c: min(40, max(len(c), *(len(str(r.get(c, ""))) for r in rows))) for c in cols}
    print("  ".join(c.ljust(width[c]) for c in cols))
    for r in rows:
        print("  ".join(str(r.get(c, ""))[:40].ljust(width[c]) for c in cols))



# ------------------------------------------------------------------ the run

RUN_STAGES = ("fetch", "prepare", "embed", "search", "classify", "measure", "link", "publish",
              "audit")


# The stages that can call a model that is paid for (the embedding model included): a run of
# any of them needs --max-spend.
PAID_STAGES = ("embed", "search", "classify", "measure", "link")


def stages_between(start=None, stop=None, only=None):
    if only:
        return [only]
    i = RUN_STAGES.index(start) if start else 0
    j = RUN_STAGES.index(stop) if stop else RUN_STAGES.index("publish")
    if j < i:
        raise SystemExit(f"run: --to {stop} comes before --from {start}")
    return list(RUN_STAGES[i:j + 1])


def _refused_report():
    """At the end of a run: the items the provider refused and the run skipped, if any."""
    from wbg_portfolio import ask
    ask.refused_report(lambda line: print("  " + line, flush=True))


def run(args, data):
    """The pipeline, or any stretch of it. The model stages share one
    process, one Postgres connection and one reading of the corpus; a
    failed step stops the run, and a run again resumes from the store."""
    import time
    from wbg_portfolio import api
    from wbg_portfolio import db
    from wbg_portfolio import labels as labels_mod
    from wbg_portfolio import questions as Q
    t_all = time.time()
    stages = stages_between(args.from_stage, args.to_stage, args.only)
    if args.dry_run:
        stages = [s for s in stages if s not in ("fetch", "prepare")]
    every = [n for n in labels_mod.label_sets() if n != Q.ASSETS]
    sets = args.measures or every
    projects = sorted(_sel(args).ids) if _scope(args) else None
    paid = [s for s in stages if s in PAID_STAGES]
    command = {"stages": stages, "measures": sorted(sets), "projects": projects}
    if paid and not args.dry_run:
        if getattr(args, "max_spend", None) is None:
            raise SystemExit(f"run: {', '.join(paid)} can call a paid model; give --max-spend <US$> "
                             f"(what you expect it to cost), or --dry-run for the estimate")
        print(api.open_window(data, command, args.max_spend), flush=True)
    dry = ["--dry-run"] if args.dry_run else []
    key = "" if args.dry_run else api.key()
    kw = dict(api_key=key, dry_run=args.dry_run, workers=args.workers, projects=projects)
    conn = corpus = None
    checked = False
    timings = []
    for stage in stages:
        t0 = time.time()
        print(f"#### {stage}", flush=True)
        ok = True
        if stage in ("fetch", "prepare", "embed", "audit"):
            try:
                if stage == "fetch":
                    prepare(_sel(args), update=args.update, data=data, fetch=True,
                            refresh_projects=args.refresh_projects)
                elif stage == "prepare":
                    prepare(_sel(args), data=data, fetch=False)
                elif stage == "embed":
                    _run("embed.py", *dry, "--context", "none", data=data)
                else:
                    _run("audit.py", data=data, tail=2)
            except subprocess.CalledProcessError as exc:
                # The step's own output, above, says why; this names the step.
                print(f"run: {exc.cmd[2] if len(exc.cmd) > 2 else exc.cmd} stopped with status "
                      f"{exc.returncode}", flush=True)
                ok = False
        elif stage == "search":
            ok = not _parallel(args.jobs, [Q.ASSETS, *sets], lambda n: [["search.py", n, *dry]], data)
        else:
            if conn is None:
                conn = db.connect()
                db.ensure(conn)
                corpus = Q.Corpus(data)
            from wbg_portfolio import checks
            from wbg_portfolio import decide
            from wbg_portfolio import funnel
            from wbg_portfolio import second
            if stage in ("classify", "measure", "link"):
                print(corpus.scope_note())
            if stage in ("classify", "measure", "link") and not checked:
                db.check_store(conn, fresh=getattr(args, "fresh_store", False))
                checked = True
            if stage == "classify":
                ok = funnel.run(conn, data, Q.ASSETS, corpus=corpus, **kw) is not None or args.dry_run
            elif stage == "measure":
                # every first pass, then the digital question (a sentence the first pass is unsure of or sure
                # of, for any measure), then the measures' second looks only for sentences that may be digital,
                # then the policy flag and the assets' second look and kinds (committed and digital sentences).
                # The types need none of them, so they come after.
                for name in sets:
                    if funnel.run(conn, data, name, corpus=corpus, **kw) is None and not args.dry_run:
                        ok = False
                if ok and second.digital(conn, data, corpus, sets, every=every, **kw) is None and not args.dry_run:
                    ok = False
                if ok:
                    for name in sets:
                        if second.measure_second(conn, data, corpus, name, **kw) is None and not args.dry_run:
                            ok = False
                if ok:
                    for step in (second.policy, second.asset_second, second.asset_subtype):
                        if step(conn, data, corpus, sets, every=every, **kw) is None and not args.dry_run:
                            ok = False
                if ok:
                    for name in sets:
                        checks.propose(conn, data, corpus, name, api_key=key, dry_run=args.dry_run,
                                       projects=projects)
                        if checks.types(conn, data, corpus, name, **kw) is None and not args.dry_run:
                            ok = False
                        elif checks.place_types(conn, data, corpus, name, **kw) is None and not args.dry_run:
                            ok = False
            elif stage == "link":
                ok = checks.package_assets(conn, data, corpus, **kw) is not None or args.dry_run
                if ok:
                    for step in (second.package_asset_second, second.package_asset_subtype, checks.package_measure):
                        if step(conn, data, corpus, every, **kw) is None and not args.dry_run:
                            ok = False
            elif stage == "publish" and not args.dry_run:
                if projects and os.environ.get("WBG_PUBLISH_SCOPED") != "1":
                    print("  postgres: not written: a run over named projects would replace the "
                          "cohort's rows (set WBG_PUBLISH_SCOPED=1 for a scratch database)")
                else:
                    decide.publish(conn, data, corpus=corpus)
        timings.append((stage, time.time() - t0))
        if not ok:
            _refused_report()
            print(f"run: {stage} failed; stopped. Run again to resume.")
            stage_times(data, t_all, timings, ended_early=True)
            return 1
    _refused_report()
    print("run: " + ", ".join(f"{s} {t:.0f}s" for s, t in timings)
          + f"; everything {time.time() - t_all:.0f}s", flush=True)
    if not args.dry_run:
        stage_times(data, t_all, timings)
        if paid:
            api.close_window(data, command)
    return 0


def stage_times(data, started, timings, ended_early=False):
    """Append this run's wall clock per stage to data/reports/run_stages.jsonl,
    one line per run, so a run note (src/wbg_portfolio/run_report.py) can report it without
    reading a screen that has scrolled away. A run that stopped on a failed
    stage records what ran before it, so the file always says what happened."""
    path = where(data, "reports", "run_stages.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    row = {"started": datetime.datetime.fromtimestamp(started, datetime.timezone.utc)
                        .strftime("%Y-%m-%dT%H:%M:%SZ"),
           "ended": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "seconds": {s: round(t, 1) for s, t in timings},
           "ended_early": ended_early}
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


def check(args, data):
    from wbg_portfolio import db
    from wbg_portfolio import grading
    from wbg_portfolio import questions as Q
    conn = db.connect()
    db.ensure(conn)
    if args.what == "import":
        return 0 if grading.import_legacy(conn, data) >= 0 else 1
    if args.what == "fill":
        grading.fill(conn, data, args.seed, args.file, grader=args.grader or "")
        return 0
    if args.what == "spotcheck":
        out = args.out or where(data, "review", f"spotcheck_s{args.seed}.xlsx")
        print(f"wrote {grading.spotcheck(data, args.seed, args.file, out)}")
        return 0
    if args.what in ("grade", "tune") and len(set(args.graders)) != 3:
        raise SystemExit("check: --graders takes three different models")
    if args.what == "sample":
        from wbg_portfolio import sampling
        sampling.draw(conn, data, args.seed, dry_run=args.dry_run)
        return 0
    if args.what == "grade":
        return grade(args, data, conn)
    if args.what == "tune":
        from wbg_portfolio import tuning
        tuning.tune(conn, data, args.seed, graders=args.graders, settings=args.setting)
        return 0
    corpus = Q.Corpus(data)
    if args.what == "draw":
        grading.draw(conn, data, corpus, args.seed, design=args.design, dry_run=args.dry_run)
    else:
        grading.evaluate(conn, data, corpus, grid=args.grid)
    return 0


def grade(args, data, conn):
    """check grade: the graders' answers for a drawn sample (paid: --max-spend), or the person's file."""
    from wbg_portfolio import api
    from wbg_portfolio import db
    from wbg_portfolio import graders
    if args.export_for_person is not None:
        graders.export_for_person(data, args.seed, args.export_for_person)
        return 0
    if args.read_person:
        graders.read_person(conn, data, args.seed, args.read_person, args.graders)
        return 0
    db.check_store(conn, fresh=args.fresh_store)
    command = {"stages": ["grade"], "seed": args.seed, "graders": list(args.graders)}
    if not args.dry_run:
        if args.max_spend is None:
            raise SystemExit("check grade: the graders are paid; give --max-spend <US$> (what you expect it to "
                             "cost), or --dry-run for the estimate")
        print(api.open_window(data, command, args.max_spend), flush=True)
    ok = graders.grade(conn, data, args.seed, args.graders, api_key="" if args.dry_run else api.key(),
                       dry_run=args.dry_run, workers=args.workers)
    _refused_report()
    if ok and not args.dry_run:
        api.close_window(data, command)
    return 0 if ok or args.dry_run else 1


def main(argv=None):
    from wbg_portfolio.graders import GRADERS
    ap = argparse.ArgumentParser(prog="wbg_portfolio", description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default=None, help="data folder (default: the main checkout's data/)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, text in (("list", "show the projects a selection covers"),
                       ("prepare", "fetch what is missing and rebuild what changed"),
                       ("summary", "where each selected project stands")):
        p = sub.add_parser(name, help=text)
        _filters(p)
        if name == "prepare":
            p.add_argument("--update", action="store_true", help="fetch the selected projects again")
    p = sub.add_parser("run", help="the pipeline, or any stretch of it")
    p.add_argument("--from", dest="from_stage", choices=RUN_STAGES, default=None)
    p.add_argument("--to", dest="to_stage", choices=RUN_STAGES, default=None)
    p.add_argument("--only", choices=RUN_STAGES, default=None)
    p.add_argument("--measures", nargs="*", default=None, help="the sets (default: every set)")
    p.add_argument("--jobs", type=int, default=3, help="search sets side by side")
    p.add_argument("--workers", type=int, default=10, help="model requests in flight")
    p.add_argument("--update", action="store_true", help="fetch the selected projects again")
    p.add_argument("--refresh-projects", action="store_true", help="fetch every project record again")
    p.add_argument("--dry-run", action="store_true", help="estimates only; nothing asked or written")
    p.add_argument("--max-spend", type=float, default=None, help="US$ the run may spend on models")
    p.add_argument("--fresh-store", action="store_true", help="the answer store is meant to be empty (a new store)")
    _filters(p)
    p = sub.add_parser("add", help="a new measure from its files: its search, first pass and later questions "
                                   "(run --from search --to measure); then run --from link for its links and "
                                   "the publish")
    p.add_argument("label_set", nargs="+")
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--workers", type=int, default=10)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--max-spend", type=float, default=None)
    p.add_argument("--fresh-store", action="store_true", help="the answer store is meant to be empty (a new store)")
    _filters(p)
    sub.add_parser("publish", help="every decision read again from the scores, then the views")
    p = sub.add_parser("try", help="a scratch measure against the corpus in minutes (src/wbg_portfolio/scratch.py)")
    p.add_argument("slug", nargs="?", help="a short name: e_waste")
    p.add_argument("--expand", metavar="ASK", help="one cheap generative call writes the definition, phrases and patterns from this ask")
    p.add_argument("--name")
    p.add_argument("--definition")
    p.add_argument("--phrase", action="append", help="a search phrase (repeat)")
    p.add_argument("--pattern", action="append", help="a whole-word regular expression (repeat)")
    p.add_argument("--note")
    p.add_argument("--list", action="store_true", help="what has been tried, with counts")
    p.add_argument("--workers", type=int, default=10)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--max-spend", type=float, default=None, help="US$ the try may spend on models")
    p.add_argument("--fresh-store", action="store_true", help="the answer store is meant to be empty (a new store)")
    for k in ("project", "country", "region", "fy", "practice", "unit"):
        p.add_argument(f"--{k}", action="append")
    p.add_argument("--set", action="append", dest="cohort_set")
    p = sub.add_parser("check", help="the grading cycle (src/wbg_portfolio/grading.py)")
    p.add_argument("what", choices=("draw", "fill", "evaluate", "spotcheck", "import", "sample", "grade", "tune"))
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--design", choices=("train", "eval", "elusion"), default="train")
    p.add_argument("--file", help="fill: the JSONL of answers; spotcheck: the fills to check")
    p.add_argument("--grader", help="fill: who or what graded (recorded on every grade)")
    p.add_argument("--out", help="spotcheck: the workbook to write")
    p.add_argument("--grid", action="store_true", help="evaluate: also rank the layer settings (slow)")
    p.add_argument("--graders", nargs="+", default=list(GRADERS),
                   help="grade, tune: the three grader models (default: %(default)s)")
    p.add_argument("--max-spend", type=float, default=None, help="grade: US$ the graders may spend")
    p.add_argument("--fresh-store", action="store_true", help="grade: the answer store is meant to be empty")
    p.add_argument("--workers", type=int, default=10, help="grade: model requests in flight")
    p.add_argument("--export-for-person", type=int, nargs="?", const=100, default=None, metavar="N",
                   help="grade: write N measure items (default 100) for a person to grade")
    p.add_argument("--read-person", metavar="FILE", help="grade: how the graders agree with a person's grades")
    p.add_argument("--setting", action="append", metavar="NAME=VALUE",
                   help="tune: also report these settings on the holdout set (repeat)")
    p.add_argument("--dry-run", action="store_true")
    sub.add_parser("audit", help="the parse and procurement audits (reports in data/reports/)")
    p = sub.add_parser("sensitivity", help="how much the cleaned text depends on its settings")
    p.add_argument("--docs", type=int, default=10)
    sub.add_parser("status", help="one screen: the code and data release, what the store holds, what was "
                                  "spent and what is waiting")
    sub.add_parser("release", help="record the store's current data as a release")
    args = ap.parse_args(argv)
    # Every line reaches a log file or a service's journal as it is printed, not when a buffer
    # fills: a watcher tells a working run from a stuck one by them.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    data = args.data or data_root()
    if args.cmd == "run":
        return run(args, data)
    if args.cmd == "add":
        args.from_stage, args.to_stage, args.only = "search", "measure", None
        args.measures, args.update, args.refresh_projects = args.label_set, False, False
        return run(args, data)
    if args.cmd == "publish":
        from wbg_portfolio import db
        from wbg_portfolio import decide
        with db.connect() as conn:
            db.ensure(conn)
            decide.publish(conn, data)
        return 0
    if args.cmd == "check":
        return check(args, data)
    if args.cmd == "try":
        from wbg_portfolio import scratch
        args.projects = sorted(_sel(args).ids) if _scope(args) else None
        return scratch.run(args, data)
    if args.cmd == "status":
        from wbg_portfolio import release
        from wbg_portfolio import status
        print("\n".join(release.status(data)))
        print("\n".join(status.brief(data)))
        return 0
    if args.cmd == "release":
        _run("release.py", data=data)
        return 0
    if args.cmd == "audit":
        _run("audit.py", data=data, tail=2)
        return 0
    if args.cmd == "sensitivity":
        _run("sensitivity.py", "--docs", str(args.docs), data=data)
        return 0
    sel = _sel(args)
    if args.cmd == "list":
        _print_rows(sel.rows, ["project_id", "country_code", "region", "approval_fy", "status",
                               "closing_date", "practice", "unit_code"])
        print(f"\n{len(sel)} projects")
    elif args.cmd == "prepare":
        prepare(sel, update=args.update, data=data)
    elif args.cmd == "summary":
        _print_rows(summary(sel, data), ["project_id", "country_code", "status", "closing_date",
                                         "latest_plan_date", "packages", "upcoming_packages",
                                         "upcoming_not_in_latest_plan", "upcoming_estimated_usd",
                                         "upcoming_planned_date_passed", "next_planned_date",
                                         "open_notices", "contracts_signed"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
