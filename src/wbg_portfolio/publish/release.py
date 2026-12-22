#!/usr/bin/env python3
"""Data releases: which data, made by which code, from which inputs.

A release is a snapshot of the store's outputs with everything needed to say
where they came from:

  code      the git commit that made them, and whether the checkout had
            uncommitted changes to the code or the hand-kept inputs
  inputs    SHA-256 of the cohort and of every taxonomy file, the control
            panel's settings; the PDF reader's version; when each project was
            last fetched
  tables    every output table: rows and SHA-256
  runs      the search runs present, by version

Its id is a hash of the tables, the inputs and the control panel's settings, so
the same data read at the same thresholds is the same release however often it
is cut, and a changed threshold is a new one; the commit that first made it is
recorded. A release records checksums, not a copy of the tables: two releases
say whether a table changed, not how.

Reads  data/ (the outputs below), inputs/, data/reports/stages.json
Writes data/releases/<id>/manifest.json,
       data/releases/index.csv            one row per release, oldest first

  PYTHONPATH=src python3 -m wbg_portfolio.publish.release            cut a release if the data changed; print it
  PYTHONPATH=src python3 -m wbg_portfolio.publish.release --status   the current release, the code it was made
                                    with, and whether that code is current
"""
import argparse, csv, glob, hashlib, json, os, re, subprocess, sys

from wbg_portfolio.shared.paths import REPO as ROOT
from wbg_portfolio.shared.paths import data_root, where  # noqa: E402
from wbg_portfolio.shared import control_panel, labels  # noqa: E402
from wbg_portfolio.shared.dates import utc_stamp  # noqa: E402

# The tables a release covers: everything a reader or Postgres sees.
TABLES = [
    ("projects", ("projects",)),
    ("documents", ("documents",)),
    ("paragraphs", ("appraisal", "paragraphs.csv")),
    ("sentences", ("appraisal", "sentences.csv")),
    ("rejected", ("appraisal", "rejected.csv")),
    ("document_parts", ("appraisal", "document_parts.csv")),
    ("components", ("appraisal", "components.csv")),
    ("packages", ("procurement", "packages.csv")),
    ("superseded_packages", ("procurement", "superseded_packages.csv")),
    ("notices", ("procurement", "notices.csv")),
    ("awards", ("procurement", "awards.csv")),
    ("sentence_index", ("embeddings", "sentence_index.csv")),
]
# classify_runs is written blank: it is a column of the stored data/releases/index.csv, whose header stays.
INDEX_COLS = ["release_id", "created_at", "commit", "code_dirty", "paragraphs", "packages",
              "notices", "awards", "sentences_embedded", "search_runs", "classify_runs"]


from wbg_portfolio.shared.paths import file_sha256 as sha256_file  # noqa: E402


def _rows(path):
    with open(path, "rb") as fh:
        return max(sum(1 for _ in fh) - 1, 0)


def _git(*args, answers=(0,)):
    """(git's exit code, its output); an exit code outside answers stops with git's own message, so a
    release never records a blank commit or a clean checkout it could not check."""
    try:
        out = subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"release: git {' '.join(args)} could not run ({exc})") from exc
    if out.returncode not in answers:
        raise SystemExit(f"release: git {' '.join(args)} failed: {out.stderr.strip() or out.returncode}")
    return out.returncode, out.stdout.strip()


def _is_ancestor(commit, of):
    return _git("merge-base", "--is-ancestor", commit, of, answers=(0, 1))[0] == 0


def code_state():
    """The commit the code is at, and whether the code or the hand-kept
    inputs differ from it."""
    return {"commit": _git("rev-parse", "HEAD")[1],
            "dirty": bool(_git("status", "--porcelain", "--", "src", "inputs", "sql",
                               "run.sh", "wbg_portfolio", "analysis/labels")[1])}


def _library():
    from importlib.metadata import PackageNotFoundError, version
    try:
        return {"pdfplumber": version("pdfplumber")}
    except PackageNotFoundError:           # a release recorded where the PDF reader is not installed
        return {"pdfplumber": "unknown"}


def _fetched(data):
    """For each fetch kind, how many projects and the latest fetch date."""
    path = where(data, "reports", "stages.json")
    if not os.path.exists(path):
        return {}                   # no stage has run here yet; status() says no fetch date is recorded
    try:
        with open(path, encoding="utf-8") as fh:
            fetched = json.load(fh).get("fetched", {})
    except (OSError, ValueError) as exc:
        raise SystemExit(f"release: {path} cannot be read ({exc}); fetch dates are taken from it. "
                         "Restore it from the box or run ./wbg_portfolio prepare") from exc
    # A project fetched before stages.json existed is stamped "before
    # stages.json"; as text it sorts after every ISO date, so the latest
    # date is taken over the dates alone (it was loaded as NULL: the
    # Overview's blank "procurement fetched").
    def latest(v):
        dates = [d for d in v.values() if re.match(r"\d{4}-\d{2}-\d{2}", str(d))]
        return max(dates) if dates else ""
    return {k: {"projects": len(v), "latest": latest(v)} for k, v in sorted(fetched.items())}


def _runs(data, kind):
    return sorted(os.path.basename(d) for d in glob.glob(where(data, kind, "*-*"))
                  if os.path.exists(os.path.join(d, "manifest.json"))
                  and not os.path.basename(d).startswith("smoke_"))


def manifest(data):
    tables = {}
    for name, spec in TABLES:
        path = where(data, *spec)
        if os.path.exists(path):
            tables[name] = {"rows": _rows(path), "sha256": sha256_file(path)}
    inputs = {"cohort_sha256": sha256_file(os.path.join(ROOT, "inputs", "config",
                                                        "cohort.csv")),
              "taxonomy": {os.path.relpath(p, ROOT): sha256_file(p) for d in labels.LABEL_DIRS
                           for p in sorted(glob.glob(os.path.join(d, "*.csv")))},
              "control_panel": {k: v for k, v in sorted(control_panel.settings().items())},
              "libraries": _library()}
    code = code_state()
    runs = {"search": _runs(data, "search")}
    # The data's identity: the same tables from the same inputs are the same
    # release whatever commit is checked out now, and whatever library
    # version is installed now (that is recorded, not identifying); the commit
    # that first made it is recorded when it is cut.
    identity = {k: v for k, v in inputs.items() if k != "libraries"}
    ident = hashlib.sha256(json.dumps([tables, identity, runs],
                                      sort_keys=True).encode()).hexdigest()[:10]
    return {"release_id": f"r-{ident}", "code": code, "inputs": inputs,
            "fetched": _fetched(data), "tables": tables, "runs": runs}


def cut(data, log=print, m=None):
    """The current release id, writing the release if it is new. m is manifest(data) when the caller
    has it already."""
    m = m or manifest(data)
    folder = where(data, "releases", m["release_id"])
    # Known only when both its manifest and its index row exist: an
    # interrupted cut is finished on the next one, not taken as done.
    if os.path.exists(os.path.join(folder, "manifest.json")) and \
            any(r["release_id"] == m["release_id"] for r in releases(data)):
        log(f"release {m['release_id']}: unchanged")
        return m["release_id"]
    m["created_at"] = utc_stamp()
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "manifest.json.part"), "w", encoding="utf-8") as fh:
        json.dump(m, fh, indent=1, sort_keys=True)
    os.replace(os.path.join(folder, "manifest.json.part"), os.path.join(folder, "manifest.json"))
    index = where(data, "releases", "index.csv")
    new = not os.path.exists(index)
    t = m["tables"]
    with open(index, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=INDEX_COLS, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow({"release_id": m["release_id"], "created_at": m["created_at"],
                    "commit": m["code"]["commit"][:12],
                    "code_dirty": str(m["code"]["dirty"]).lower(),
                    **{k: t.get(k, {}).get("rows", "") for k in
                       ("paragraphs", "packages", "notices", "awards")},
                    "sentences_embedded": t.get("sentence_index", {}).get("rows", ""),
                    "search_runs": "|".join(m["runs"]["search"]), "classify_runs": ""})
    log(f"release {m['release_id']}: new ({m['created_at']}, commit "
        f"{m['code']['commit'][:12]}{', with uncommitted changes' if m['code']['dirty'] else ''})")
    return m["release_id"]


def releases(data):
    path = where(data, "releases", "index.csv")
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def status(data):
    """Lines saying what data is current, from which code, and whether the
    code or the data is behind."""
    m = manifest(data)
    known = {r["release_id"]: r for r in releases(data)}
    head = m["code"]["commit"]
    # empty when there is no origin/main (a checkout with no remote), which is not an error
    remote = _git("for-each-ref", "--format=%(objectname)", "refs/remotes/origin/main")[1]
    # origin/main as last fetched: this does not fetch, so the line is as
    # fresh as the last git fetch or pull.
    if not remote or remote == head:
        against = "" if not remote else " = origin/main (as last fetched)"
    elif _is_ancestor(head, remote):
        against = f" - behind origin/main {remote[:12]} (as last fetched): run git pull"
    else:
        against = f" - not on origin/main {remote[:12]} (as last fetched)"
    lines = [f"code:     {head[:12]}" + (" (uncommitted changes)" if m["code"]["dirty"] else "")
             + against]
    if m["release_id"] in known:
        r = known[m["release_id"]]
        lines.append(f"data:     release {r['release_id']} cut {r['created_at']} "
                     f"with commit {r['commit']}")
    else:
        lines.append(f"data:     the store differs from every release ({m['release_id']} "
                     f"would be new): run ./wbg_portfolio release")
    try:
        from wbg_portfolio.prepare import state
        stale = state.stale_builds(data)
    except Exception as exc:                          # noqa: BLE001
        lines.append(f"stages:   could not check whether they are up to date: {exc}")
    else:
        lines.append("stages:   " + ("all up to date with this code" if not stale else
                                     f"out of date: {', '.join(stale)} - run ./wbg_portfolio prepare"))
    for kind, f in m["fetched"].items():
        lines.append(f"fetched:  {kind:<12} {f['projects']} projects, latest {f['latest']}")
    if not m["fetched"]:
        lines.append("fetched:  no fetch date recorded (data/reports/stages.json is missing or lists none)")
    lines.append(f"runs:     search {', '.join(m['runs']['search']) or 'none'}")
    return lines


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default=data_root())
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args()
    if args.status:
        print("\n".join(status(args.data)))
    else:
        cut(args.data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
