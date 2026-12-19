"""What each table build of the prepare stage last ran on, and which are out of date
(data/reports/stages.json; its field names are stored, so they keep the word "stages").

A build runs again when its code, the files it reads or the files it wrote differ from when
it last ran; a project is fetched once, and its record again when it is old enough.
The run sheet (src/wbg_portfolio/pipeline.py) runs the prepare stage; corpus_update.py runs the
builds; this file only says which are out of date."""
import ast, datetime, functools, glob, hashlib, json, os, re
from importlib.metadata import PackageNotFoundError, version

from wbg_portfolio.shared import control_panel
from wbg_portfolio.shared.files import read_csv
from wbg_portfolio.shared.paths import PACKAGE, cohort_path, data_root, where

def code_of(script, also=()):
    """The files a stage's result depends on: its script and every file of the package the script
    imports, directly or through another file, read from the import lines, so a file that is added
    or split is never missing from a list a person keeps. `also` names files that are read, not
    imported."""
    found, todo = set(), [script]
    while todo:
        name = todo.pop()
        if name in found:
            continue
        found.add(name)
        with open(os.path.join(PACKAGE, name), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and not node.level:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            else:
                continue
            for dotted in names:
                parts = dotted.split(".")
                path = "/".join(parts[1:]) + ".py"
                if parts[0] == "wbg_portfolio" and os.path.isfile(os.path.join(PACKAGE, path)):
                    todo.append(path)
    return sorted(found) + list(also)


def _stage(name, script, reads, writes, also=()):
    return name, script, code_of(script, also), reads, writes


# Each table build that follows the fetch: its name, its file, the code it depends on (code_of), the
# files it reads and the files it writes. (The run sheet's `prepare` stage runs them all; the names
# here are what the state file keeps under "stages".)
TABLE_BUILDS = [
    _stage("projects", "prepare/projects.py",
           [("projects_json", "*.json"), ("documents",), ("cohort",)],
           [("projects",)]),
    _stage("clean", "prepare/paragraphs.py",
           [("documents",), ("pdf", "*.pdf")],
           [("appraisal", "paragraphs.csv"), ("appraisal", "sentences.csv"),
            ("appraisal", "document_parts.csv")]),
    _stage("components", "prepare/components.py",
           [("documents",), ("appraisal", "paragraphs.csv")],
           [("appraisal", "components.csv")]),
    _stage("clean_procurement", "prepare/packages.py",
           [("procurement", "packages_raw.csv"), ("procurement", "notices_raw.csv"),
            ("procurement", "awards_raw.csv"), ("appraisal", "components.csv"),
            ("appraisal", "paragraphs.csv"), ("plan_pdf", "*.pdf")],
           [("procurement", "packages.csv"), ("procurement", "notices.csv"),
            ("procurement", "awards.csv"), ("procurement", "superseded_packages.csv"),
            ("procurement", "plan_pdf_rows.csv")],
           also=["fetch/procurement_vocab.json"]),
]


def _library_versions():
    """The PDF reader's version: an upgrade changes how text is read, so
    every stage after it must run again (AGENTS.md rule 7)."""
    try:
        return f"pdfplumber={version('pdfplumber')}"
    except PackageNotFoundError:
        raise SystemExit("state: pdfplumber is not installed, so the stages cannot be told "
                         "from an upgrade of it; install it (pyproject.toml lists it)")


SETTING_READ = re.compile(rb"""control_panel\.(?:require|flag)\(\s*["']([a-z_]+\.[a-z_.]+)["']""")


def settings_read(code):
    """'setting=value' for every panel line the stage's code files read, so a changed setting runs
    the stage again as a changed line of its code would."""
    names = set()
    for name in code:
        if name == "shared/control_panel.py":       # the reader itself: its docstring's example is not a read
            continue
        with open(os.path.join(PACKAGE, name), "rb") as fh:
            names |= {m.decode() for m in SETTING_READ.findall(fh.read())}
    return [f"{k}={control_panel.require(k)}" for k in sorted(names)]


def fingerprint(data, code, inputs):
    """SHA-256 over the stage's code and the bytes of its input files. A PDF
    matched by a pattern is fingerprinted by name and size, which is enough:
    its content checksum is in documents.csv, also an input. Any other file
    matched by a pattern is read whole."""
    h = hashlib.sha256()
    h.update(_library_versions().encode())
    for name in code:
        with open(os.path.join(PACKAGE, name), "rb") as fh:
            h.update(name.encode() + fh.read())
    for line in settings_read(code):
        h.update(line.encode())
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


def outputs(data, specs):
    """SHA-256 over a stage's output files, or None if any is missing: a
    stage whose output was removed or replaced is not up to date, whatever
    its inputs say."""
    h = hashlib.sha256()
    for spec in specs:
        path = where(data, *spec)
        if not os.path.exists(path):
            return None
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
    return h.hexdigest()


def state_file(data):
    """Where the state is kept: data/reports/stages.json."""
    return where(data, "reports", "stages.json")


def load(data):
    """What each stage last ran on. A store that predates this file starts from
    what it already holds: a project with documents is counted as fetched, so
    the first prepare does not fetch the whole cohort again."""
    try:
        with open(state_file(data), encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        pass
    except ValueError:
        raise SystemExit(f"state: {state_file(data)} is not valid JSON; repair it, or delete it "
                         f"to run every stage again")
    seen = {"appraisal": set(), "procurement": set(), "projects": set()}
    for r in read_csv(where(data, "documents")):
        seen["appraisal"].update(p for p in r["project_ids"].split("|") if p)
    for name in ("packages_raw.csv", "notices_raw.csv", "awards_raw.csv"):
        seen["procurement"].update(r["project_id"] for r in
                                   read_csv(where(data, "procurement", name)))
    seen["projects"].update(os.path.basename(p)[:-5] for p in
                            glob.glob(where(data, "projects_json", "P*.json")))
    stamp = "before stages.json"
    return {"fetched": {k: {p: stamp for p in sorted(v)} for k, v in seen.items()}}


def fetch_status(data, kind, asked):
    """(ok, failed) from the fetch's status file, which every fetch writes: a missing or
    unreadable one stops the run, since counting what was asked as fetched would hide a failure."""
    path = where(data, "fetch_status", f"{kind}.json")
    try:
        with open(path, encoding="utf-8") as fh:
            s = json.load(fh)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"state: the {kind} fetch left no readable {path} ({exc}); "
                         f"run the fetch again")
    ok = set(s.get("ok", []))
    return [p for p in asked if p in ok], [p for p in asked if p not in ok]


def save(data, state):
    to = state_file(data)
    os.makedirs(os.path.dirname(to), exist_ok=True)
    with open(to + ".part", "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=1, sort_keys=True)
    os.replace(to + ".part", to)


def stale_builds(data=None):
    """The table builds whose code, inputs or outputs differ from when they last
    ran: what ./wbg_portfolio prepare would run now."""
    data = data or data_root()
    recorded = load(data).get("stages", {})
    return [name for name, _script, code, inputs, written in TABLE_BUILDS
            if is_stale(recorded.get(name), fingerprint(data, code, inputs), outputs(data, written))]


def is_stale(rec, fp, out_now):
    """Whether a build must run: nothing recorded, or its code or inputs (fp) or outputs (out_now)
    differ from the record. A record from before outputs were kept (a bare string) has no outputs
    to compare."""
    if isinstance(rec, str):
        rec = {"in": rec, "out": None}
    return not rec or rec["in"] != fp or out_now is None or rec["out"] not in (None, out_now)


PROJECT_REFRESH_DAYS = control_panel.require("fetch.project_refresh_days")


@functools.lru_cache(maxsize=None)
def _status_by_project(data):
    """{project id: status} from projects.csv, read once per data folder in a run."""
    return {r["project_id"]: r.get("status", "") for r in read_csv(where(data, "projects"))}


def record_due(pid, fetched_on, today, data):
    """Whether a project's record is old enough to fetch again: fetched
    PROJECT_REFRESH_DAYS ago or more (or before dates were recorded), and the
    project not Closed."""
    if _status_by_project(data).get(pid) == "Closed":
        return False
    try:
        age = (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(fetched_on)).days
    except ValueError:
        return True
    return age >= PROJECT_REFRESH_DAYS
