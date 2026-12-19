"""The heads of the Explore views and the line that links across families: pieces of page built from what the
views hand in (frames, counts, the visitor's way of counting as plain values), nothing of a session."""
from __future__ import annotations

import json

import kit
import pandas as pd
from shiny import ui as cui

from wbg_portfolio.reader import counts
from wbg_portfolio.web import format

SOFT = "color:var(--k-ink2)"


def facts(name, kind, df, definition=None, note=None, *, of_n, of_what, splitting):
    """The head of a lens: what it is, and how many projects of how many have it (of_n: the projects it could
    be; of_what: those projects in words). The measure and asset heads take every project of the cohort as
    their base; the charts below them take the projects that have the measure or asset."""
    h = counts.headline(df)
    line = [f"{format.share_text(h['projects'], of_n)} {of_what}",
            format.plural(h["commitments"], "commitment") + (f" ({format.of_which(df)})" if splitting else "")]
    if h["countries"] and kind != format.PLACE:
        line.append(f"{h['countries']} {'country' if h['countries'] == 1 else 'countries'}")
    if kind != "Measure":
        line.append(format.plural(h["measures"], "measure"))
    return cui.card(cui.card_body(
        cui.span(kind, class_="small", style=SOFT), cui.h3(name, class_="h4 mb-2"),
        cui.p(definition, style="max-width: 80ch") if definition else None,
        cui.p(" · ".join(line), class_="mb-0 fw-semibold"),
        cui.p(note, class_="small mb-0", style=SOFT) if note else None))


def project_head(header, df, n_packages, splitting):
    """The card at the top of a project: its facts, then its commitments, measures and linked packages."""
    h, n = header.iloc[0], counts.headline(df)
    bits = [h["project_id"], h["country_name"] or h["region"], h["status"],
            f"approved FY{int(h['approval_fiscal_year'])}" if pd.notna(h["approval_fiscal_year"]) else None,
            format.money(h["commitment_usd_m"] * 1e6) if pd.notna(h["commitment_usd_m"]) else None,
            f"closes {format.fdate(h['closing_date'])}" if pd.notna(h["closing_date"]) else None,
            format.plural(int(h["documents_read"]), "document") + " read"]
    return cui.card(cui.card_body(
        cui.h3(h["project_name"], class_="h4 mb-1"),
        cui.p(" · ".join(str(b) for b in bits if b), class_="mb-1", style=SOFT),
        cui.p(f"{format.plural(n['commitments'], 'commitment')}"
              + (f" ({format.of_which(df)})" if splitting else "")
              + f" under {format.plural(n['measures'], 'measure')} · "
              f"{format.plural(n_packages, 'linked package')}", class_="mb-0 fw-semibold")))


def precision_note(m):
    """What the graded sample says of a measure (its row of lists.measures), or None when it has no precision."""
    if not len(m) or pd.isna(m["precision"].iloc[0]):
        return None
    # graded_sheet: holdout, evaluation (both final) or training (the tuning sample, provisional);
    # graded_scope "overall": too few graded rows for this measure, the figure is over all measures.
    overall = m["graded_scope"].iloc[0] == "overall"
    return (f"Precision {m['precision'].iloc[0]:.0%}: the share of the sentences counted "
            + ("for all measures together (too few were graded for this measure alone)" if overall else "for this measure")
            + f" that a grader agreed with, on {int(m['graded_units'].iloc[0])} graded sentences"
            + (" (the sample used for tuning, so provisional)" if m["graded_sheet"].iloc[0] == "training" else "")
            + ". It does not measure commitments the method missed.")


def also_here(rows_by_family, name):
    """What the other families hold for this country or project: a button each, which opens it there.
    rows_by_family: {family: (its commitments here, the family_pick payload that opens it)}."""
    out = []
    for g, (rows, pick) in rows_by_family.items():
        if rows.empty:
            continue
        h = counts.headline(rows)
        js = "Shiny.setInputValue('family_pick', " + json.dumps(pick) + ", {priority: 'event'})"
        out.append(cui.tags.button(
            {"type": "button", "class": "btn btn-sm btn-outline-primary me-2", "onclick": js},
            f"{format.family_name(g)}: {format.plural(h['commitments'], 'commitment')} under {format.plural(h['measures'], 'measure')}"))
    if not out:
        return None
    return cui.div(cui.span(f"{name} also has commitments in ", class_="small me-1", style=SOFT), *out, class_="mb-3")


def tag_legend():
    """What the four kinds of tag on a sentence or a commitment are, written (a tag's own title shows only on hover)."""
    return cui.p(kit.tag("Measure", "solid"), kit.tag("Instrument", "plain"), kit.tag("Type", "outline"),
                 kit.tag("Digital asset", "tint"), class_="mb-2")
