"""Which component a paragraph belongs to: how a component or sub-component heading is written, and
the tagger that walks a document's blocks and gives each paragraph the component it sits under
(docs/method/appraisal.md). Tagger and mentions() are applied by prepare/paragraphs.py: the
component a paragraph sits under, and the component numbers it names."""
import re

from wbg_portfolio.shared.join_keys import COMPONENT_PREFIX, ROMAN_NUMBER, normal_number, number_key


COMP_WORD = r"(?:Component|Composante|Componente|Komponen)"
# A component's number: digits, a capital letter (A, B, C) or a run of I, V, X (II, III);
# 'ICT' or 'CERC' is no number. A letter is the number only when no digit or '.N' follows it
# ('Component B.1' and 'Component A1' are sub-components of B and A).
LETTER = r"(?-i:[A-Z](?![A-Za-z\d]|\.\d)|[IVX]{2,4}(?![A-Za-z\d]|\.\d))"
# The number is followed by punctuation ('Component 2: ...') or, in some templates, by the
# title alone ('Component 1 Extending digital connectivity'). A letter is followed by a colon,
# full stop, closing bracket, dash or spaced hyphen, or by the title alone; never by a hyphen
# that runs into the next word ('Component E-Government Services' is no component E).
_COMP_NUM_HEAD = re.compile(
    rf"^\s*{COMP_WORD}\s*(\d{{1,2}})(?:\s*[:.\-–)]\s*|\s+(?=(?-i:[A-Z(])))(.+?)\s*$", re.I)
_COMP_LET_HEAD = re.compile(
    rf"^\s*{COMP_WORD}\s*({LETTER})(?:\s*[:.–—)]\s*|\s*-\s+|\s+(?=(?-i:[A-Z(])))(.+?)\s*$", re.I)
# Sub-component number: 2.1, or lettered 'A.1' / 'A1', or roman 'II.1'.
_SUBID = r"((?-i:\d{1,2}(?=\.)|[A-Z]|[IVX]{2,4}))(?:\.|(?<=[A-Z])(?=\d))(\d{1,2})"
SUB_HEAD = re.compile(
    r"^\s*(?:Sub-?component|Sous-composante|Subcomponente)?\s*"
    r"((?-i:\d{1,2}|[A-Z]|[IVX]{2,4}))\.(\d{1,2})\.?"
    r"\s*[:.\-–)]?\s*([A-ZÀ-Þ].+?)\s*$", re.I)
SUB_WORD_HEAD = re.compile(
    rf"^\s*(?:Sub-?component|Sous-composante|Subcomponente)\s*{_SUBID}\.?"
    r"\s*[:.\-–)]?\s*(.+?)\s*$", re.I)
# 'Component B.1: ...' and 'Component A1: ...': only a letter before the sub-number.
SUB_COMP_HEAD = re.compile(
    rf"^\s*{COMP_WORD}\s*(?!\d){_SUBID}\.?\s*[:.\-–)]?\s*(.+?)\s*$", re.I)


def real_number(m):
    """The match, unless its component number is letters that are no letter or numeral."""
    if m is None:
        return None
    n = m.group(1)
    return m if n.isdigit() or len(n) == 1 or ROMAN_NUMBER.match(n) else None


def comp_match(text):
    return real_number(_COMP_NUM_HEAD.match(text)) or real_number(_COMP_LET_HEAD.match(text))


class _Head:
    """COMP_HEAD.match, for what reads the heading pattern directly."""
    match = staticmethod(lambda text: comp_match(text))


COMP_HEAD = _Head


def sub_word_match(text):
    """'Sub-component 2.1: ...', 'Subcomponent A.2', 'Component B.1: ...'."""
    return real_number(SUB_WORD_HEAD.match(text)) or real_number(SUB_COMP_HEAD.match(text))


def sub_bare_match(text):
    return real_number(SUB_HEAD.match(text))


COST_IN_TEXT = re.compile(
    r"\(\s*(?P<currency>US\$|USD|\$|EUR|€|SDR)\s*(?P<amount>[\d.,]+)\s*(?P<unit>million|m|billion)?", re.I)
# A heading or run-in title of at most this many words is a title; a longer paragraph only opens
# a component when it runs in under a title (the rule itself, not a setting).
SHORT_WORDS = 30
_SEP = r"\s*(?:,|and|&|et|e|y|or|to|-|–)\s*"
_LID = r"(?-i:[A-Z])(?:\.?\d{1,2})?(?![A-Za-z\d])"
MENTION = re.compile(
    r"\b(?:Sub-?components?|Components?|Composantes?|Sous-composantes?|Componentes?|"
    r"Subcomponentes?)\s+((?:\d{1,2}(?:\.\d{1,2})?)"
    rf"(?!\d)(?:{_SEP}\d{{1,2}}(?:\.\d{{1,2}})?(?![\d.]?\d))*"
    rf"|{_LID}(?:{_SEP}{_LID})*)", re.I)
RUN_IN_NUMBER = re.compile(r"^\s*\d{1,3}\.\s+")
RUN_IN_COMP = re.compile(rf"^\s*{COMP_WORD}\s*(?:(\d{{1,2}})\s*[:.\-\u2013)]\s*|({LETTER})(?:\s*[:.\u2013\u2014)]\s*|\s*-\s+))[A-Z]")


def run_in_match(text):
    """A run-in 'Component 3: Title' or 'Component C: Title' (a letter never runs into a hyphenated word);
    the match's group(1) is the number."""
    m = RUN_IN_COMP.match(text)
    if m is None:
        return None
    return _Run(m)


class _Run:
    def __init__(self, m):
        self.m = m

    def group(self, _=1):
        return self.m.group(1) or self.m.group(2)


# A document's lettered components are real only when its lettered headings form a sequence that
# starts A, B (or I, II): a lone 'Component E-Government' or 'Component X Activities' is not one.
_ROMANS = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"]


def is_letter(n):
    return not n[:1].isdigit()


def sequence_letters(found):
    """The component letters a document may use, from the letters its headings carry: the run from
    A (or the roman run from I) that is unbroken and holds at least two; empty otherwise."""
    found = {str(n).split(".")[0].upper() for n in found if is_letter(str(n))}
    out = set()
    for seq in (list(map(chr, range(65, 91))), _ROMANS):
        run = []
        for x in seq:
            if x not in found:
                break
            run.append(x)
        if len(run) >= 2:
            out.update(run)
    return out


def document_letters(units):
    """The component letters a document's headings may use: units are (text, block) in order.
    Reads the same headings the Tagger reads, with no letter filter, and returns sequence_letters
    of what it finds."""
    found = set()
    for text, block in units:
        if block not in TAGGED_BLOCKS:
            continue
        short = len(text.split()) <= SHORT_WORDS
        if not short and block in ("narrative", "annex"):
            head = RUN_IN_NUMBER.sub("", text, count=1)
            for m in (sub_word_match(head[:200]), real_number(run_in_match(head))):
                if m:
                    found.add(m.group(1))
        if block == "heading" or (short and block in ("narrative", "annex")):
            for m in (comp_match(text), sub_word_match(text)):
                if m:
                    found.add(m.group(1))
    return sequence_letters(found)


TAGGED_BLOCKS = {"narrative", "annex", "table", "heading", "footnote"}


def mentions(text):
    """Component numbers a paragraph names: 'Components 1 and 3',
    'Sub-component 2.1', 'Composante 2', 'Components A and B'. Sorted, unique."""
    out = set()
    for m in MENTION.finditer(text):
        out.update(normal_number(v) for v in
                   re.findall(r"\d{1,2}(?:\.\d{1,2})?|[A-Z](?:\.?\d{1,2})?", m.group(1)))
    return sorted(out, key=number_key)


class Tagger:
    """Walk a document's units in order and say which component each sits
    under. A component heading opens a component, and a sub-component heading
    a sub-component inside it. Both close at the first section that is not the
    one the component opened in, or inside it: after the last component of
    'II.B Project Components', 'II.C Project Beneficiaries' belongs to none."""

    def __init__(self, close_at_section=True, letters=None):
        # close_at_section=False keeps a component open until the next component heading;
        # src/wbg_portfolio/prepare/sensitivity.py compares the two.
        # letters: the component letters this document may use (document_letters of its units);
        # None applies no document test (a Tagger fed unit by unit, in a test).
        self.close_at_section = close_at_section
        self.letters = letters
        self._close()

    def _allowed(self, m):
        """The match, unless its number is a letter this document's headings do not support."""
        if m is None or self.letters is None or not is_letter(m.group(1)):
            return m
        return m if m.group(1).split(".")[0].upper() in self.letters else None

    def _close(self):
        self.comp, self.sub, self.home = "", "", None
        # The titles as the headings print them, so a paragraph under a component the data
        # sheet did not list still carries its name.
        self.comp_name, self.sub_name = "", ""

    def _open(self, comp, name, path):
        self.comp, self.sub, self.home = comp, "", path
        self.comp_name, self.sub_name = clean_name(name), ""
        return self.comp, ""

    def _open_sub(self, m, name, path):
        # A sub-component heading N.M belongs to component N: if another component is open,
        # the heading that would have opened N was missed, so N is opened here rather than
        # the sub-component ignored.
        if m.group(1) != self.comp:
            self.comp, self.comp_name, self.home = m.group(1), "", path
        self.sub, self.sub_name = f"{m.group(1)}.{m.group(2)}", clean_name(name)
        return self.comp, self.sub

    def see(self, text, block, section_path):
        path = section_path or ""
        if self.close_at_section and self.home is not None and path != self.home \
                and not path.startswith(self.home + "."):
            self._close()
        if block not in TAGGED_BLOCKS:
            return "", ""
        short = len(text.split()) <= SHORT_WORDS
        # A run-in title opening a long numbered paragraph: '31. Subcomponent 2.2: Data
        # centre. This subcomponent will finance ...'.
        if not short and block in ("narrative", "annex"):
            head = RUN_IN_NUMBER.sub("", text, count=1)
            m = self._allowed(sub_word_match(head[:200]))
            # A run-in title ends at its first full stop.
            # (after the number: 'Component 1. Title. ...' has its first stop behind 'Component 1').
            title = re.split(r"\.\s+", COMPONENT_PREFIX.sub("", head[:200], count=1))[0]
            if m:
                return self._open_sub(m, title, path)
            m = self._allowed(real_number(run_in_match(head)))
            if m:
                return self._open(m.group(1), title, path)
        # A short footnote or table row that names a component ("Component 2: see Annex 3",
        # a cost table's row) refers to it; it does not open it.
        if block == "heading" or (short and block in ("narrative", "annex")):
            m = self._allowed(comp_match(text))
            if m:
                return self._open(m.group(1), m.group(2), path)
            # A numbered sub-component title is a heading even when set in plain type, if it
            # carries a cost: '1.2. Infrastructure ... (US$15.3 million equivalent)'.
            titled = block == "heading" or bool(COST_IN_TEXT.search(text))
            m = self._allowed(sub_word_match(text))
            if m:
                return self._open_sub(m, text, path)
            # A bare 'N.M Title' is a sub-component only under component N: elsewhere it is
            # as likely a numbered paragraph or a table row.
            m = sub_bare_match(text) if titled else None
            if m and self.comp and m.group(1) == self.comp:
                return self._open_sub(m, text, path)
        return self.comp, self.sub


def clean_name(name):
    """A component's name without what the heading or cell prints around it:
    its number, its cost in brackets, a sentence that follows, figures from
    the next columns. '' when what is left is not a name (it opens in lower
    case: a sentence picked up as a heading)."""
    n = COMPONENT_PREFIX.sub("", name or "", count=1)
    m = re.search(r"\s*\((?=[^)]*(?:US\$|U\$|US%|IDA|IBRD|SDR|Estimated|[Uu]p to|"
                  r"million|xxx|GoM|PCM))", n)
    if m:
        n = n[:m.start()]
    n = n.split("**")[0]
    n = re.split(r"\.\s+(?=(?:This|The|It|These|Under|Proposed)\b)", n)[0]
    # A cost printed as ' - $30.00m)' rather than in brackets.
    n = re.sub(r"\s*[-\u2013]?\s*(?:US)?\$\s*[\d.,]+\s*(?:m|million)?\)?\s*$", "", n)
    n = re.sub(r"(?:\s+(?:[\d.,]+|N/A))+$", "", n)
    n = re.sub(r"\s+The World Bank$", "", n)     # the page footer, read into the cell
    n = n.strip(" :-\u2013(.;,")
    # A cell read twice over: 'National Digital Connectivity Infrastructure Digital
    # Connectivity Infrastructure' is the name and the tail of it again.
    words = n.split()
    # 'Project Management Management' is the same with one word.
    for k in range(len(words) // 2, 0, -1):
        if words[-k:] == words[:-k][-k:]:
            n = " ".join(words[:-k])
            break
    return "" if not n or n[:1].islower() else n
