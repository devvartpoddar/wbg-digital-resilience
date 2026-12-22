#!/usr/bin/env python3
"""Draft the run report as a note for the project folder in the notes vault.

Reads  data/reports/{fetch,clean,defects,fetch_procurement,clean_procurement,
       defects_procurement}.txt, the last run's stage times (run_stages.jsonl, as
       ./wbg_portfolio run writes them), and from Postgres the spend of that run's window
       (<store>.spend) and the evaluation's precision and recall per measure
       (<schema>.measure_quality_quoted: the sheet the measure page quotes). A
       database that cannot be read stops the note: a section left empty would
       read as no spend and no evaluation.
Writes data/reports/{date} {topic}.md

Reports do not belong in the repository. This writes a Markdown note in the
shape of the project folder's _template.md in the vault, into data/ (never
committed). The agent that ran the pipeline then copies it into the vault with
the notes tools - the project folder's Reports/ - and adds a line to the
project folder's README index. The control panel names the project's folder
(note.vault_folder) and its tag (note.project_tag). The pipeline itself never writes outside its own
folder.

The note carries numbers only. "Decisions needed" is left for whoever read the
output, because a script cannot know what is surprising.

  PYTHONPATH=src python3 -m wbg_portfolio.publish.run_note --topic "Cleaning run"
"""
import argparse, json, os, re, subprocess, sys
from datetime import date

from wbg_portfolio.shared import control_panel, db
from wbg_portfolio.shared.paths import REPO as ROOT
from wbg_portfolio.shared.paths import data_root, where  # noqa: E402

VAULT_FOLDER = control_panel.require("note.vault_folder")
PROJECT_TAG = control_panel.require("note.project_tag")

DEFECT_ROW = re.compile(r"^(.+?)\s{2,}(\d[\d,]*)\s+([\d.]+)%\s+(defect|soft|source)\s*$")


def read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def grab(text, label):
    m = re.search(rf"^\s*{re.escape(label)}\s*:?\s*([\d,]+)", text, re.M)
    return m.group(1) if m else "?"


def defect_rows(text):
    """(name, hits, share, severity) for every row of a defects report."""
    out = []
    for line in text.splitlines():
        m = DEFECT_ROW.match(line.rstrip())
        if m:
            out.append((m.group(1).strip(), int(m.group(2).replace(",", "")),
                        float(m.group(3)), m.group(4)))
    return out


def commit():
    try:
        return subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


SPEND_GROUP = (
    ("asset_second", "classify"),
    ("asset_subtype", "classify"),
    ("asset:", "classify"),
    ("types:", "measure"),
    ("type_place", "measure"),
    ("second:", "measure"),
    ("policy", "measure"),
    ("digital", "measure"),
    ("link:", "link"),
    ("package_asset", "link"),
    ("package_measure", "link"),
)


def fold_spend(rows):
    """(stage, calls, US$) of a run's ledger, folded into the pipeline stage that paid.

    The ledger names the step that paid (`types:<set>`, `asset_second`, `second:<set>:chat`,
    `link:assets`, `package_measure:<set>`); the note's table prints only the pipeline
    stage names, so every step must fold into one of them - a step left under its own
    name is silently dropped from the table and the run's cost is understated.
    """
    got = {}
    for stage, _steps, calls, cost in rows or []:
        group = next((g for pre, g in SPEND_GROUP if stage.startswith(pre)), stage.split(":")[0])
        c, k = got.get(group, (0, 0.0))
        got[group] = (c + int(calls), k + float(cost))
    return [(g, c, k) for g, (c, k) in got.items()]


def _unlisted_spend(spend, stages):
    """A line for ledger steps that fold into no stage of the table, so a new step never understates cost."""
    left = {g: v for g, v in spend.items() if g not in stages}
    if not left:
        return []
    return ["- Spend under steps outside the table: "
            + "; ".join(f"{g} ({c:,} calls, US${k:.2f})" for g, (c, k) in sorted(left.items())) + "."]


def runs(data):
    """(every run ./wbg_portfolio run recorded, oldest first; how many lines could not be read). Empty
    when it has written nothing yet."""
    path = where(data, "reports", "run_stages.jsonl")
    try:
        with open(path, encoding="utf-8") as fh:
            rows = [line for line in fh.read().splitlines() if line.strip()]
    except OSError:
        return [], 0
    out, unreadable = [], 0
    for line in rows:
        try:
            out.append(json.loads(line))
        except ValueError:
            unreadable += 1
    return out, unreadable


def earlier(run, all_runs, keep=5):
    """(started, total seconds, stages) for the runs before the one reported, so
    a note written after a repeat run still shows what the earlier ones cost.
    Oldest first; the tail is kept."""
    out = []
    for r in all_runs:
        if r is run:
            break
        secs = r.get("seconds") or {}
        out.append((r.get("started", "?"), sum(float(v) for v in secs.values()),
                    ", ".join(secs)))
    return sorted(out)[-keep:]


def spend_by_stage(run):
    """(stage, calls, US$) from the spend ledger, for the run's own window. The
    ledger records one row per step (types:<set>, link:assets); a step is
    folded into the pipeline stage that asked it."""
    if not run:
        return []
    sql = ("SELECT stage, coalesce(count(*), 0), coalesce(sum(calls), 0), coalesce(sum(cost_usd), 0) "
           f"FROM {db.STORE}.spend WHERE at >= %s AND at <= %s GROUP BY stage")
    rows = _query(sql, (run["started"], run["ended"]))
    return fold_spend(rows)


def quality():
    """(label_set, sheet, graded units, precision, recall) per graded measure at its floor, from the
    sheet the measure page quotes (<schema>.measure_quality_quoted: holdout, else evaluation, else
    training; one rule, sql/views/17_measure_pages.sql)."""
    return _query("SELECT label_set, graded_sheet, graded_units, precision, recall "
                  f"FROM {db.SCHEMA}.measure_quality_quoted ORDER BY label_set")


# What a quoted sheet's figures are, in the note's words.
SHEET_WORDS = {"holdout": "the evaluation sample's held-back sheet, graded by three models: the figures to quote",
               "evaluation": "an evaluation draw, which fits nothing: figures to quote",
               "training": "a training sheet, the hard cases that fit the layers: upper estimates"}


def _query(sql, params=()):
    """The rows of one read of Postgres; a database that cannot be read stops the note."""
    import psycopg
    try:
        with psycopg.connect(db.DSN) as conn:
            return conn.execute(sql, params).fetchall()
    except psycopg.Error as exc:
        raise SystemExit(f"run_note: could not read Postgres ({str(exc).splitlines()[0]}); "
                         "the note needs the spend and the evaluation") from exc


def build(data, topic, today):
    """The run note as text. One page laid out top to bottom from the reports; the two halves (reading, laying out) share every local, so it is not split."""
    fetch = read(where(data, "reports", "fetch.txt"))
    clean = read(where(data, "reports", "clean.txt"))
    found = read(where(data, "reports", "defects.txt"))
    pclean = read(where(data, "reports", "clean_procurement.txt"))
    pfound = read(where(data, "reports", "defects_procurement.txt"))

    rows = [
        ("Appraisal documents", grab(fetch, "documents written")),
        ("  cleaned (read from the PDF)", grab(clean, "documents cleaned")),
        ("  not cleaned", grab(clean, "documents not cleaned")),
        ("Paragraphs kept", grab(clean, "paragraphs kept")),
        ("  given to the model", grab(clean, "given to the model (for_model)")),
        ("Paragraphs dropped", grab(clean, "paragraphs dropped")),
        ("Sentences", grab(clean, "sentences")),
        ("Procurement packages", grab(pclean, "packages (one row each)")),
        ("Notices", grab(pclean, "notices rows")),
        ("Awards", grab(pclean, "awards rows")),
    ]
    # Looked up by label, so adding a row cannot shift what the summary says.
    got = dict(rows)
    problems = []
    for name, text, report in (("appraisal", found, "defects.txt"), ("procurement", pfound, "defects_procurement.txt")):
        if not text.strip():
            problems.append(f"- {name}: no defects report (`data/reports/{report}` is missing or empty): "
                            "run `./wbg_portfolio defects`")
        for name_of_defect, hits, share, sev in defect_rows(text):
            if hits:
                problems.append(f"- {name}, {sev}: {name_of_defect}: {hits:,} ({share:.2f}%)")
    defects = sum(1 for p in problems if ", defect:" in p)

    all_runs, unreadable = runs(data)
    run = all_runs[-1] if all_runs else None
    timing = (run or {}).get("seconds") or {}
    spend = {g: (c, k) for g, c, k in spend_by_stage(run)}
    qual = quality()
    stages = list(timing)       # the log keeps the stages in the order the run sheet walked them

    lines = [
        "---",
        f"date: {today}",
        "type: report",
        f"project: {PROJECT_TAG}",
        "workstream: infra-resilience",
        f"run: {(run or {}).get('started', today)[:10]}",
        f"commit: {commit()}",
        f"tags: [report, project/{PROJECT_TAG}, ws/infra-resilience]",
        "---",
        "",
        f"# {topic}",
        "",
        "## Summary",
        f"- {got['Appraisal documents']} appraisal documents, {got['Paragraphs kept']} "
        f"paragraphs ({got['  given to the model']} given to the model) and "
        f"{got['Sentences']} sentences; {got['Procurement packages']} procurement packages.",
        f"- {defects} defect-level counts with hits"
        + (" - see Problems found." if defects else "."),
        "",
        "## What ran",
        "- The pipeline (`./wbg_portfolio run`, which `./run.sh` runs), from the main checkout.",
        "",
        "## Numbers",
        "| | Count |",
        "|---|---|",
    ] + [f"| {k} | {v} |" for k, v in rows] + [
        "",
        "## Time and spend by stage",
    ] + ([f"- The last run started {run['started']} and ended {run['ended']}"
          + ("; it stopped on a failed stage." if run.get("ended_early") else ".")]
         if run else ["- No run has written `data/reports/run_stages.jsonl` yet."]) + (
        [f"- {unreadable} unreadable line(s) of `data/reports/run_stages.jsonl` were skipped: the run named "
         "above may not be the latest."] if unreadable else []) + (
        ["", "| Stage | Wall clock | Model calls | US$ |", "|---|---|---|---|"]
        + [f"| {s} | {float(timing[s]):.0f} s | {spend.get(s, (0, 0))[0]:,} | "
           f"{spend.get(s, (0, 0))[1]:.2f} |" for s in stages]
        + [f"| all | {sum(float(timing[s]) for s in stages):.0f} s | "
           f"{sum(spend.get(s, (0, 0))[0] for s in stages):,} | "
           f"{sum(spend.get(s, (0, 0))[1] for s in stages):.2f} |"]
        if stages else ["- The run recorded no stage time."]) + (
        ["- Earlier runs recorded: "
         + "; ".join(f"{s} ({t:.0f} s: {st})" for s, t, st in earlier(run, all_runs)) + "."]
        if earlier(run, all_runs) else []) + _unlisted_spend(spend, stages) + [
        "",
        "## Evaluation: precision and recall at the floor",
    ] + (["- Each measure's sheet is the one its page quotes: "
          + "; ".join(f"{k}, {v}" for k, v in SHEET_WORDS.items()) + ".",
          "", "| Measure | Sheet | Graded sentences | Precision | Recall |", "|---|---|---|---|---|"]
         + [f"| {r[0]} | {r[1]} | {int(r[2]):,} | {float(r[3]):.2f} | {float(r[4]):.2f} |" for r in qual]
         if qual else ["- No evaluation has been run (`./wbg_portfolio check evaluate`)."]) + [
        "",
        "## Problems found",
    ] + (problems or ["- None: every defect count is at zero."]) + [
        "",
        "## Decisions needed",
        "- (for the reader to fill in)",
        "",
        "## Files",
        "- Review sheets: `data/review/` in the project folder.",
        "- Full reports: `data/reports/*.txt`.",
        f"- Postgres: schema `{db.SCHEMA}` (store `{db.STORE}`).",
        "",
    ]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=data_root())
    ap.add_argument("--topic", default="Pipeline run")
    ap.add_argument("--date", default=date.today().isoformat())
    args = ap.parse_args()
    out_dir = where(args.data, "reports")
    os.makedirs(out_dir, exist_ok=True)
    dest = os.path.join(out_dir, f"{args.date} {args.topic}.md")
    with open(dest, "w", encoding="utf-8") as fh:
        fh.write(build(args.data, args.topic, args.date))
    print(f"wrote {dest}")
    print("next: copy it to the notes vault at "
          f"{VAULT_FOLDER}/Reports/{os.path.basename(dest)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
