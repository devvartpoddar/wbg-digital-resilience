"""The side panel: what is behind a click, as projects that each open to their sentences. Built from the
commitments the click chose and their sentences, both handed in by pages.py, so nothing here reads a
visitor's inputs; the counts are wbg_portfolio.reader.counts'."""
from __future__ import annotations

import json

import kit
import pandas as pd
from shiny import ui as cui

from wbg_portfolio.reader import counts, lists, strength as reader_strength
from wbg_portfolio.web import charts, display, format, heads


def sentence_item(s, where, levels):
    """One sentence of a project: what it commits to (measure, solid), how (type, outline) and for what
    (asset, tint), where its procurement stands, then the words, its strength and its page. What the click
    already chose (where) is not repeated."""
    measures = [] if "measure_name" in where else s["measures"]
    instruments = [] if "instrument" in where else s["instruments"]
    types = [] if "type_name" in where else [t for t in s["types"] if t != lists.NO_TYPE]
    assets = [] if "asset_name" in where else [a for a in s["assets"] if a != lists.NO_ASSET]
    stage = s["stage"]
    return cui.div(
        cui.div(cui.div(*[kit.tag(m, "solid", title="Measure") for m in measures],
                        *[kit.tag(i.capitalize(), "plain", title="Instrument") for i in instruments],
                        *[kit.tag(format.short_type(t), "outline", title="Type") for t in types],
                        *[kit.tag(format.short_asset(a), "tint", title="Digital asset") for a in assets]),
                kit.dot(stage, format.STAGE_COLOR.get(stage), hollow=stage == lists.NO_LINK),
                class_="d-flex justify-content-between align-items-start gap-2"),
        kit.quote(s["text"], format.strength(reader_strength.strength(s["p"], levels)),
                  format.source(s["document_kind"], s["document_date"]),
                  cui.a(f"page {int(s['page_number'])}", href=s["pdf_url"], target="_blank")
                  if s["pdf_url"] and pd.notna(s["page_number"]) else None),
        class_="mb-2")


def body(d, df, sentences, levels, base_projects):
    """The panel for drill d (its title and where): df, the commitments it chose; sentences, theirs
    (lists.sentences); levels, the strength marker's (reader strength.strength_levels); base_projects: how many
    projects the cohort reads, the base of the project count."""
    if df.empty:
        return cui.div(cui.h5(d["title"]), cui.p("None of these commitments is under the filters set now: the "
                                                 "count, the instrument or the cohort changed since the click."))
    sent = sentences.merge(
        df[["commitment_id", "project_id", "measure_name", "type_name", "asset_name", "stage", "instrument"]],
        on="commitment_id")
    per = counts.drill_sentences(sent)
    projects = counts.by_project(df)
    inv, pol = counts.instruments(df)
    where = d["where"]
    head = [cui.div(cui.h5(d["title"], class_="mb-1"),
                    cui.download_button("dl_panel", "Download these", class_="btn btn-sm btn-outline-primary"),
                    class_="d-flex justify-content-between align-items-start gap-2"),
            cui.p(f"{format.share_text(counts.n_projects(projects), base_projects)} projects read · {format.plural(counts.n_commitments(df), 'commitment')} · "
                  f"{format.plural(counts.n_sentences(per), 'sentence')} · {format.places(counts.places(df))}", class_="small mb-1"),
            cui.p(f"Of these {counts.n_commitments(df):,} commitments, {inv:,} are investment and {pol:,} policy. A commitment in a "
                  "document is intent, not delivery.", class_="small mb-1", style="color:var(--k-ink2)"),
            heads.tag_legend()]
    # Many projects: each comes closed with its strongest few sentences and the rest on its page, so a
    # click on a big cell sends a short list, not every sentence behind it (megabytes at live size).
    n_projects = counts.n_projects(projects)
    many = n_projects > display.OPEN_UP_TO
    cap = display.SENTENCES_SHOWN if many else display.SENTENCES_MAX
    if many:
        head.append(cui.p("Open a project for its strongest sentences; its page has them all.", class_="small mb-2"))
    out = []
    by_project = dict(tuple(per.groupby("project_id", sort=False)))
    for p in projects.head(display.PANEL_PROJECTS).itertuples():
        mine = by_project.get(p.project_id, per.iloc[:0])
        rows = [sentence_item(s, where, levels) for _, s in mine.head(cap).iterrows()]
        shown, more = rows[:display.SENTENCES_SHOWN], rows[display.SENTENCES_SHOWN:]
        lines = [p.place, f"{format.plural(int(p.commitments), 'commitment')} · {format.plural(counts.n_sentences(mine), 'sentence')}"
                 + ("" if "measure_name" in where else f" · {format.plural(counts.n_distinct(p.measures), 'measure')}")]
        out.append(kit.fold(
            p.project_name, lines, *shown,
            cui.tags.details(cui.tags.summary(f"Show {format.plural(len(more), 'more sentence')}",
                                              class_="small fw-semibold text-primary mb-2 wbg-tap"),
                             *more) if more else None,
            cui.p(f"{counts.n_sentences(mine) - cap:,} more are on the project's page.", class_="small") if counts.n_sentences(mine) > cap else None,
            cui.tags.button("Open the project's page", type="button", class_="btn btn-sm btn-outline-primary",
                            onclick="Shiny.setInputValue('card', "
                            + json.dumps(charts.go_payload("project", p.project_id)) + ", {priority: 'event'})"),
            open=not many))
    if n_projects > display.PANEL_PROJECTS:
        out.append(cui.p(f"These are the {display.PANEL_PROJECTS} projects with the most commitments here, of "
                         f"{n_projects:,}. The other {n_projects - display.PANEL_PROJECTS:,} are in the download.",
                         class_="small mt-2"))
    return cui.div(*head, *out)
