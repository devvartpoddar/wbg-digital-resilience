"""The grades a person or an agent gives the drawn tasks, checked strictly and stored
(docs/method/decisions.md, "Grading and evaluation").

  fill(conn, data, seed, path, grader)   -> grades into the store (strict)

The grader writes {task_id, grade[, rationale]} per task. Grades are keyed
on the item's text and the label (never a position or a run); the question
the grade was given under is recorded as provenance."""
import json, os
from collections import defaultdict

from wbg_portfolio.decide import questions as Q
from wbg_portfolio.evaluate import draws
from wbg_portfolio.shared import db, files, labels
from wbg_portfolio.shared.paths import where
from wbg_portfolio.shared.dates import utc_stamp


# ---------------------------------------------------------------- fills and grades

def read_fills(path):
    """{task_id: {grade, rationale, grader}} from a JSONL of fills; a
    duplicate task_id is an error."""
    out = {}
    with open(path, encoding="utf-8") as fh:
        for i, line in enumerate(fh, 1):
            if not line.strip():
                continue
            r = json.loads(line)
            tid = r.get("task_id")
            if tid in out:
                raise SystemExit(f"{path}:{i}: task {tid} answered twice")
            out[tid] = {"grade": str(r.get("grade", "")).strip().lower(), "rationale": r.get("rationale", ""),
                        "grader": r.get("grader", "")}
    return out


def check_fills(tasks, fills):
    """Every task answered with an allowed value; problems listed, not skipped."""
    by_id = {t["task_id"]: t for t in tasks}
    problems = [f"{tid}: not a task of this seed" for tid in fills if tid not in by_id]
    for t in tasks:
        a = fills.get(t["task_id"])
        if a is None:
            problems.append(f"{t['task_id']}: not answered")
            continue
        g = a["grade"]
        if t["kind"] == "other":
            ids = set() if g == "none" else {x.strip() for x in g.split("|") if x.strip()}
            bad = ids - set(t["allowed"])
            if bad:
                problems.append(f"{t['task_id']}: {sorted(bad)} not among the allowed ids")
        elif g not in t["allowed"]:
            problems.append(f"{t['task_id']}: {g!r} is not one of {t['allowed']}")
    return problems


def grade_rows(tasks, fills, source, grader_default=""):
    """The grade rows a filled task file gives: kinds measure, asset, type,
    package_asset, other."""
    by_block = defaultdict(list)
    for t in tasks:
        by_block[t["block"]].append(t)
    rows = []
    now = utc_stamp()
    qsha = {}

    def q_of(kind, label_set, label_id):
        key = (kind, label_set, label_id)
        if key not in qsha:
            if kind in ("measure", "asset"):
                qsha[key] = Q.sha(Q.graded_questions(label_set)[0][label_id])
            elif kind == "type":
                qsha[key] = Q.sha(next(iter(Q.type_questions(label_set).values()))[label_id])
            elif kind == "package_asset":
                qsha[key] = Q.sha(Q.package_asset_questions()[label_id])
            else:
                qsha[key] = ""
        return qsha[key]

    def row(t, kind, label_set, label_id, grade, item_sha=None, weight=None, question_sha=None):
        a = fills[t["task_id"]]
        return {"kind": kind, "label_set": label_set, "label_id": label_id, "item_sha": item_sha or t["item_sha"],
                "design": t["design"], "grade": grade, "grader": a.get("grader") or grader_default,
                "source": source, "question_sha": q_of(kind, label_set, label_id) if question_sha is None else question_sha,
                "stratum": "|".join(t.get("strata", [])), "weight": weight or t["weight"],
                "note": a.get("rationale", ""), "graded_at": now}
    for block, ts in by_block.items():
        measures = {}
        for t in ts:
            g = fills[t["task_id"]]["grade"]
            if g == "unsure":
                continue
            if t["kind"] == "measure":
                measures[t["label_set"]] = (int(g), t)
                rows.append(row(t, "measure", t["label_set"], t["label_id"], g))
            elif t["kind"] == "type":
                parent = measures.get(t["label_set"])
                if parent and draws.counts_as_right(parent[0]):
                    rows.append(row(t, "type", t["label_set"], t["label_id"], g))
            elif t["kind"] in ("asset", "package_asset"):
                rows.append(row(t, t["kind"], t["label_set"], t["label_id"], g))
            elif t["kind"] == "other":
                ids = set() if g == "none" else {x.strip() for x in g.split("|") if x.strip()}
                for i in sorted(ids):
                    is_asset = any(a["id"] == i for a in Q.load(Q.ASSETS)[0])
                    rows.append(row(t, "other", Q.ASSETS if is_asset else i, i if is_asset else "", "yes",
                                    question_sha=""))
    return rows


GRADE_COLS = ["kind", "label_set", "label_id", "item_sha", "design", "grade", "grader", "source",
              "question_sha", "stratum", "weight", "note", "graded_at"]


def store_grades(conn, rows):
    """Upsert grade rows: a later grade of the same item under the same label and design replaces an
    earlier one; an older one (a re-import of a file read before a newer fill) never replaces a newer."""
    with conn.transaction():
        for r in rows:
            conn.execute(
                f"INSERT INTO {db.STORE}.grades ({', '.join(GRADE_COLS)}) VALUES ({', '.join(['%s'] * len(GRADE_COLS))}) "
                f"ON CONFLICT (kind, label_set, label_id, item_sha, design) DO UPDATE SET "
                + ", ".join(f"{c} = EXCLUDED.{c}" for c in GRADE_COLS[5:])
                + f" WHERE {db.STORE}.grades.graded_at IS NULL OR EXCLUDED.graded_at >= {db.STORE}.grades.graded_at",
                [r[c] for c in GRADE_COLS])
    conn.commit()
    return len(rows)


def fill(conn, data, seed, path, grader="", log=print):
    """Read a fill file against the seed's tasks, refuse anything off the
    list, store the grades."""
    tasks = draws.read_tasks(data, seed)
    fills = read_fills(path)
    problems = check_fills(tasks, fills)
    if problems:
        for p in problems[:30]:
            log(f"  {p}")
        raise SystemExit(f"check: {len(problems)} problem(s) in {path}; nothing stored")
    rows = grade_rows(tasks, fills, os.path.basename(path), grader)
    n = store_grades(conn, rows)
    log(f"check: {n} grades stored from {len(fills)} answers (seed {seed})")
    return n


def spotcheck(data, seed, fills_path, out_path):
    """A thin workbook for a person to check an agent's fills: one row per
    task with the agent's grade and rationale and a blank human_grade."""
    import openpyxl
    tasks, fills = draws.read_tasks(data, seed), read_fills(fills_path)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "spot check"
    cols = ["task_id", "kind", "label_name", "sentence", "paragraph", "package", "commitment", "grade",
            "rationale", "human_grade", "allowed"]
    ws.append(cols)
    for t in tasks:
        a = fills.get(t["task_id"], {})
        ws.append([t["task_id"], t["kind"], t.get("label_name", ""), t.get("sentence", ""), t.get("paragraph", ""),
                   t.get("package", ""), t.get("commitment", ""), a.get("grade", ""), a.get("rationale", ""), "",
                   "|".join(t["allowed"])])
    ws.freeze_panes = "B2"
    wb.save(out_path)
    return out_path


# ---------------------------------------------------------------- import of the file sheets

def import_file_grades(conn, data, log=print):
    """The grades of the file-based sheets (data/labels/*_units.csv,
    package_assets.csv) into the store; run again, an older grade never replaces a newer one (store_grades)."""
    import glob
    rows = []
    now = utc_stamp()
    for path in sorted(glob.glob(where(data, "labels", "*_units.csv"))):
        name = os.path.basename(path)[:-len("_units.csv")]
        types = {t["type_id"] for t in labels.load_types(name)} if name != Q.ASSETS else set()
        for r in files.iter_csv(path):
            if r.get("grade", "") == "":
                continue
            design = "eval" if (r.get("stratum") or "").startswith("eval") else "train"
            base = {"item_sha": r["text_sha256"], "design": design, "grader": "person",
                    "source": r.get("source", path), "question_sha": r.get("question_sha256", ""),
                    "stratum": r.get("stratum", ""), "weight": float(r.get("weight") or 1.0),
                    "note": "", "graded_at": r.get("graded_on") or now}
            if (r.get("stratum") or "").endswith("outside"):
                if draws.counts_as_right(r["grade"]):
                    rows.append(dict(base, kind="other", label_set=name, label_id="", grade="yes"))
                continue
            rows.append(dict(base, kind="asset" if name == Q.ASSETS else "measure", label_set=name,
                             label_id=r["label_id"], grade=r["grade"]))
            t = (r.get("type") or "").strip()
            if t and draws.counts_as_right(r["grade"]) and types:
                yes = set(t.split("|")) - {"", "none"}
                for tid in sorted(types):
                    rows.append(dict(base, kind="type", label_set=name, label_id=tid,
                                     grade="yes" if tid in yes else "no"))
    for r in files.iter_csv(where(data, "labels", "package_assets.csv")):
        a = (r.get("answer") or r.get("applies") or "").strip().lower()
        if a in ("yes", "no"):
            rows.append({"design": "eval" if (r.get("stratum") or "").startswith("eval") else "train",
                         "grader": "person", "source": r.get("source", "package_assets.csv"),
                         "question_sha": r.get("question_sha256", ""), "stratum": r.get("stratum", ""),
                         "weight": float(r.get("weight") or 1.0), "note": "",
                         "graded_at": r.get("graded_on") or now, "kind": "package_asset",
                         "label_set": Q.ASSETS, "label_id": r["asset_id"],
                         "item_sha": r["package_sha256"], "grade": a})
    seen = {}
    for r in rows:                                   # the latest grade of an item wins
        k = (r["kind"], r["label_set"], r["label_id"], r["item_sha"], r["design"])
        if k not in seen or r["graded_at"] >= seen[k]["graded_at"]:
            seen[k] = r
    n = store_grades(conn, list(seen.values()))
    yes_no = sum(1 for r in seen.values() if r["kind"] == "package_asset")
    log(f"check: {n} grades imported from the file sheets; {yes_no} of them are package-asset yes/no answers, "
        f"which the fit does not read (it reads 0-3 grades)")
    return n
