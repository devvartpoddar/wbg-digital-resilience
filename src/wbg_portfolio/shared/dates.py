"""One date reader for every interface: an ISO date (YYYY-MM-DD) or blank, never a
date passed through as printed.

  iso_date("14-Sep-2026") -> "2026-09-14";  iso_date("10/31/2028", "mdy") -> "2028-10-31"
  iso_date("14-Sep-2026 00:00:00") -> "2026-09-14" (a time after the date is ignored)
  iso_date("30/06/2024")  -> "2024-06-30";  iso_date("03/06/2024") -> "" (ambiguous)

Assumptions (docs/method/storage.md, "Assumptions the shared code makes"): a two-digit year is 20xx and
a three-digit year is no date; a date written with digits may be followed by a space and any text, which is
ignored; an ISO date may also carry a time after a T.
"""
import datetime
import re

_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:T\d{2}:\d{2}[\d:.+\-Z]*)?$")
_DMON = re.compile(r"^(\d{1,2})[- ]([A-Za-z]{3})[a-z]*[- ,]+(\d{4})(?:[ T]+\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?$")
_NUMERIC = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})$")
# A date as running text writes it: '2025-03-31', '30/06/2024', '14-Sep-2026'.
_IN_TEXT = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[-/]\d{1,2}[-/](?:\d{4}|\d{2})|"
                      r"\d{1,2}[- ][A-Za-z]{3}[- ]\d{4})\b")


def _valid(y, m, d):
    try:
        return datetime.date(y, m, d).isoformat()
    except ValueError:
        return ""


def iso_date(value, order=None):
    """The ISO date in value, or ''. `order` says how a numeric date reads
    when both parts could be a month: 'mdy' (US interfaces), 'dmy'; with
    neither, an ambiguous date is blank."""
    s = str(value or "").strip()
    if not s:
        return ""
    head = s.split()[0] if " " in s and not _DMON.match(s) else s
    m = _ISO.match(head)
    if m:
        return _valid(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = _DMON.match(s)
    if m and m.group(2).lower() in _MONTHS:
        return _valid(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1)))
    m = _NUMERIC.match(head)
    if not m:
        return ""
    a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if y < 100:
        y += 2000
    if a > 12 and b <= 12:
        d, mo = a, b
    elif b > 12 and a <= 12:
        mo, d = a, b
    elif order == "mdy":
        mo, d = a, b
    elif order == "dmy":
        d, mo = a, b
    else:
        return ""
    return _valid(y, mo, d)


def date_in_text(text):
    """The first date written inside a line of text, as an ISO date, or '' (none, or a numeric
    date that reads both ways: nothing is stored on a guess)."""
    m = _IN_TEXT.search(text or "")
    return iso_date(m.group(1)) if m else ""


def utc_stamp(seconds=None):
    """Now (or a time.time() reading), UTC, as 2026-01-31T09:05:00Z: the one format every written time
    stamp uses."""
    at = (datetime.datetime.now(datetime.timezone.utc) if seconds is None
          else datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc))
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")
