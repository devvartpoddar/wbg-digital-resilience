"""The control panel: every threshold a person tunes, in one file.

inputs/config/control_panel.csv holds one row per setting (setting, value,
stage, what_it_does). It is kept by people and only read here
(AGENTS.md rule 3); every stage asks this module for its numbers instead of
holding its own. A setting's value is part of the run key of every stage
that reads it, so a changed number gives a new run, rebuilt from the stored
answers where no question changed.

  control_panel.require("asset.gate_cosine")  0.3
  control_panel.grades()                      (2, 3): the grades a score adds up
"""
import csv, os

from wbg_portfolio.shared.paths import REPO as ROOT
PATH = os.path.join(ROOT, "inputs", "config", "control_panel.csv")
_cache = {}


def path():
    return PATH


def _parse(v):
    v = (v or "").strip()
    if v == "":
        return None
    low = v.lower()
    if low in ("true", "false"):
        return low == "true"
    try:
        return int(v)
    except ValueError:
        pass
    try:
        return float(v)
    except ValueError:
        return v


def settings():
    """{setting: value} as written (numbers and true/false parsed; blank = None)."""
    p = path()
    stamp = os.path.getmtime(p) if os.path.exists(p) else None
    if _cache.get("key") != (p, stamp):
        out = {}
        if stamp is not None:
            with open(p, newline="", encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    k = (r.get("setting") or "").strip()
                    if k:
                        out[k] = _parse(r.get("value"))
        _cache.update(key=(p, stamp), values=out)
    return _cache["values"]


def get(key, default=None):
    """A setting's value, or default when the panel does not write it. For an optional override only
    (feedback.settings' asset_feedback.<k>); a setting the code needs is read with require()."""
    v = settings().get(key)
    return default if v is None else v


def require(key):
    """A setting's value; a line the panel lacks is an error, never a default."""
    v = settings().get(key)
    if v is None:
        raise SystemExit(f"panel: {key} is not set in {path()}")
    return v


def grades():
    """The grades a sentence's score adds up (read.grades, '2|3')."""
    return tuple(int(g) for g in str(require("read.grades")).split("|") if g.strip())


def read_flag(what, v):
    """An on/off value, read one way everywhere (a panel line, a column of a file kept by people): true,
    on, yes or 1 is on; false, off, no or 0 is off; anything else is an error naming `what`, so a value
    a person mistyped is never read as on."""
    word = str(v).strip().lower()
    if word in ("true", "on", "yes", "1"):
        return True
    if word in ("false", "off", "no", "0"):
        return False
    raise SystemExit(f"{what} is {v!r}; write true or false")


def flag(key):
    """An on/off setting (read_flag)."""
    return read_flag(f"panel: {key}", require(key))


def sql_value(key):
    """A setting as a SQL literal, for {{panel:key}} in sql/views."""
    v = get(key)
    if v is None:
        raise SystemExit(f"panel: {key} is not set in {path()}")
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if "|" in str(v):
        return "ARRAY[" + ", ".join("'" + s.replace("'", "''") + "'" for s in str(v).split("|")) + "]::text[]"
    return "'" + str(v).replace("'", "''") + "'"
