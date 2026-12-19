"""The run log: one line per run of how long each stage took."""
import json, os

from wbg_portfolio.shared.dates import utc_stamp
from wbg_portfolio.shared.paths import where


def stage_times(data, started, timings, ended_early=False):
    """Append this run's wall clock per stage to data/reports/run_stages.jsonl,
    one line per run, so a run note (src/wbg_portfolio/publish/run_note.py) can report it without
    reading a screen that has scrolled away. A run that stopped on a failed
    stage records what ran before it, so the file always says what happened."""
    path = where(data, "reports", "run_stages.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    row = {"started": utc_stamp(started), "ended": utc_stamp(),
           "seconds": {s: round(t, 1) for s, t in timings},
           "ended_early": ended_early}
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
