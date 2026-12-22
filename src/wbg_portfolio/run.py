"""One run: what its stages share (Run), the walk over the stages (walk), and the lines that close
a run. The stages are listed in pipeline.py and written in stages.py."""
import subprocess, time

from wbg_portfolio.shared import db, labels, openrouter
from wbg_portfolio.shared.spend import close_window, open_paid_window
from wbg_portfolio.decide import ask
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.decide.corpus import Corpus
from wbg_portfolio.run_log import stage_times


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


def walk(this, stages):
    """Run the stages in order and stop at the first that fails. Returns the command's exit code."""
    data = this.data
    t_all = time.time()
    names = [s.name for s in stages]
    paid = [s.name for s in stages if s.paid]
    command = {"stages": names, "measures": sorted(this.sets), "projects": this.projects}
    if paid and not this.dry:
        open_paid_window(data, command, getattr(this.args, "max_spend", None),
                         f"run: {', '.join(paid)} can call a paid model")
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
        except BaseException:
            # A stop that is not a failed return (the spend cap, a missing key, Ctrl-C) is logged
            # like one, then goes on.
            _stopped(this, stage, t_all, timings, t0)
            raise
        timings.append((stage.name, time.time() - t0))
        if not ok:
            _stopped(this, stage, t_all, timings)
            return 1
    refused_report()
    print("run: " + ", ".join(f"{s} {t:.0f}s" for s, t in timings)
          + f"; everything {time.time() - t_all:.0f}s", flush=True)
    if not this.dry:
        stage_times(data, t_all, timings)
        if paid:
            close_window(data, command)
    return 0


def _stopped(this, stage, t_all, timings, t0=None):
    """Close a run that stopped in a stage: what was refused, the line that says so, the log row."""
    if t0 is not None:
        timings.append((stage.name, time.time() - t0))
    refused_report()
    print(f"run: {stage.name} failed; stopped. Run again to resume.", flush=True)
    stage_times(this.data, t_all, timings, ended_early=True)


def refused_report():
    """At the end of a run: the items the provider refused and the run skipped, if any."""
    ask.refused_report(lambda line: print("  " + line, flush=True))
