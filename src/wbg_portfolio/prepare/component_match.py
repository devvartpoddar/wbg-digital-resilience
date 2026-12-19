"""Match a package to the component of its project (components.csv): by the name the text
carries, or by the number the plan prints. The plan's own reading is plan_pdf.py; what to do with a
match is packages.py and plan_pdf_merge.py."""
import os
import sys
import re
from collections import defaultdict

from wbg_portfolio.prepare.description_text import enum_key
from wbg_portfolio.shared import control_panel, files
from wbg_portfolio.shared.join_keys import COMPONENT_PREFIX, SAME_COMPONENT_MIN_CHARS, name_key, normal_number
from wbg_portfolio.shared.paths import where


# When the text carries only the start of a component's name, that start must be at least this
# many characters (join_keys.SAME_COMPONENT_MIN_CHARS is the floor for any match).
SAME_COMPONENT_PARTIAL_MIN_CHARS = int(control_panel.require("component.partial_name_min_chars"))


COMP_NUMBER = re.compile(r"^(?:(?:Component|Composante|Componente|Comp\.?)\s*)?"
                         r"(\d{1,2}(?:\.\d{1,2})?)\s*[.:)\-–]?\s+(?=\S)", re.I)


# A lettered number ('Component A', 'A.1 Name', 'A. Name'): a letter alone is a number only
# after the word 'Component' or with a dot or colon, since 'A plan for ...' is not one.
COMP_LETTER = re.compile(
    r"^(?:(?:Component|Composante|Componente|Comp\.?)\s*"
    r"((?-i:[A-Z](?:\.?\d{1,2})?|[IVX]{2,4}(?:\.\d{1,2})?))(?![A-Za-z\d])\s*[.:)\-–]?\s+(?=\S)"
    r"|((?-i:[A-Z]\.\d{1,2}|[A-Z](?=[.:)])|[IVX]{2,4}(?=[.:)])))[.:)\-–]?\s+(?=\S))", re.I)


COMP_NAMED = re.compile(r"\b(?:Component|Composante|Componente|Comp\.)\s*"
                        r"(\d{1,2}(?:\.\d{1,2})?)\b", re.I)


COMP_NAMED_LETTER = re.compile(
    r"\b(?:Component|Composante|Componente|Comp\.)\s*"
    r"((?-i:[A-Z](?:\.?\d{1,2})?|[IVX]{2,4}(?:\.\d{1,2})?))(?![A-Za-z\d])", re.I)


class _Num:
    """A plan's component number found in text: what match.group(1) and .end() give."""

    def __init__(self, m, group, bare=False):
        self.m, self._g = m, group
        self.bare = bare                       # a letter read without the word 'Component'

    def group(self, _=1):
        return normal_number(self.m.group(self._g))

    def end(self):
        return self.m.end()


def comp_number(text):
    """The component number a plan cell opens with ('Component 2', '2.1 Name', 'Component
    A', 'A.1 Name', 'A. Name'), as an object with group(1) and end(), or None."""
    m = COMP_NUMBER.match(text)
    if m:
        return _Num(m, 1)
    m = COMP_LETTER.match(text)
    return _Num(m, 1 if m.group(1) else 2, bare=not m.group(1)) if m else None


def comp_named(text):
    """The first 'Component N' (N digits, a letter or a numeral) a text names."""
    m = COMP_NAMED.search(text)
    n = COMP_NAMED_LETTER.search(text)
    if m and (not n or m.start() <= n.start()):
        return _Num(m, 1)
    return _Num(n, 1) if n else None


def flat_name(text):
    return re.sub(r"[\W_]+", "", enum_key(text))


class Components:
    """The components of each project, from the appraisal side
    (components.csv), to name the component a procurement package belongs to."""

    def __init__(self, rows=()):
        self.by_project = defaultdict(list)
        seen = set()
        for r in sorted(rows, key=lambda r: (r.get("disclosure_date") or ""), reverse=True):
            name = COMPONENT_PREFIX.sub("", r.get("name") or "", count=1).strip()
            for pid in (r.get("project_ids") or "").split("|"):
                key = (pid, name_key(name))
                if not pid or len(key[1]) < 4 or key in seen:     # a name key under 4 letters names nothing
                    continue
                seen.add(key)
                self.by_project[pid].append((r.get("number") or "", name, key[1],
                                             r.get("doc_id") or ""))

    def _by_name(self, pid, flat, partial_ok):
        """The one component whose name the text carries, as (number, name, doc_id)."""
        best, found = 0, {}
        for num, name, f, doc in self.by_project.get(pid, ()):
            if partial_ok:
                n = len(f)
                while n >= SAME_COMPONENT_MIN_CHARS and f[:n] not in flat:
                    n -= 1
                if n < SAME_COMPONENT_MIN_CHARS or (n < len(f) and n < SAME_COMPONENT_PARTIAL_MIN_CHARS):
                    continue
            else:
                n = len(f) if f.startswith(flat) and len(flat) >= SAME_COMPONENT_MIN_CHARS else 0
                if not n:
                    continue
            if n > best:
                best, found = n, {num: (name, doc)}
            elif n == best:
                found.setdefault(num, (name, doc))
        if len(found) != 1:
            return None
        num, (name, doc) = next(iter(found.items()))
        return num, name, doc

    def plan_number(self, pid, text):
        """comp_number(text) for this project's plan. A bare lettered start ('J. Smith Consulting',
        'A. Supply of laptops', 'B) Works') is a component only when the project's appraisal
        documents have that lettered component, and never when only one capitalised word follows
        it (a person's initial and surname)."""
        m = comp_number(text)
        if m is None or not m.bare:
            return m
        letter = m.group(1).split(".")[0]
        if letter.isdigit():
            return m
        rest = text[m.end():].strip()
        initial = m.group(1).isalpha() and text[:m.end()].lstrip()[1:2] == "."          # 'J. Smith'
        if initial and re.fullmatch(r"(?-i:[A-Z][a-zà-ÿ'’\-]+)", rest):
            return None
        have = {n.split(".")[0].upper() for n, *_ in self.by_project.get(pid, ())}
        return m if letter.upper() in have else None

    def strip_tail(self, pid, desc):
        """A component at the end of a description: (description, component)."""
        starts = [m.start() for m in re.finditer(r"(?:(?<=\s)|^)\S", desc)]
        for p in starts[2:]:
            seg = desc[p:]
            m = self.plan_number(pid, seg)
            rest = seg[m.end():] if m else seg
            flat = flat_name(rest)
            if len(flat) < SAME_COMPONENT_MIN_CHARS:
                continue
            hit = self._by_name(pid, flat, partial_ok=False)
            if hit:
                return desc[:p].rstrip(" -\u2013,;:/("), (hit[0], hit[1], "name_match", hit[2])
            if m and re.match(r"(?:Component|Composante|Componente|Comp\.)", seg, re.I):
                return desc[:p].rstrip(" -\u2013,;:/("), (m.group(1), "", "number_only", "")
        return desc, None

    def in_cells(self, pid, cells):
        """The component a row's other cells name: by the longest stretch of a
        component's name they carry, else by the number the plan prints."""
        hit = self._by_name(pid, flat_name(cells), partial_ok=True)
        if hit:
            return hit[0], hit[1], "name_match", hit[2]
        m = comp_named(cells) or self.plan_number(pid, cells)
        if not m:
            return None
        # The plan's own number.
        # The first 12 letters of the cell after the number must open the component's name, and
        # at least 8 must be there: part of the matcher's definition, not a setting.
        head = flat_name(cells[m.end():])[:12]
        for num, name, f, doc in self.by_project.get(pid, ()):
            if num == m.group(1) and len(head) >= 8 and f.startswith(head[:min(len(head), len(f))]):
                return num, name, "name_match", doc
        return m.group(1), "", "number_only", ""


def read_components(data):
    path = where(data, "appraisal", "components.csv")
    if not os.path.exists(path):
        sys.exit(f"{path} is missing: it is made by the appraisal clean stage "
                 "(`./wbg_portfolio run --only clean`); run that stage before clean_procurement.")
    return Components(files.read_csv(path))
