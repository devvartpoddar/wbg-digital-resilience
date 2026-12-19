"""Bring the store up to date for a selection: fetch what is missing, then rebuild every cleaned
table whose code or inputs changed (the fetch and prepare stages of a run, and ./wbg_portfolio
prepare). The fingerprints it compares are kept by src/wbg_portfolio/prepare/state.py."""
import datetime

from wbg_portfolio import stage_processes
from wbg_portfolio.shared import long_steps, selection
from wbg_portfolio.shared.paths import data_root
from wbg_portfolio.prepare import state

FETCHES = (("appraisal", "fetch/documents.py"), ("procurement", "fetch/procurement.py"),
           ("projects", "fetch/projects.py"))


def bring_up_to_date(sel=None, update=False, data=None, fetch=True, refresh_projects=False):
    """Bring the store up to date for a selection.

    1. Fetching: each selected project not fetched before - or every selected
       project with update=True - is fetched (appraisal documents, then
       procurement plans, notices and awards).
    2. Every later stage runs over the whole store, from its caches, only if
       its code or inputs changed since it last ran."""
    data = data or data_root()
    sel = sel if sel is not None else selection.select()
    record = state.load(data)
    ran = []
    new_procurement = _fetch_missing(sel, record, data, update, refresh_projects, ran) if fetch else []
    _rebuild(record, data, ran)
    # A plan's PDF is downloaded only once the cleaned packages draw on that plan, which they cannot
    # before their first clean. So when procurement was fetched for projects in this run and the clean
    # then ran, the plan PDFs are fetched now (the listings come from disk) and the stages that read
    # them run once more, instead of leaving them for a later --update that may never come.
    if new_procurement and "clean_procurement" in ran:
        stage_processes.run_file("fetch/procurement.py", "--plan-pdfs-only", "--projects",
                                 ",".join(new_procurement), data=data)
        _rebuild(record, data, ran)
    if not ran and not record.get("load_pending"):
        print("nothing to do: every stage is up to date", flush=True)
        return
    if not ran:
        print("the stages are up to date but the last load into Postgres did not finish: loading", flush=True)
    # The corpus changed: record it and put it where it is read, in one go. The load is marked as owed
    # before it starts and cleared only when it ends, so a load that failed or was stopped runs again
    # on the next run even though every stage's files are up to date.
    record["load_pending"] = True
    state.save(data, record)
    stage_processes.run_file("publish/release.py", data=data)
    stage_processes.run_file("publish/corpus_tables.py", data=data)
    record.pop("load_pending", None)
    state.save(data, record)


def _fetch_missing(sel, record, data, update, refresh_projects, ran):
    """Fetch what the selection lacks, one kind at a time; the projects whose procurement was
    fetched now."""
    new_procurement = []
    # UTC, like every other timestamp the pipeline records.
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    for kind, script in FETCHES:
        done = record.setdefault("fetched", {}).setdefault(kind, {})
        # Project records (status, closing date, commitment) change under a
        # restructuring or an extension: an open project's record is
        # fetched again once it is PROJECT_REFRESH_DAYS old; a closed
        # one's is not. Documents and procurement are fetched once, and
        # again with --update.
        failed = record.setdefault("failed", {}).setdefault(kind, {})
        todo = [p for p in sel.ids if update or p not in done
                or (kind == "projects" and (refresh_projects
                                            or state.record_due(p, done[p], today, data)))]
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
        stage_processes.run_file(script, *args, data=data)
        # Only what the fetch says it fully read counts as fetched; a
        # project whose request failed is tried again (above).
        ok, not_ok = state.fetch_status(data, kind, todo)
        for p in ok:
            done[p] = today
            failed.pop(p, None)
        for p in not_ok:
            failed[p] = today
        if not_ok:
            print(f"{script}: {len(not_ok)} of {len(todo)} project(s) not fully fetched "
                  f"(why: reports/{script[:-3]}.txt): {', '.join(not_ok[:20])}"
                  + (" ..." if len(not_ok) > 20 else ""), flush=True)
        state.save(data, record)
        ran.append(script)
    return new_procurement


def _rebuild(record, data, ran):
    """Run each cleaning stage whose code, inputs or outputs changed; add its name to ran."""
    for name, script, code, inputs, outputs in state.TABLE_BUILDS:
        fp = state.fingerprint(data, code, inputs)
        rec = record.get("stages", {}).get(name)
        out = state.outputs(data, outputs)
        if rec and rec["in"] == fp and out is not None and rec["out"] == out:
            continue
        if stage_processes.run_file(script, data=data) == long_steps.PARTIAL:
            # Finished, but left items out (each named in its output): the next run runs it
            # again, which reads only those items (the rest come from its caches).
            print(f"-- {name}: some items were left out; this stage runs again next time", flush=True)
            record.setdefault("stages", {}).pop(name, None)
        else:
            record.setdefault("stages", {})[name] = {"in": state.fingerprint(data, code, inputs),
                                                     "out": state.outputs(data, outputs)}
        state.save(data, record)
        ran.append(name)
