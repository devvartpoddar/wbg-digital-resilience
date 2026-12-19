"""The corpus a sentence's state is built from: the search units, their paragraphs and documents, and
which of them a paid question may be asked about (the cohort file's included projects). Every
sentence-level question sends the state this builds (docs/method/decisions.md)."""
import csv, os

import numpy

from wbg_portfolio.decide.questions import sha
from wbg_portfolio.shared import control_panel
from wbg_portfolio.shared.cohort import included_projects
from wbg_portfolio.shared.paths import where


def window(length, start, end, chars):
    """(lo, hi): the stretch of a text of `length` characters that a question shows around the
    sentence at [start, end): `chars` characters centred on the sentence, moved inward at either end
    of the text, and never cutting the sentence (a sentence longer than `chars` is shown whole). The one
    window of the pipeline's context questions (Corpus.paragraph_window) and the graders' paragraph
    (sample.mark)."""
    lo = max(0, min(start - (chars - (end - start)) // 2, length - chars))
    lo = min(lo, start)
    hi = min(length, max(lo + chars, end))
    return lo, hi


class Corpus:
    """The embedded sentences, read once per process: the index, the texts
    as embedded (lead-in included), the paragraphs, the component names and
    the vectors. state(unit_id) is the one state every sentence-level
    question sends (ask.context: sentence | paragraph)."""

    def __init__(self, data, vectors=True, included=None):
        from wbg_portfolio.search import units
        self.data = data
        self.included = set(included) if included is not None else included_projects()
        self.context = str(control_panel.require("ask.context"))
        with open(where(data, "embeddings", "sentence_index.csv"), newline="", encoding="utf-8") as fh:
            self.index = list(csv.DictReader(fh))
        self.row_of = {r["unit_id"]: i for i, r in enumerate(self.index)}
        with open(where(data, "appraisal", "paragraphs.csv"), newline="", encoding="utf-8") as fh:
            self.paras = {r["paragraph_id"]: r for r in csv.DictReader(fh)}
        self.names = {}
        path = where(data, "appraisal", "components.csv")
        if not os.path.exists(path):          # without it every state loses its component line and is asked again
            raise SystemExit(f"corpus: {path} is missing, so a sentence's component name is unknown; "
                             f"run ./wbg_portfolio run --to prepare")
        with open(path, newline="", encoding="utf-8") as fh:
            for r in sorted(csv.DictReader(fh), key=lambda r: r["source"] == "heading"):
                self.names.setdefault((r["doc_id"], r["number"]), r["name"])
        self.unplaced = set()                 # sentences whose paragraph window had to fall back (paragraph_window)
        self._state_shas = {}                 # state_sha's memory: every set of a run reads the same sentences
        every = {u["unit_id"]: u for u in units.search_units(data)}
        self._docs, self.texts, self.spans = {}, {}, {}
        for r in self.index:
            u = every.get(r["unit_id"])
            if u is None:
                continue
            t = self._doc(u["doc_id"])
            self.spans[r["unit_id"]] = (int(u["char_start"]), int(u["char_end"]))
            body = t[int(u["char_start"]):int(u["char_end"])]
            if u.get("lead_in_start"):
                body = t[int(u["lead_in_start"]):int(u["lead_in_end"])] + "\n" + body
            self.texts[r["unit_id"]] = body
        self.matrix = None
        npy = where(data, "embeddings", "sentence_emb.npy")
        if vectors:
            if not os.path.exists(npy):
                raise SystemExit(f"corpus: {npy} is missing, so the probability layer and the feedback rounds "
                                 f"have no vectors; run ./wbg_portfolio run --to embed")
            self.matrix = numpy.load(npy, mmap_mode="r")

    def _doc(self, doc_id):
        if doc_id not in self._docs:
            with open(where(self.data, "text", f"{doc_id}.txt"), encoding="utf-8") as fh:
                self._docs[doc_id] = fh.read()
        return self._docs[doc_id]

    def row(self, unit_id):
        return self.index[self.row_of[unit_id]]

    def projects(self, unit_id):
        return [p for p in self.row(unit_id).get("project_ids", "").split("|") if p]

    def component(self, unit_id):
        r = self.row(unit_id)
        sub = r.get("subcomponent_number") or ""
        comp = sub or r.get("component_number") or ""
        if not comp:
            return ""
        para = self.paras.get(r["paragraph_id"], {})
        name = self.names.get((r["doc_id"], comp)) or \
            (para.get("subcomponent_name") if sub else para.get("component_name")) or ""
        return f"{comp} {name}".strip()

    def paragraph_text(self, paragraph_id):
        p = self.paras.get(paragraph_id)
        if not p:
            return ""
        return self._doc(p["doc_id"])[int(p["char_start"]):int(p["char_end"])]

    def state(self, unit_id):
        r = self.row(unit_id)
        para = self.paras.get(r["paragraph_id"], {})
        state = {"section": para.get("section_title", ""), "sentence": self.texts[unit_id]}
        comp = self.component(unit_id)
        if comp:
            state["component"] = comp
        if self.context == "paragraph":
            state["paragraph"] = self.paragraph_text(r["paragraph_id"])
        return state

    def state_sha(self, unit_id):
        """The checksum of a sentence's state (the one an answer is stored under), worked out once a corpus."""
        if unit_id not in self._state_shas:
            self._state_shas[unit_id] = sha(self.state(unit_id))
        return self._state_shas[unit_id]

    def paragraph_window(self, unit_id, chars):
        """At most `chars` characters of the sentence's paragraph, centred on the sentence (window).
        A sentence not found in its paragraph gets the paragraph's first `chars` characters and is
        counted in self.unplaced (note_unplaced says how many, once per run)."""
        p = self.paras.get(self.row(unit_id)["paragraph_id"])
        if not p:
            return ""
        text = self.paragraph_text(p["paragraph_id"])
        start, end = self.spans.get(unit_id, (None, None))
        if start is not None and int(p["char_start"]) <= start and end <= int(p["char_end"]):
            start, end = start - int(p["char_start"]), end - int(p["char_start"])
        else:
            body = self.texts.get(unit_id, "").split("\n")[-1]
            start = text.find(body)
            if start < 0:
                self.unplaced.add(unit_id)
                return text[:chars]
            end = start + len(body)
        lo, hi = window(len(text), start, end, chars)
        return text[lo:hi]

    def note_unplaced(self, log):
        """One line when some sentence's paragraph window did not hold the sentence; then the count starts again."""
        if self.unplaced:
            log(f"  {len(self.unplaced):,} sentence(s) not found in their paragraph were shown the start of it "
                f"as their context")
            self.unplaced.clear()

    def context_state(self, unit_id):
        """state() with the paragraph in a field named 'context', second.context_chars of it centred
        on the sentence, for the questions that read the sentence with its paragraph beside it
        (in_context). state() is not changed: a first-pass answer already stored stays what it was."""
        state = self.state(unit_id)
        state.pop("paragraph", None)
        state["context"] = self.paragraph_window(unit_id, int(control_panel.require("second.context_chars")))
        return state

    def chat_state(self, unit_id):
        """state() without any paragraph: what the chat model's second look at a
        measure is shown (section, the sentence with its lead-in, component)."""
        state = self.state(unit_id)
        state.pop("paragraph", None)
        return state

    def vector(self, unit_id):
        i = self.row_of.get(unit_id)
        return None if i is None or self.matrix is None else numpy.asarray(self.matrix[i], dtype="float64")

    def in_scope(self, unit_id, projects):
        """A sentence is asked about when at least one of its projects is an included
        row of the cohort file (and, in a run over named projects, one of those).
        projects None or empty: every included project."""
        ids = set(self.projects(unit_id))
        return bool(ids & self.included) and (not projects or bool(ids & set(projects)))

    def scope_note(self):
        """One line for the start of a paid stage: sentences in scope and left out."""
        n = sum(1 for r in self.index if self.in_scope(r["unit_id"], None))
        return (f"scope: {n:,} sentence(s) in scope (a project of the cohort file, included = true); "
                f"{len(self.index) - n:,} left out because none of their projects is included")
