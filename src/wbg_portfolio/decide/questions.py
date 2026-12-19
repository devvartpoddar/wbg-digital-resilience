"""What is sent to the models, for every decision alike: the label sets, the question forms, and the one
score.

Two forms of decision-model question (docs/method/decisions.md). A classification (measure, asset,
digital, package to asset) asks a graded question on its set's 0-3 scale, scored as the probability of
the grades the panel counts (read.grades: P(2)+P(3)). A follow-up question after it (a measure type, package to
measure) asks fit_question, yes / unsure / no, told what is already decided, scored as P(yes). Every
sentence-level question sends the same state (corpus.Corpus.state): the sentence with its list lead-in, the
section title, the component, and with ask.context = paragraph the paragraph too; a question that reads
the paragraph beside the sentence sends corpus.Corpus.context_state under CONTEXT_NOTE.
"""
import csv, hashlib, json, os

from wbg_portfolio.shared import control_panel, labels
from wbg_portfolio.shared.files import read_csv
from wbg_portfolio.shared.paths import REPO as ROOT, where


ASSETS = "assets"
MODEL = control_panel.require("first.model")
ALIASES = tuple(a for a in str(control_panel.require("first.model_aliases")).split("|") if a)
PRICE_PER_MTOK = float(control_panel.require("first.price_in_per_mtok"))     # for estimates only
SENTENCE = "the sentence from a World Bank project appraisal document in the 'sentence' field"
PACKAGE = "the procurement package in the 'package' field"
SENTENCE_FIELD = "the sentence in the 'sentence' field"     # the digital and asset questions' plain subject
# Said once, at the end of every question about an asset (first pass, second look, package).
ASSET_RULE = "Equipment, training or a policy counts for the asset it is for."
FIT_SCALE = ["No: {name} does not apply.",
             "Unsure: the text does not say enough to tell whether {name} applies.",
             "Yes: {name} clearly applies."]


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# ------------------------------------------------------------------ label sets

def load(name, folder=None):
    """(active labels [{id, name, definition}], scale [grade 0 text, ...]) of
    a set. The scale is <set>_scale.csv beside it, else the shared
    analysis/labels/scale.csv."""
    folder = folder or labels.folder(name)
    active = [{"id": r["id"], "name": r["name"], "definition": r["definition"]}
              for r in labels.load_set(name, taxonomy=folder) if r["active"] == "true"]
    if not active:
        raise SystemExit(f"{name}.csv has no active label")
    path = os.path.join(folder, f"{name}_scale.csv")
    if not os.path.exists(path):
        path = os.path.join(ROOT, "analysis", "labels", "scale.csv")
    if not os.path.exists(path):
        raise SystemExit(f"{name}: no grade scale ({path} is missing)")
    return active, read_scale(path)


def measure_label(name):
    """The one active label of a measure set (the asset map is the set with several): the second
    looks, the types and the strong links read one label a measure, so a second active row stops the
    run here instead of leaving its label unread."""
    active = load(name)[0]
    if len(active) > 1:
        raise SystemExit(f"{name}: {len(active)} active labels ({', '.join(a['id'] for a in active)}); "
                         f"a measure set has one, so set active to false on the others")
    return active[0]


def read_scale(path):
    """[grade 0 text, ...] of a scale file (grade, description)."""
    with open(path, newline="", encoding="utf-8") as fh:
        rows = sorted(csv.DictReader(fh), key=lambda r: int(r["grade"]))
    scale = [" ".join(r["description"].split()) for r in rows]
    if not 2 <= len(scale) <= 5:
        raise SystemExit(f"{path} needs 2 to 5 grades")
    return scale


# ------------------------------------------------------------------ questions

def graded_question(lab, scale, subject=SENTENCE):
    return {"type": "score",
            "instructions": f"How does {subject}, relate to {lab['name']}? {lab['name']} "
                            f"means: {lab['definition']}",
            "criteria": [g.replace("{name}", lab["name"]) for g in scale]}


def fit_question(lab, subject=SENTENCE, given=""):
    return {"type": "score",
            "instructions": f"Does {lab['name']} apply to {subject}? {given}"
                            f"{lab['name']} means: {lab['definition']}",
            "criteria": [g.replace("{name}", lab["name"]) for g in FIT_SCALE]}


# The one note of every question that sends the paragraph (the 'context' field, second.context_chars of
# it centred on the sentence: Corpus.context_state).
CONTEXT_NOTE = ("The 'context' field is the paragraph around the sentence. It is there only to show what "
                "the sentence refers to. ")


def in_context(question):
    """The same question for a state that carries a 'context' field (the
    paragraph): CONTEXT_NOTE says what the paragraph is for. A different question,
    so a different hash and its own stored answers."""
    return dict(question, instructions=CONTEXT_NOTE + question["instructions"])


# ------------------------------------------------- the digital and asset questions
#
# Graded on the taxonomy's one scale (inputs/taxonomy/assets_scale.csv: 0 not at all, 1 in passing,
# 2 partly or as the means, 3 what the sentence is about), scored as the probability of the grades
# the panel counts (read.grades), the same way as a measure. A package question reads the same
# scale with "package" where it says "sentence".

def taxonomy_scale():
    """The scale of the asset set, shared by the digital question."""
    return load(ASSETS)[1]


def package_scale(scale):
    return [g.replace("sentence", "package") for g in scale]


def asset_question(lab, scale, package=False):
    """How far a sentence is about an asset (the first pass), or how far a package is for it: the asset
    named, "{name} means: {definition}", then ASSET_RULE."""
    ask = f"How far is {PACKAGE} for" if package else f"How far is {SENTENCE_FIELD} about"
    return {"type": "score",
            "instructions": f"{ask} {lab['name']}? {lab['name']} means: {lab['definition']} {ASSET_RULE}",
            "criteria": [g.replace("{name}", lab["name"]) for g in (package_scale(scale) if package else scale)]}


def digital_question():
    """How far a sentence is about a digital technology (the digital flag of inputs/taxonomy/flags.csv),
    asked with the paragraph beside it."""
    f = labels.flag("digital")
    return in_context({"type": "score",
                       "instructions": f"How far is {SENTENCE_FIELD} about {f['name']}? "
                                       f"{f['name'][:1].upper() + f['name'][1:]} is: {f['definition']}",
                       "criteria": taxonomy_scale()})


# ---------------------------------------------- the chat model's questions (second looks)

CHAT_FORMS = ("grade", "yesno", "choice", "labels", "fields")


def chat_question(instructions, form, options=None, maximum=None):
    """A chat question: what to judge, and how to reply (src/wbg_portfolio/decide/chat.py asks it and
    reads the reply)."""
    if form not in CHAT_FORMS:
        raise ValueError(f"chat: unknown reply form {form!r}")
    reply = {"form": form}
    if options is not None:
        reply["options"] = list(options)
    if maximum is not None:
        reply["max"] = int(maximum)
    return {"type": "chat", "instructions": instructions, "reply": reply}


def second_grade_question(lab, scale):
    """The 0-n grade of a measure on the shared scale (the measure's second look)."""
    grades = "\n".join(f"{i}: {t.replace('{name}', lab['name'])}" for i, t in enumerate(scale))
    return chat_question(
        f"How does {SENTENCE}, relate to {lab['name']}? {lab['name']} means: {lab['definition']}\nGrades:\n{grades}",
        "grade", maximum=len(scale) - 1)


def policy_question():
    """Investment or policy instrument, for a committed sentence (flag policy), with the paragraph
    beside it under the one CONTEXT_NOTE."""
    f = labels.flag("policy")
    return in_context(chat_question(
        f"Does the sentence commit the project to an investment or to a policy instrument? "
        f"{f['name'][:1].upper() + f['name'][1:]} means: {f['definition']}", "choice", ["investment", "policy"]))


def asset_catalogue():
    """The four assets with their types, as the chat questions show them:
    ([asset {id, name, definition}], {asset_id: [subtype {id, name, definition}]})."""
    assets, _ = load(ASSETS)
    return assets, labels.load_subtypes(ASSETS)


def asset_second_question(assets):
    """Which asset (one, a second only when the sentence names two, or none); the type is asked
    after, by asset_subtype_question. The list is in the order of the ids, not of the file, so
    reordering rows of assets.csv does not change the question."""
    assets = sorted(assets, key=lambda a: a["id"])
    return in_context(chat_question(
        f"Which digital asset is {SENTENCE_FIELD} about? Pick one, or none. Pick a second only if the "
        f"sentence itself names two.\n" + "\n".join(f"- {a['id']}: {a['name']}: {a['definition']}" for a in assets)
        + f"\n{ASSET_RULE}",
        "labels", [a["id"] for a in assets], 2))


UNSPECIFIED = "unspecified"


def asset_subtype_question(asset, types, package=False):
    """Which type of an asset a sentence (with its paragraph) or a package is about: one simple question,
    the types one a line as "- id: name: definition" in the order of their ids (so the rules a definition
    holds reach the model), then unspecified (not stated). ASSET_RULE is not said: a type is picked once
    the asset counts, and the rule does not help that pick."""
    types = sorted((t for t in types if t["id"] != UNSPECIFIED), key=lambda t: t["id"])
    subject = PACKAGE if package else SENTENCE_FIELD
    q = chat_question(
        f"Which type of {asset['name']} is {subject} about?\n"
        + "".join(f"- {t['id']}: {t['name']}: {t['definition']}\n" for t in types) + f"- {UNSPECIFIED}: not stated",
        "choice", [t["id"] for t in types] + [UNSPECIFIED])
    return q if package else in_context(q)


NO_TYPE_FITS = "none"


def placement_types(name, lab, data=None, oth=None):
    """The types a sentence of a measure can be placed under, in the order of their ids: the listed
    ones (a person's, else the proposed list) and the OTH ones proposed since (the measure's OTH file,
    or the rows `oth` while the type loop is still building it)."""
    listed = [{"id": t["type_id"], "name": t["type_name"], "definition": t["definition"]}
              for t in labels.load_types(name) if t["label_id"] == lab["id"]]
    extra = [{"id": t["type_id"], "name": t["type_name"], "definition": t["definition"]}
             for t in (oth_types(name, data) if oth is None else oth) if t.get("label_id", lab["id"]) == lab["id"]]
    return sorted(listed + extra, key=lambda t: t["id"])


def type_place_question(lab, types):
    """Which one type of a measure a kept sentence is about, or none: one simple question to the chat
    model with the paragraph, the types one a line as "- id: name: definition" in the order of their ids.
    Asked only of a sentence no type reached when each was asked on its own (types.place_types)."""
    types = sorted(types, key=lambda t: t["id"])
    return in_context(chat_question(
        f"{SENTENCE_FIELD[:1].upper() + SENTENCE_FIELD[1:]} is about {lab['name']}. Which one of these types "
        f"of it is the sentence about? Pick the one that fits; pick {NO_TYPE_FITS} when no type fits or the "
        f"sentence does not say.\n"
        + "".join(f"- {t['id']}: {t['name']}: {t['definition']}\n" for t in types)
        + f"- {NO_TYPE_FITS}: no listed type fits",
        "choice", [t["id"] for t in types] + [NO_TYPE_FITS]))


def package_asset_second_question(asset):
    """Does the package procure the asset, as the chat model's yes or no."""
    return chat_question(
        f"Does {PACKAGE} procure {asset['name']}, or equipment, works, "
        f"systems or services for it, named or clearly implied in the package's own description? A package for "
        f"something else (vehicles, audits, general works, unrelated consultancy) does not; when the description does not "
        f"make it clear, answer no. {asset['name']} means: {asset['definition']}", "yesno")


def package_measure_question(lab):
    """Does the measure apply to the package alone: it applies when what the
    package procures is the measure, named or clearly implied in the package's
    own description. Asked of the decision model as a fit question (yes,
    unsure, no)."""
    return fit_question(lab, PACKAGE, given=(
        f"It applies when what the package procures is {lab['name']}, named or clearly implied in the "
        f"package's own description. "))


# ------------------------------------- the evaluation's graders (docs/method/evaluation.md)
#
# The wording of the trial ruler the earlier model-graded trials used, so a grade here reads like
# theirs: a system line, the item laid out in the prompt, the 0-3 scale, a short JSON reply. The
# measure grade is asked alone, exactly as the ruler asked it; the digital and general-aim questions
# go in a second request. Each question is a template whose {places} the item's fields fill
# (chat.prompt); text from the label files is escaped so its braces are never read as places.

GRADER_SYSTEM = ("You are a careful, strict annotator for World Bank project documents. Output ONLY the JSON "
                 "object, with no text before or after it.")
VERDICT = ["yes", "unsure", "no"]
_SENTENCE_PART = ("\nDocument section: {section}\nProject component: {component}\n{lead_in_line}"
                  "\nParagraph (the sentence to judge is marked >>> <<<):\n{paragraph}\n")


def _esc(text):
    return str(text).replace("{", "{{").replace("}", "}}")


def grader_question(template, fields):
    """A grader's question: the template, the system line and the named fields of the reply
    (chat.parse, form "fields")."""
    return {"type": "chat", "system": GRADER_SYSTEM, "template": template,
            "reply": {"form": "fields", "fields": [list(f) for f in fields]}}


def grader_measure_question(lab, scale):
    """The ruler's measure question, alone in its request: the 0-3 grade on the shared scale, the
    sentence marked in its paragraph, worded and replied to exactly as the trial ruler asked it."""
    name = _esc(lab["name"])
    sc = "\n".join(f"{i}: {_esc(g.replace('{name}', lab['name']))}" for i, g in enumerate(scale))
    t = f"Measure: {name}\nDefinition: {_esc(lab['definition'])}\n" + _SENTENCE_PART
    t += (f"\nHow does the marked sentence (with its lead-in) relate to the measure? Judge that sentence only; "
          f"the paragraph is context.\nScale:\n{sc}\n\n")
    t += 'Reply with JSON only: {{"grade": 0-3}}'
    return grader_question(t, [("grade", {"max": len(scale) - 1})])


def grader_measure_extra_question():
    """The two further questions on a measure item, in a request of their own so the grade is asked as the
    trial asked it: how far the marked sentence is about a digital technology (the pipeline's digital
    definition and four-grade scale) and whether it is only a general aim."""
    dig, scale = labels.flag("digital"), taxonomy_scale()
    sc = "\n".join(f"{i}: {_esc(g)}" for i, g in enumerate(scale))
    name = dig["name"][:1].upper() + dig["name"][1:]
    t = "A sentence from a World Bank project appraisal document, in its paragraph.\n" + _SENTENCE_PART
    t += (f"\nTwo questions about the marked sentence (with its lead-in). Judge that sentence only; the paragraph "
          f"is context.\n- digital: How far is the marked sentence about {_esc(dig['name'])}? {_esc(name)} is: "
          f"{_esc(dig['definition'])}\nScale:\n{sc}\n"
          f"- general_aim: Is the marked sentence only a general aim, with no specific thing to be done?\n\n")
    t += 'Reply with JSON only: {{"digital": 0-3, "general_aim": "yes" | "no"}}'
    return grader_question(t, [("digital", {"max": len(scale) - 1}), ("general_aim", {"options": ["yes", "no"]})])


def grader_types_question(lab, types):
    """Which of the measure's types the marked sentence describes (any, or none)."""
    types = sorted(types, key=lambda t: t["type_id"])
    t = f"Measure: {_esc(lab['name'])}\nDefinition: {_esc(lab['definition'])}\n" + _SENTENCE_PART
    t += ("\nTypes of the measure:\n" + "\n".join(
        f"- {_esc(x['type_id'])}: {_esc(x['type_name'])}. {_esc(x['definition'])}" for x in types))
    t += ("\n\nQuestion: which of these types does the marked sentence (with its lead-in) describe? Judge that "
          "sentence only; the paragraph is context. Choose every type that applies, or none.\n"
          'Reply with JSON only: {{"types": [<type ids>]}}')
    return grader_question(t, [("types", {"options": [x["type_id"] for x in types], "many": True})])


def grader_asset_question(assets, subtypes):
    """Which digital asset the marked sentence is about (one, a second only when the sentence names two, or
    none), each with its type: the pipeline's assets, types and shared rule."""
    assets = sorted(assets, key=lambda a: a["id"])
    listing = []
    for a in assets:
        listing.append(f"- {_esc(a['id'])}: {_esc(a['name'])}: {_esc(a['definition'])}")
        listing.extend(f"    type {_esc(s['id'])}: {_esc(s['name'])}"
                       for s in sorted(subtypes.get(a["id"], []), key=lambda s: s["id"]))
    types = sorted({s["id"] for v in subtypes.values() for s in v} | {UNSPECIFIED})
    t = "A sentence from a World Bank project appraisal document, in its paragraph.\n" + _SENTENCE_PART
    t += "\nDigital assets, each with its types:\n" + "\n".join(listing) + f"\n{_esc(ASSET_RULE)}"
    t += ("\n\nQuestion: which digital asset is the marked sentence (with its lead-in) about? Judge that sentence "
          "only; the paragraph is context. Pick one, or none. Pick a second only if the sentence itself names two. "
          "For each, give the type of that asset; unspecified when the type is not stated.\n"
          'Reply with JSON only: {{"asset": "<asset id>" | "none", "type": "<type id of that asset>" | "none", '
          '"second_asset": "<asset id>" | "none", "second_type": "<type id of that asset>" | "none"}}')
    ids = [a["id"] for a in assets] + ["none"]
    return grader_question(t, [("asset", {"options": ids}), ("type", {"options": types + ["none"]}),
                               ("second_asset", {"options": ids}), ("second_type", {"options": types + ["none"]})])


def grader_package_measure_question(lab):
    """The graders' package question about a measure: the strong-link question the pipeline asks
    (package_measure_question), with the same core, "what the package procures is the measure"."""
    name = _esc(lab["name"])
    t = ("A procurement package from a World Bank project procurement plan:\nDescription: {package}\n"
         "Plan component: {package_component}\nCategory: {category}\n\n"
         f"Measure: {name}\nDefinition: {_esc(lab['definition'])}\n\n"
         f"Question: does {name} apply to the package? It applies when what the package procures is {name}, "
         "named or clearly implied in the package's own description. yes = clearly applies; unsure = the text "
         "does not say enough; no = does not apply.\n"
         'Reply with JSON only: {{"verdict": "yes" | "unsure" | "no"}}')
    return grader_question(t, [("verdict", {"options": VERDICT})])


def grader_link_question(lab):
    """The ruler's link question: does carrying out this package deliver the commitment."""
    t = ("A commitment sentence from a World Bank project appraisal document, and a procurement package from the "
         "same project's procurement plan.\n\n"
         f"Commitment measure: {_esc(lab['name'])}\nMeasure definition: {_esc(lab['definition'])}\n"
         "Appraisal component: {sentence_component}\nLead-in: {lead_in}\nSentence: {sentence}\n\n"
         "Procurement package: {package}\nPlan component: {package_component}\n"
         "Category: {category}; method: {method}; estimated amount USD: {amount}\n\n"
         "Question: does carrying out this package deliver the commitment? Answer yes when the package procures, "
         "builds, installs or contracts the asset, works, equipment, system or service the commitment concerns, or "
         "the study or service the commitment itself requires, so the commitment is delivered or applied through "
         "what the package delivers. Belonging to the same project is not enough. Answer unsure when the text does "
         "not say enough to tell, no when it does not apply.\n"
         'Reply with JSON only: {{"verdict": "yes" | "unsure" | "no"}}')
    return grader_question(t, [("verdict", {"options": VERDICT})])


def graded_questions(name):
    """{label_id: graded question} of a set, and its scale (the assets: asset_question)."""
    labs, scale = load(name)
    build = asset_question if name == ASSETS else graded_question
    return {lab["id"]: build(lab, scale) for lab in labs}, scale


OTH = "OTH."            # a proposed type's id and stored name start with this


def readable_type_name(name):
    """A type's name without the OTH. mark of a proposed type."""
    return name[len(OTH):].strip() if name.startswith(OTH) else name


def type_question(measure, t):
    """The one type question: does a type of the measure apply to a sentence already counted as a
    commitment to it (fit: yes, unsure, no). A proposed type's name is sent without its "OTH." prefix
    (the id keeps it, so the reply still maps to the type)."""
    return fit_question({"id": t["type_id"], "name": readable_type_name(t["type_name"]), "definition": t["definition"]},
                        given=f"The sentence is already counted as a commitment to {measure['name']}; this asks "
                              f"only which type it is. ")


def type_questions(name):
    """{label_id: {type_id: type question}} for the measure's types (a person's list, else the
    proposed list the types step wrote)."""
    labs, _ = load(name)
    return {lab["id"]: {t["type_id"]: type_question(lab, t) for t in labels.load_types(name)
                        if t["label_id"] == lab["id"]} for lab in labs}


def oth_types(name, data=None):
    """The OTH types the gap step proposed for a measure (data/types/<set>_oth_types.csv), [] when none."""
    from wbg_portfolio.shared.paths import data_root
    path = where(data or data_root(), "types", f"{name}_oth_types.csv")
    return read_csv(path)


def oth_type_questions(name, data=None):
    """{label_id: {type_id: type question}} for the measure's OTH types."""
    labs = {lab["id"]: lab for lab in load(name)[0]}
    out = {}
    for t in oth_types(name, data):
        lab = labs.get(t.get("label_id"))
        if lab:
            out.setdefault(lab["id"], {})[t["type_id"]] = type_question(lab, t)
    return out


def package_asset_questions():
    """{asset_id: graded question}: how far the package is for the asset, on the package scale."""
    labs, scale = load(ASSETS)
    return {a["id"]: asset_question(a, scale, package=True) for a in labs}


def package_subtype_questions():
    """{asset_id: chat question}: which type of the asset the package is for."""
    assets, subtypes = asset_catalogue()
    return {a["id"]: asset_subtype_question(a, subtypes[a["id"]], package=True)
            for a in assets if subtypes.get(a["id"])}


def score(answer, fit=False):
    """The one score of an answer, off the raw probabilities (never off
    rounded columns): P(yes) for a fit question, else the probability of the
    grades the panel counts (read.grades), each out of the total. An answer with no probability
    at all is not an answer (ask.complete asks it again), so scoring one is an error, not a 0."""
    probs = {int(k): float(v) for k, v in answer["probabilities"].items()}
    total = sum(probs.values())
    if total <= 0:
        raise ValueError(f"an answer with no probability at all has no score: {answer['probabilities']!r}")
    if fit:
        return probs.get(len(FIT_SCALE) - 1, 0.0) / total
    return sum(probs.get(g, 0.0) for g in control_panel.grades()) / total


# ------------------------------------------------------------------- states

def package_state(p):
    state = {"package": p["text"]}
    if p.get("component"):
        state["component"] = p["component"]
    return state
