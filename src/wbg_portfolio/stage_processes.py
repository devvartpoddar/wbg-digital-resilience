"""A stage's file run as a process: the command that starts it, the environment it gets, one file
at a time (run_file) or several side by side (run_parallel). No stage logic is here."""
import os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

from wbg_portfolio.shared import long_steps
from wbg_portfolio.shared.paths import PACKAGE, REPO


def _stage_cmd(script):
    """A stage's file run as a module of the package: prepare/paragraphs.py is
    python -m wbg_portfolio.prepare.paragraphs. The interpreter is the one running now, which the
    launcher (./wbg_portfolio, WBG_PY) chose."""
    return [sys.executable, "-m", "wbg_portfolio." + script[:-len(".py")].replace("/", ".")]


def stage_env(data):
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
    env = stage_env(data)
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



def run_parallel(jobs, names, commands, data):
    """Run commands (name -> [[script, *args], ...]) for several names at
    once, each name's commands in order in its own process. Prints each
    name's output in the order of names, as each is finished and those before it have been. Returns the names that failed."""
    env = stage_env(data)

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
