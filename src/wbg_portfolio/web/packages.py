"""How the linked packages are laid out: the coming-up list, a project's list and its timeline. Each takes the
frame of packages (lists.packages_detail with package_dates) and nothing of a visitor's session."""
from __future__ import annotations

import json

import kit
import pandas as pd
import plotly.graph_objects as go
from shiny import ui as cui

from wbg_portfolio.reader import counts, lists
from wbg_portfolio.web import display, format
from wbg_portfolio.web.charts import drill_payload

NO_DESCRIPTION = "(no description)"


def measures_of(r):
    """The measures a package row's link word is about, as the reader gives them for what is in view: the
    measures it names when it names one, else the measures it only shares a digital asset with."""
    named = [m for m in (r.measure_names or "").split("; ") if m]
    return named if r.link_strength == lists.STRONG and named else [m for m in (r.linked_measure_names or "").split("; ") if m]


def link_word(strength):
    return lists.LINK_WORDS.get(strength, (str(strength) if strength else ""))


def coming_row(r):
    """One package of the coming-up list as a row a finger can use: a button that opens the commitments it
    serves. Columns on a wide screen, stacked lines on a phone (look.CSS, .wbg-coming)."""
    ids = [i for i in r.commitment_ids.split("; ") if i]
    payload = drill_payload(f"{(r.description or 'Package')[:display.TITLE_CUT]} · {r.project_name}", None, commitment_id=ids)
    return cui.tags.button(
        {"type": "button", "class": "wbg-coming-row",
         "onclick": "Shiny.setInputValue('card', " + json.dumps(payload) + ", {priority: 'event'})"},
        cui.span(format.fdate(r.date), class_="dt"),
        cui.span(cui.tags.b(r.project_name), cui.tags.br(), r.place, class_="pr"),
        cui.span(", ".join(measures_of(r)), class_="ms"),
        cui.span((r.description or NO_DESCRIPTION)[:display.COMING_TEXT_CUT], class_="ds"),
        cui.span(cui.span(link_word(r.link_strength), class_=f"wbg-link {r.link_strength}"),
                 cui.tags.br(), r.package_status, class_="lk"),
        cui.span(format.money(r.estimated_amount_usd), class_="am"))


def coming_list(c):
    """The coming-up packages c (counts.coming_up), the first few open and the rest under "Show the next"."""
    rows = [coming_row(r) for r in c.itertuples()]
    head = cui.div(*[cui.span(x) for x in ("Date", "Project", "Measures", "Package", "Link and status", "Estimate")],
                   class_="wbg-coming-head")
    shown, rest = rows[:display.COMING_SHOWN], rows[display.COMING_SHOWN:]
    return cui.div(head, *shown, cui.tags.details(
        cui.tags.summary(f"Show the next {len(rest):,}", class_="wbg-tap fw-semibold text-primary"), *rest)
        if rest else None, class_="wbg-coming")


def package_item(r):
    """One package of a project's list: its description, estimate, stage, status, date and the measures it serves."""
    ms = measures_of(r)
    when = f"{format.fdate(r.date)} ({r.date_kind})" if pd.notna(r.date) else "no date"
    return cui.div(
        cui.span((r.description or NO_DESCRIPTION)[:display.LIST_TEXT_CUT], class_="d"),
        cui.span(format.money(r.estimated_amount_usd), class_="a"),
        cui.div(kit.dot(r.stage, format.STAGE_COLOR.get(r.stage), hollow=r.stage == lists.NO_LINK),
                cui.span(r.package_status), cui.span(when),
                cui.span(link_word(r.link_strength), class_=f"wbg-link {r.link_strength}"),
                cui.span("Serves: " + ", ".join(ms)) if ms else None, class_="m"),
        class_="wbg-pkg")


def package_list(pk):
    """A project's packages, closest link first then by date, the first PACKAGES_SHOWN open and the rest under
    "Show all"."""
    items = [package_item(r) for r in pk.sort_values(["link_rank", "date"], na_position="last").itertuples()]
    shown, rest = items[:display.PACKAGES_SHOWN], items[display.PACKAGES_SHOWN:]
    return cui.div(*shown, cui.tags.details(
        cui.tags.summary(f"Show the other {len(rest):,}", class_="wbg-tap fw-semibold text-primary"), *rest)
        if rest else None, class_="wbg-pkgs")


def timeline(pk):
    """The dated packages of one project as bubbles at their date, sized by estimate within the project (9 to 33
    pixels); a package with no estimate is drawn at the smallest size and says so on hover."""
    pk = pk.dropna(subset=["date"])
    if pk.empty:
        return kit.empty("Packages", "no dated package linked")
    amount = pk["estimated_amount_usd"]
    top = amount.max()
    size = 9 + 24 * (amount.fillna(0) / (top if top and pd.notna(top) else 1)) ** 0.5
    hover = [f"{(d or '')[:display.HOVER_CUT]}<br>{format.fdate(t)} ({k}) · {format.money(a)}<br>{link_word(ls)}"
             for d, t, k, a, ls in zip(pk["description"], pk["date"], pk["date_kind"], pk["estimated_amount_usd"],
                                       pk["link_strength"])]
    fig = go.Figure(go.Scatter(
        x=pk["date"], y=pk["stage"], mode="markers", text=hover,
        marker={"size": size, "opacity": 0.8, "color": [format.STAGE_COLOR.get(x) for x in pk["stage"]],
                "symbol": ["circle" if ls == "strong" else "circle-open" for ls in pk["link_strength"]],
                "line": {"width": 1.5, "color": [format.STAGE_COLOR.get(x) if ls != "strong" else "#ffffff"
                                                 for x, ls in zip(pk["stage"], pk["link_strength"])]}},
        hovertemplate="%{text}<extra></extra>"))
    fig.update_yaxes(automargin=True, categoryorder="array",
                     categoryarray=[x for x in reversed(lists.STAGES) if x in set(pk["stage"])])
    today = f"{pd.Timestamp.today():%Y-%m-%d}"
    fig.add_shape(type="line", x0=today, x1=today, y0=0, y1=1, yref="paper",
                  line={"color": display.GREY, "width": 1, "dash": "dot"})
    fig.add_annotation(x=today, y=1, yref="paper", yanchor="top", xanchor="left", xshift=4, text="today",
                       showarrow=False, font={"size": 11, "color": display.GREY})
    return kit.figure(fig, height=300)


def timeline_note(pk):
    """What the timeline shows, and what it leaves out or draws small: no date, no estimate."""
    if pk.empty:
        return ""
    undated = counts.undated(pk)
    dated = pk.dropna(subset=["date"])
    unsized = int(dated["estimated_amount_usd"].isna().sum())
    return ("Each bubble is a linked package at its planned date, its signing date once signed, or the date it "
            "was due, sized by estimated value within this project; the list below gives each package's "
            "date and which date it is. A filled bubble is a package that names the measure; an open one "
            "is a package for the same asset only."
            + (f" Not shown: {undated:,} of {counts.n_packages(pk):,} linked packages with no date." if undated else "")
            + (f" {unsized:,} with no estimate are drawn at the smallest size." if unsized else ""))
