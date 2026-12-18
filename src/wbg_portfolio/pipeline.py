"""The run sheet: the pipeline's stages in order, one line each (STAGES, below the stage
functions), and the run that walks them.

    ./wbg_portfolio run [--from S] [--to S] [--only S]

A run goes from fetch to publish, or any stretch of it; `defects` runs only when named. The
corpus stages (fetch, prepare) skip what is up to date by fingerprint
(src/wbg_portfolio/prepare/state.py). The model stages share one process, one Postgres connection
and one reading of the corpus, and ask only what the answer store lacks
(src/wbg_portfolio/decide/ask.py). A failed stage stops the run; a run again resumes from the
store. docs/method/running.md says what each stage reads, writes and costs."""
import datetime, json, os, subprocess, sys, time
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor

from wbg_portfolio.shared import db, labels, selection
from wbg_portfolio.shared import long_steps
from wbg_portfolio.shared import openrouter
from wbg_portfolio.shared.spend import close_window, open_window
from wbg_portfolio.shared.paths import PACKAGE, REPO, data_root, where
from wbg_portfolio.prepare import state
from wbg_portfolio.decide import ask, funnel, second_look
from wbg_portfolio.decide import links
from wbg_portfolio.decide import types
from wbg_portfolio.publish import tables
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.decide.corpus import Corpus


# ------------------------------------------------------------------ the stages

def fetch(this):
    """What the selected projects lack, from the Bank's interfaces; then what that changes."""
    bring_up_to_date(this.selected(), update=this.args.update, data=this.data, fetch=True,
                     refresh_projects=this.args.refresh_projects)
    return True


def prepare(this):
    """The cleaned tables, rebuilt where their code or inputs changed; nothing is fetched."""
    bring_up_to_date(this.selected(), data=this.data, fetch=False)
    return True


def embed(this):
    run_file("search/embed.py", *this.dry_flag, "--context", "none", data=this.data)
    return True


def search(this):
    """Every label set's phrases against the vectors, the sets side by side."""
    return not _parallel(this.args.jobs, [Q.ASSETS, *this.sets],
                         lambda name: [["search/score.py", name, *this.dry_flag]], this.data)


def classify(this):
    """The asset map's first pass."""
    this.open_store(asks=True)
    return this.did(funnel.run(this.conn, this.data, Q.ASSETS, corpus=this.corpus, **this.kw))


def measure(this):
    """Every first pass, then the digital question (a sentence the first pass is unsure of or sure
    of, for any measure), then the measures' second looks only for sentences that may be digital,
    then the policy flag and the assets' second look and kinds (committed and digital sentences).
    The types need none of them, so they come after. Each step runs for every set before the
    next step starts, and a step that failed stops the stage there."""
    this.open_store(asks=True)
    c, data, corpus, sets, kw = this.conn, this.data, this.corpus, this.sets, this.kw
    ok = all([this.did(funnel.run(c, data, name, corpus=corpus, **kw)) for name in sets])
    ok = ok and this.did(second_look.digital(c, data, corpus, sets, every=this.every, **kw))
    ok = ok and all([this.did(second_look.measure_second(c, data, corpus, name, **kw)) for name in sets])
    ok = ok and all([this.did(step(c, data, corpus, sets, every=this.every, **kw))
                     for step in (second_look.policy, second_look.asset_second, second_look.asset_subtype)])
    return ok and all([_types(this, name) for name in sets])


def _types(this, name):
    """A measure's types: proposed where the written ones leave a gap, asked, then placed."""
    c, data, corpus = this.conn, this.data, this.corpus
    types.propose(c, data, corpus, name, api_key=this.key, dry_run=this.dry, projects=this.projects)
    return (this.did(types.types(c, data, corpus, name, **this.kw))
            and this.did(types.place_types(c, data, corpus, name, **this.kw)))


def link(this):
    """Which asset each package has, its second look and type, and its fit to the measures."""
    this.open_store(asks=True)
    c, data, corpus = this.conn, this.data, this.corpus
    if not this.did(links.package_assets(c, data, corpus, **this.kw)):
        return False
    return all([this.did(step(c, data, corpus, this.every, **this.kw))
                for step in (second_look.package_asset_second, second_look.package_asset_subtype,
                             links.package_measure)])


def publish(this):
    """Every decision table from the scores as the control panel reads them now, then the views."""
    this.open_store()
    if this.dry:
        return True
    if this.projects and os.environ.get("WBG_PUBLISH_SCOPED") != "1":
        print("  postgres: not written: a run over named projects would replace the "
              "cohort's rows (set WBG_PUBLISH_SCOPED=1 for a scratch database)")
    else:
        tables.publish(this.conn, this.data, corpus=this.corpus)
    return True


def defects(this):
    run_file("prepare/defects.py", data=this.data, tail=2)
    return True


# The run sheet. paid: the stage can call a model that is paid for (the embedding model
# included), so a run of it needs --max-spend. named_only: left out unless --to or --only names it.
Stage = namedtuple("Stage", "name run paid named_only", defaults=(False,))
STAGES = (
    Stage("fetch",    fetch,    paid=False),
    Stage("prepare",  prepare,  paid=False),
    Stage("embed",    embed,    paid=True),
    Stage("search",   search,   paid=True),
    Stage("classify", classify, paid=True),
    Stage("measure",  measure,  paid=True),
    Stage("link",     link,     paid=True),
    Stage("publish",  publish,  paid=False),
    Stage("defects",  defects,  paid=False, named_only=True),
)
NAMES = tuple(s.name for s in STAGES)


def stages_between(start=None, stop=None, only=None):
    """The names of the stages a run walks: one, or from start to stop, to publish when no stop is given."""
    if only:
        return [only]
    i = NAMES.index(start) if start else 0
    j = NAMES.index(stop) if stop else max(n for n, s in enumerate(STAGES) if not s.named_only)
    if j < i:
        raise SystemExit(f"run: --to {stop} comes before --from {start}")
    return list(NAMES[i:j + 1])


# ------------------------------------------------------------------ the run

class Run:
    """What the stages of one run share: the command's arguments, the data folder, the projects,
    the measures, and for the model stages one connection and one reading of the corpus, opened
    when the first of them needs it."""

    def __init__(self, args, data, selected, projects):
        self.args, self.data, self.selected, self.projects = args, data, selected, projects
        self.dry = args.dry_run
        self.dry_flag = ["--dry-run"] if self.dry else []
        self.every = [n for n in labels.label_sets() if n != Q.ASSETS]
        self.sets = args.measures or self.every
        self.key = ""
        self.conn = self.corpus = None
        self.store_checked = False

    @property
    def kw(self):
        """What every asking step takes."""
        return dict(api_key=self.key, dry_run=self.dry, workers=self.args.workers, projects=self.projects)

    def did(self, result):
        """Whether an asking step finished: it returns None when a request failed. A dry run asks
        nothing, so it always has."""
        return result is not None or self.dry

    def open_store(self, asks=False):
        """The connection and the corpus, opened once. A stage that asks also prints what it
        covers and, once a run, checks the answer store is the one it expects."""
        if self.conn is None:
            self.conn = db.connect()
            db.ensure(self.conn)
            self.corpus = Corpus(self.data)
        if asks:
            print(self.corpus.scope_note())
            if not self.store_checked:
                db.check_store(self.conn, fresh=getattr(self.args, "fresh_store", False))
                self.store_checked = True

    def close(self):
        """Left open, the connection's last read holds a lock that a later drop in the same
        process waits on."""
        if self.conn is not None:
            self.conn.close()


def run(args, data, selected, projects):
    """The pipeline, or any stretch of it. selected() gives the cohort projects the fetch and
    prepare stages cover; projects is the ids a run over named projects is cut to, else None.
    The connection is closed however the run ends."""
    this = Run(args, data, selected, projects)
    try:
        return _walk(this)
    finally:
        this.close()


def _walk(this):
    args, data = this.args, this.data
    t_all = time.time()
    names = stages_between(args.from_stage, args.to_stage, args.only)
    if this.dry:
        names = [n for n in names if n not in ("fetch", "prepare")]
    stages = [s for s in STAGES if s.name in names]
    paid = [s.name for s in stages if s.paid]
    command = {"stages": names, "measures": sorted(this.sets), "projects": this.projects}
    if paid and not this.dry:
        if getattr(args, "max_spend", None) is None:
            raise SystemExit(f"run: {', '.join(paid)} can call a paid model; give --max-spend <US$> "
                             f"(what you expect it to cost), or --dry-run for the estimate")
        print(open_window(data, command, args.max_spend), flush=True)
    this.key = "" if this.dry else openrouter.key()
    timings = []
    for stage in stages:
        t0 = time.time()
        print(f"#### {stage.name}", flush=True)
        try:
            ok = stage.run(this)
        except subprocess.CalledProcessError as exc:
            # The step's own output, above, says why; this names the step.
            print(f"run: {exc.cmd[2] if len(exc.cmd) > 2 else exc.cmd} stopped with status "
                  f"{exc.returncode}", flush=True)
            ok = False
        timings.append((stage.name, time.time() - t0))
        if not ok:
            refused_report()
            print(f"run: {stage.name} failed; stopped. Run again to resume.")
            stage_times(data, t_all, timings, ended_early=True)
            return 1
    refused_report()
    print("run: " + ", ".join(f"{s} {t:.0f}s" for s, t in timings)
          + f"; everything {time.time() - t_all:.0f}s", flush=True)
    if not this.dry:
        stage_times(data, t_all, timings)
        if paid:
            close_window(data, command)
    return 0


def refused_report():
    """At the end of a run: the items the provider refused and the run skipped, if any."""
    ask.refused_report(lambda line: print("  " + line, flush=True))


def stage_times(data, started, timings, ended_early=False):
    """Append this run's wall clock per stage to data/reports/run_stages.jsonl,
    one line per run, so a run note (src/wbg_portfolio/publish/run_note.py) can report it without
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


# ------------------------------------------------------------------ fetch and prepare

def bring_up_to_date(sel=None, update=False, data=None, fetch=True, refresh_projects=False):
    """Bring the store up to date for a selection (./wbg_portfolio prepare, and the fetch and
    prepare stages of a run).

    1. Fetching: each selected project not fetched before - or every selected
       project with update=True - is fetched (appraisal documents, then
       procurement plans, notices and awards).
    2. Every later stage runs over the whole store, from its caches, only if
       its code or inputs changed since it last ran.

    Returns the names of the stages that ran."""
    data = data or data_root()
    sel = sel if sel is not None else selection.select()
    record = state.load(data)
    ran, new_procurement = [], []
    if fetch:
        # UTC, like every other timestamp the pipeline records.
        today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        for kind, script in (("appraisal", "fetch/documents.py"), ("procurement", "fetch/procurement.py"),
                             ("projects", "fetch/projects.py")):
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
            run_file(script, *args, data=data)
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

    def rebuild():
        for name, script, code, inputs, outputs in state.STAGES:
            fp = state.fingerprint(data, code, inputs)
            rec = record.get("stages", {}).get(name)
            if isinstance(rec, str):                 # a state file from before outputs
                rec = {"in": rec, "out": None}
            out = state.outputs(data, outputs)
            if rec and rec["in"] == fp and out is not None and rec["out"] in (None, out):
                if rec["out"] is None:
                    record["stages"][name] = {"in": fp, "out": out}
                    state.save(data, record)
                continue
            if run_file(script, data=data) == long_steps.PARTIAL:
                # Finished, but left items out (each named in its output): the next run runs it
                # again, which reads only those items (the rest come from its caches).
                print(f"-- {name}: some items were left out; this stage runs again next time", flush=True)
                record.setdefault("stages", {}).pop(name, None)
            else:
                record.setdefault("stages", {})[name] = {"in": state.fingerprint(data, code, inputs),
                                                         "out": state.outputs(data, outputs)}
            state.save(data, record)
            ran.append(name)

    rebuild()
    # A plan's PDF is downloaded only once the cleaned packages draw on that plan, which they cannot
    # before their first clean. So when procurement was fetched for projects in this run and the clean
    # then ran, the plan PDFs are fetched now (the listings come from disk) and the stages that read
    # them run once more, instead of leaving them for a later --update that may never come.
    if new_procurement and "clean_procurement" in ran:
        run_file("fetch/procurement.py", "--plan-pdfs-only", "--projects", ",".join(new_procurement), data=data)
        rebuild()
    if not ran and not record.get("load_pending"):
        print("nothing to do: every stage is up to date", flush=True)
        return ran
    if not ran:
        print("the stages are up to date but the last load into Postgres did not finish: loading", flush=True)
    # The corpus changed: record it and put it where it is read, in one go. The load is marked as owed
    # before it starts and cleared only when it ends, so a load that failed or was stopped runs again
    # on the next run even though every stage's files are up to date.
    record["load_pending"] = True
    state.save(data, record)
    run_file("publish/release.py", data=data)
    run_file("publish/corpus_tables.py", data=data)
    record.pop("load_pending", None)
    state.save(data, record)
    return ran or ["load"]


# ------------------------------------------------------------------ a stage's file as a process

def _python():
    box = "/opt/yggdrasil/venvs/work/bin/python"
    return os.environ.get("WBG_PY") or (box if os.path.exists(box) else sys.executable)


def _stage_cmd(script):
    """A stage's file run as a module of the package: prepare/paragraphs.py is
    python -m wbg_portfolio.prepare.paragraphs."""
    return [_python(), "-m", "wbg_portfolio." + script[:-len(".py")].replace("/", ".")]


def _env(data):
    """The stages' environment: the data folder, src/ on the import path so the
    box's worker Python finds the package without installing it, and unbuffered
    output, so a stage's lines reach a log file or a service's journal as they are
    printed (a watcher tells a working stage from a stuck one by them)."""
    path = [os.path.dirname(PACKAGE)] + [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]
    return dict(os.environ, WBG_DATA=data, PYTHONPATH=os.pathsep.join(path), PYTHONUNBUFFERED="1")


def run_file(script, *args, data, tail=0):
    """Run one stage's file. tail=N shows only the last N lines of its output (the
    defect counts print their whole report; it is in data/reports/ anyway). Returns 0, or
    long_steps.PARTIAL when the stage finished but left items out; any other failure
    raises CalledProcessError."""
    env = _env(data)
    cmd = [*_stage_cmd(script), *args]
    print(f"== {script} {' '.join(args)}".rstrip(), flush=True)
    if not tail:
        code = subprocess.run(cmd, env=env, cwd=REPO).returncode
        if code not in (0, long_steps.PARTIAL):
            raise subprocess.CalledProcessError(code, cmd)
        return code
    done = subprocess.run(cmd, env=env, cwd=REPO, capture_output=True, text=True)
    print("\n".join(done.stdout.rstrip().splitlines()[-tail:]), flush=True)
    if done.returncode not in (0, long_steps.PARTIAL):
        sys.stderr.write(done.stderr)
        raise subprocess.CalledProcessError(done.returncode, cmd)
    return done.returncode


def _parallel(jobs, names, commands, data):
    """Run commands (name -> [[script, *args], ...]) for several names at
    once, each name's commands in order in its own process. Prints each
    name's output when it finishes. Returns the names that failed."""
    env = _env(data)

    def one(name):
        t0, log = time.time(), []
        for script, *extra in commands(name):
            cmd = [*_stage_cmd(script), *extra]
            done = subprocess.run(cmd, env=env, cwd=REPO, capture_output=True, text=True)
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
