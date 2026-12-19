"""What makes a sentence kept: the measure's band rule (a first-pass score, then two second looks
in the band) and the digital question (docs/method/decisions.md, docs/method/measures.md). Nothing here
asks a model; a moved threshold is a publish.

Two words, two rules. In this file "committed" is the band rule alone (published as
`measure_findings.measure_rule`, `passes_measure_rule`); "kept" is the band rule and digital
(`committed_digital_units`; published as `committed` and `is_committed`: the published name holds the
wider rule, and is not renamed because the tables, views and documents read it).

A score that is missing is read by what it means, not by one value: a digital score missing is
"not asked yet" (never digital, but a pair in the band is still waiting for it), a second look
missing is "waiting", and a cosine missing (a score stored without one) is 0."""
from wbg_portfolio.decide import scores
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.shared import control_panel


def band():
    """The band rule's settings (band.*)."""
    b = {"low": float(control_panel.require("band.low")),
         "context": float(control_panel.require("band.context")), "second_grade": float(control_panel.require("band.second_grade")),
         "ask_low": float(control_panel.require("band.ask_low"))}
    check_ask_low("band.", b["ask_low"], b["low"])
    return b


def check_ask_low(prefix, ask_low, low):
    """Fail loudly when the decision band is wider than the asked band: a pair the
    decision needs a second look for, but that was never asked, would wait forever."""
    if ask_low > low:
        raise SystemExit(f"panel: {prefix}ask_low ({ask_low}) is above the lowest score the decision reads "
                         f"a second look for ({low}); lower {prefix}ask_low to {low} or less, else pairs "
                         f"between them would wait for a second look that is never asked")


def check_asked(prefix, ask_low, low, ask_high, keep):
    """check_ask_low, and the asked range of a rule that keeps a score on its own
    (the package-to-asset links) must reach that score."""
    check_ask_low(prefix, ask_low, low)
    if ask_high < keep:
        raise SystemExit(f"panel: {prefix}ask_high ({ask_high}) is below the score that is kept on its own "
                         f"({keep}); raise {prefix}ask_high to {keep} or more")


def band_rule(post, ctx, second, b):
    """(committed, waiting) for a sentence x measure pair under the band rule alone (digital is
    applied after it: committed_digital_units).
    Below band.low the pair is not committed. With either second look missing
    (the context score or the chat grade) it is not committed and is waiting.
    Otherwise it is committed when the mean of the first score and the context
    score is band.context or more AND the chat grade is band.second_grade or more."""
    if post < b["low"]:
        return False, False
    if ctx is None or second is None:
        return False, True
    return (post + ctx) / 2 >= b["context"] and second >= b["second_grade"], False


def asked_band(post, b):
    """True for a first-pass score the second look is asked about: band.ask_low or more.
    What it decides is band_rule's."""
    return post >= b["ask_low"]


def look_scores(conn, kind, name):
    """{unit_id: score} of a second-look kind (measure_ctx, measure_second) of a measure."""
    return {uid: float(score) for _, _, uid, score in scores.scores(conn, kind, name, light=True)}


def measure_units(conn, corpus, name):
    """{unit_id: row} of a measure's scored units with posterior, committed and
    asked. committed is the band rule alone (band_rule); the later stages ask about the committed
    sentences that are also digital (committed_digital_units). A row also says its first
    score (score_first), the two looks (score_context, second_grade, None when
    not asked) and waiting (in the band, a look missing)."""
    qs, _ = Q.graded_questions(name)
    qshas = {lid: Q.sha(q) for lid, q in qs.items()}
    p = scores.posterior(conn, "measure", name, qshas, corpus.vector)
    b = band()
    ctx, second = look_scores(conn, "measure_ctx", name), look_scores(conn, "measure_second", name)
    dig, dig_low = digital_scores(conn), digital_ask_low()
    out = {}
    for lset, lid, uid, score, answer, served, route, rnd, cos, rank in scores.scores(conn, "measure", name):
        if uid not in corpus.row_of:
            continue
        post = p(lid, uid, score)
        row = {"label_id": lid, "score": float(score), "answer": answer, "served": served,
               "route": route, "round": rnd, "cosine": float(cos or 0), "posterior": post,
               "score_first": post, "score_context": None, "second_grade": None, "waiting": False}
        row["score_context"], row["second_grade"] = ctx.get(uid), second.get(uid)
        row["committed"], row["waiting"] = band_rule(
            post, row["score_context"], row["second_grade"], b)
        row["asked"] = asked_band(post, b)
        # no digital score yet reads as high enough to be asked, so the pair stays waiting until it is
        # asked; is_digital(None) is false, the same fact seen from the other side
        if row["waiting"] and dig.get(uid, 1.0) < dig_low:
            row["waiting"] = False                  # not digital, so never asked its second looks: not waiting
        out[uid] = row
    return out


def committed_units(conn, corpus, names):
    """[unit_id] committed to any of the measures, in order."""
    return sorted({u for n in names for u, r in measure_units(conn, corpus, n).items() if r["committed"]})


def digital_asked_units(conn, corpus, names):
    """[unit_id] the digital question is asked about: every sentence with a first-pass score
    from band.ask_low up for at least one of the measures (the range the
    measure second look is asked for), so a threshold loosened at publish finds the newly committed
    sentences already scored. Committed sentences outside that range are added."""
    asked = {u for n in names for u, r in measure_units(conn, corpus, n).items() if r.get("asked")}
    return sorted(asked | set(committed_units(conn, corpus, names)))


def digital_floor():
    """The score (P(2)+P(3)) the digital question needs for a sentence to count as digital (digital.floor)."""
    fl = float(control_panel.require("digital.floor"))
    digital_ask_low(fl)
    return fl


def digital_ask_low(floor=None):
    """The digital score (P(2)+P(3)) from which a sentence is asked its measure second looks (digital.ask_low); fails loudly when
    it is above digital.floor, because a sentence counted as digital would then have no second look."""
    low = float(control_panel.require("digital.ask_low"))
    fl = float(control_panel.require("digital.floor")) if floor is None else floor
    if low > fl:
        raise SystemExit(f"panel: digital.ask_low ({low}) is above digital.floor ({fl}); lower digital.ask_low "
                         f"to {fl} or less, else sentences counted as digital would never be asked their "
                         f"second looks")
    return low


def digital_scores(conn):
    """{unit_id: P(2)+P(3)} of the digital question (kind digital), current question only."""
    return {uid: float(score) for _, _, uid, score in scores.scores(conn, "digital", light=True)}


def is_digital(p, fl=None):
    """Whether a sentence with the digital question's score `p` (P(2)+P(3)) (None when not
    asked) counts as digital: a sentence not asked is not digital."""
    fl = digital_floor() if fl is None else fl
    return p is not None and p >= fl


def only_digital(conn, units):
    """The units the digital rule keeps."""
    dig, fl = digital_scores(conn), digital_floor()
    return [u for u in units if is_digital(dig.get(u), fl)]


def is_kept(committed, digital):
    """The one definition of a kept pair: it passes the band rule and its sentence is digital. Every
    place that composes the two (the published tables, the evaluation) reads it here."""
    return bool(committed) and bool(digital)


def committed_digital_units(conn, corpus, names):
    """[unit_id] committed to any of the measures and digital: what every
    later question (assets, links) is asked about."""
    return only_digital(conn, committed_units(conn, corpus, names))


def instruments(conn):
    """{unit_id: 'investment' | 'policy'} from the policy question (kind policy)."""
    out = {}
    for _, _, uid, _, answer, *_ in scores.scores(conn, "policy"):
        labs = (answer or {}).get("labels") or []
        if labs:
            out[uid] = labs[0]
    return out
