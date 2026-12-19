"""Join keys shared by more than one stage: a component's number and name as every stage
spells them, so a sentence, a component row and a procurement package meet on the same key.
Kept out of prepare/text_rules.py so that changing one does not change the PDF reader's version."""
import re, unicodedata

from wbg_portfolio.shared import control_panel


# A component's number as a document prints it: 2, 2.1, or lettered (A, B.1, A1) or roman
# (II, III). A lone capital letter or a run of I, V, X only: "Component ICT" has no number.
COMPONENT_PREFIX = re.compile(
    r"^(?:Component|Sub-?component)\s*(?:\d+(?:\.\d+)?|(?-i:[A-Z]|[IVX]{2,4})(?:\.?\d+)?"
    r"(?![A-Za-z]))\s*[.:\-–]?\s*", re.I)

# A whole roman numeral, upper case, up to 39. (Not prepare/text_rules.ROMAN, a heading line like
# "II. TITLE", nor sentences.LIST_NUMERAL, a lower-case list marker up to xx: other ideas, and
# text_rules.py stays as it is because its constants key the PDF reader's cache.)
ROMAN_NUMBER = re.compile(r"^X{0,3}(?:IX|IV|V?I{0,3})$")


def normal_number(number):
    """A component number in one spelling: 'A1' is 'A.1'; letters upper case."""
    n = (number or "").strip().rstrip(".")
    m = re.match(r"^([A-Za-z]{1,4})\.?(\d{1,2})$", n)
    if m:
        return f"{m.group(1).upper()}.{m.group(2)}"
    return n.upper() if re.match(r"^[A-Za-z]{1,4}$", n) else n


def uses_roman(numbers):
    """Whether a document's component numbers are roman (II, III, IV...) rather than
    letters (A, B, C...): decided by the document's own sequence. A lone I, V or X is
    ambiguous by itself; a number of two or more such letters ('II', 'IV') is not."""
    return any(len(p) > 1 and p.isalpha() and ROMAN_NUMBER.match(p)
               for n in numbers for p in (n or "").split("."))


def _roman_value(s):
    vals, total = {"I": 1, "V": 5, "X": 10}, 0
    for a, b in zip(s, s[1:] + " "):
        total += -vals[a] if vals.get(b, 0) > vals[a] else vals[a]
    return total


# The top-level component of a plan's or an appraisal document's component, as published on a link
# (links.link_strength_rows): a number ('Component 2.1', '2b', 'II', 'IIa', 'iii)' -> '2', '2', '2', '2',
# '3') or a letter A to H ('D', 'C1', 'Component C.1', '(a)', 'Component (b)', 'Part A' -> 'D', 'C', 'C',
# 'A', 'B', 'A'); '' when there is none. A roman numeral is a number.
_TOP_WORD = re.compile(r"^(?:component|composante|componente|sub-?component|part)\s*", re.I)
_TOP_DIGITS = re.compile(r"(\d+)")
_TOP_ROMAN = re.compile(r"([ivx]+)[a-h]?(?![a-z])", re.I)
_TOP_LETTER = re.compile(r"([a-h])(?![a-z])", re.I)


def top_component(x):
    """The top-level component of a component number or heading: a number as digits, or a letter A
    to H in capitals; '' when there is none (see _TOP_WORD and the examples above)."""
    t = _TOP_WORD.sub("", (x or "").strip()).lstrip("( ")
    m = _TOP_DIGITS.match(t)
    if m:
        return str(int(m.group(1)))
    m = _TOP_ROMAN.match(t)
    if m and ROMAN_NUMBER.match(m.group(1).upper()):
        return str(_roman_value(m.group(1).upper()))
    m = _TOP_LETTER.match(t)
    return m.group(1).upper() if m else ""


def component_relation(a, b):
    """same or different when both top-level components are known and of one scheme (both numbers or
    both letters); unknown when either is missing, or when one side is lettered and the other numbered
    (a plan's 'Component A' may well be the document's 1)."""
    if not a or not b or a.isdigit() != b.isdigit():
        return "unknown"
    return "same" if a == b else "different"


# Two component names (name_key) are one component when they are equal, or one starts the other and the
# shorter has at least this many characters (a restructuring paper shortens a heading; a short key would
# match too much). The views' wbg.same_component reads the same panel line.
SAME_COMPONENT_MIN_CHARS = int(control_panel.require("component.same_name_min_chars"))


def same_component(a, b):
    """Whether two name keys name one component (SAME_COMPONENT_MIN_CHARS)."""
    short, long_ = sorted((a or "", b or ""), key=len)
    return bool(short) and (short == long_ or (len(short) >= SAME_COMPONENT_MIN_CHARS and long_.startswith(short)))


def number_key(number, roman=False):
    """Sort key for a component number of any kind: numbers by value, roman numerals
    by value when the document is roman, letters alphabetically after numbers."""
    out = []
    for part in (number or "").split("."):
        if part.isdigit():
            out.append((0, int(part), ""))
        elif roman and part.isalpha() and ROMAN_NUMBER.match(part):
            out.append((0, _roman_value(part), ""))
        else:
            out.append((1, 0, part))
    return out


def name_key(name):
    """The key two printings of one component name share: its "Component N:"
    prefix dropped, accents, case and everything but letters and digits removed.
    'Sub-component 2.1: Data Centre' and 'Data centre' give 'datacentre'. The prefix is English:
    a French or Spanish heading keeps its prefix (storage.md, "Assumptions the shared code makes").
    components.csv carries it, and procurement matches component names on it."""
    text = COMPONENT_PREFIX.sub("", " ".join((name or "").split()))
    text = "".join(c for c in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", "", text.casefold())
