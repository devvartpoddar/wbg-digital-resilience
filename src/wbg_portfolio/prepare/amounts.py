"""An amount of money and a date as a notice or an award writes them in running text: the figure with
its scale word (million, billion) as a number, and the date beside it (docs/method/procurement.md)."""
import re

from wbg_portfolio.shared.dates import iso_date


DATELINE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|"
                         r"\d{1,2}[- ][A-Za-z]{3}[- ]\d{4})\b")
# A figure with a currency mark on either side, and the scale word a plan sometimes writes
# after it ('US$ 1.5 million', 'USD 2 M', '3 milliards FCFA').
_SCALE = r"(?:millions?|mn|m|millones|milh[oõ]es|milliards?|billions?|bn|b)"
MONEY_RE = re.compile(
    rf"(?:US\$|USD|\$|EUR|€|GBP|£)\s?([\d.,]+)(?:\s?({_SCALE})\b)?"
    rf"|([\d.,]+)(?:\s?({_SCALE}))?\s?(?:US\$|USD|EUR|€|GBP|£)", re.I)
_MILLION = {"million", "millions", "mn", "m", "millones", "milhoes", "milhões"}
_BILLION = {"billion", "billions", "bn", "b", "milliard", "milliards"}


def money_value(figure, scale=""):
    """The figure as printed, read as a number: '12,500.00' and '1,5' (a
    decimal comma: a comma followed by one or two digits and no point) and
    scaled by a following 'million' or 'billion'. None when unreadable."""
    raw = (figure or "").strip().strip(".,")
    if not raw:
        return None
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d{1,2}", raw):
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", "")
    try:
        value = float(raw)
    except ValueError:
        return None
    s = (scale or "").lower()
    if s in _MILLION:
        value *= 1e6
    elif s in _BILLION:
        value *= 1e9
    return value


def extract_amount_and_date(text):
    """Amounts and dates sometimes sit inside the description string. Pull them
    out so they are not matched as text later."""
    amount = ""
    m = MONEY_RE.search(text or "")
    if m:
        value = money_value(m.group(1) or m.group(3), m.group(2) or m.group(4))
        amount = "" if value is None else f"{value:.2f}"
    # Stored as ISO or not at all: the summaries compare dates as strings.
    date = ""
    m = DATELINE_RE.search(text or "")
    if m:
        date = iso_date(m.group(1))
    return amount, date
