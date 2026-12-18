# The pages of WBG Portfolio Review: what World Bank appraisal documents commit to
# for the digital assets a project finances. Every query and every number computed
# beyond the views is in wbg_portfolio.reader; this file only lays them out. Read only:
# no write, no model call. The
# measures come in families (climate resilience; cloud, datacenters and
# data; a measure may belong to more than one): the app opens on a page that
# asks which one to look at, and every view then shows that family only. A
# commitment is made for investment or for policy: one quiet filter in the
# top bar (all, investment, policy) governs every figure, and a cohort
# selector (all projects, a set, a sector list) every read. Two views inside a family: the overall
# picture, and one country, project, asset or measure at a time. Every chart counts commitments or projects, as the
# "Count" switch says; any bar, cell, country or card opens the projects and
# sentences behind it in the side panel. A comment, not a docstring: Express
# renders a module docstring onto the page. This is a Shiny Express file:
# wbg_portfolio.web wraps it as the App object the host mounts, and Shiny
# runs it again for every visitor.
from __future__ import annotations

import kit

import io
import json
import math
import time

import pandas as pd
import plotly.graph_objects as go
from shiny import reactive, render, req
from shiny import ui as cui
from shiny.express import input, session, ui

from wbg_portfolio.reader import counts
from wbg_portfolio.reader import downloads
from wbg_portfolio.reader import lists
from wbg_portfolio.web import format, look, store


TITLE = "WBG Portfolio Review"      # the host's apps/catalog.json carries the same words
kit.page(TITLE, navbar="view", css=look.CSS, script=look.SCRIPT)


def project_names():
    """{project_id: its name}, with the place added where two projects share a name."""
    d = frame().drop_duplicates("project_id")
    twice = d["project_name"].duplicated(keep=False)
    return {r.project_id: (f"{r.project_name} · {r.place}" if t else r.project_name)
            for r, t in zip(d.itertuples(), twice)}


def n_in_unit(df):
    """How many the page counts in df, in the unit the switch says: its commitments, or its projects once each."""
    return df["project_id"].nunique() if by_projects() else len(df)


# ---------------------------------------------------------------- data

family = reactive.value(None)        # the family being looked at; None on the Home page


kit.cached(("wbg", "warming"), store.start_warming, seconds=None)


@reactive.calc
def cohort_list():
    """The cohorts the store holds, from lists.cohorts: value, kind (set or sector) and projects."""
    return store.cohort_rows()


def package_measures(r):
    """The measures a package row's link word is about, as the reader gives them for what is in view: the
    measures it names when it names one, else the measures it only shares a digital asset with."""
    named = [m for m in (r.measure_names or "").split("; ") if m]
    return named if r.link_strength == "strong" and named else [m for m in (r.linked_measure_names or "").split("; ") if m]


def cohort_value():
    """What the reader's cohort argument takes: None for every project, a set, or "sector:<name>"."""
    return input.cohort() or None


def cohort_label(value):
    if not value:
        return "All projects"
    cl = cohort_list()
    known = dict(zip(cl["value"], cl["label"]))
    return known.get(value) or lists.COHORT_NAMES.get(value) or str(value)


def instrument():
    """The instrument the filter says, or None for both."""
    return input.instrument() or None


def by_instrument(df, *, keep_blank=False):
    """The rows of df of the instrument the filter says (all when it says both). keep_blank keeps a row that
    has no instrument too: the sentences the digital question leaves out are not all assigned one."""
    i = instrument()
    if not i:
        return df
    keep = df["instrument"] == i
    return df[keep | df["instrument"].isna()] if keep_blank else df[keep]


@reactive.calc
def everything():
    """The commitments of every family (the cohort's), whatever the instrument. A store published
    before families existed has no family: everything is then one group."""
    cohort = cohort_value()
    df = store.commitments_of(cohort)
    return df if "family" in df else df.assign(family=None)


@reactive.calc
def all_measures():
    m = store.measure_rows()
    return m if "family" in m else m.assign(family=None)


@reactive.calc
def family_table():
    """lists.families: one row per family and measure, the families the store holds."""
    return store.families_of(cohort_value())


@reactive.calc
def families():
    """The families the store holds (from lists.families, so a new one appears by itself), those named
    in FAMILIES first."""
    found = list(dict.fromkeys(family_table()["family"].dropna().tolist()))
    return [f for f in format.FAMILIES if f in found] + [f for f in found if f not in format.FAMILIES]


def chosen():
    """The family every view shows, or None when the store has one or none."""
    return family.get() if len(families()) > 1 else None


@reactive.calc
def family_frame():
    """The commitments of the chosen family, both instruments."""
    return format.family_rows(everything(), chosen())


@reactive.calc
def frame():
    """The commitments every figure on the page counts: the family's, of the instrument the filter says."""
    return by_instrument(family_frame())


@reactive.calc
def base():
    """The projects a share is taken of: every project of the cohort with a
    document read, with or without a commitment."""
    return store.projects_of(cohort_value())


def package_frame(*, stage=None, project=None):
    """The linked packages of the chosen family, cohort and instrument (of the commitments a package
    serves), with their link strength and date; of one stage ('Coming up') or one project when asked.
    lists.packages_detail reads a family by membership. The cohort is the projects base() counts: the same
    test as the reader's, and a project with a linked package always has a document read."""
    pk = store.packages_of(chosen(), instrument())
    if cohort_value():
        pk = pk[pk["project_id"].isin(base()["project_id"])]
    if stage:
        pk = pk[pk["stage"] == stage]
    if project:
        pk = pk[pk["project_id"] == project]
    return pk


@reactive.calc
def measure_table():
    return format.family_rows(all_measures(), chosen())


@reactive.calc
def type_table():
    return store.type_rows()


@reactive.calc
def asset_table():
    return store.asset_rows()


def by_projects():
    return input.unit() == "projects"


def unit_word(n=2):
    return ("project" if by_projects() else "commitment") + ("" if n == 1 else "s")


def cohort_noun():
    v = input.cohort() or ""
    if not v:
        return "projects"
    label = cohort_label(v)
    return label[:1].lower() + label[1:]


def lens_frame(lens=None, value=None):
    """The commitments of what is picked. While the picker still holds the
    last lens's value (the moment after the lens changes) this waits, so no
    output draws an empty state and then its real one a moment later: a
    chart replaced while it is still being set up never appears."""
    df = frame()
    lens, value = lens or input.lens(), value if value is not None else input.pick()
    out = df[df[format.LENS_COLUMN[lens]] == value] if value else df.iloc[0:0]
    req(len(out) > 0)
    return out


def lens_base(lens=None, value=None):
    """The projects a share inside a lens is taken of: a country's projects
    (with or without a commitment); for an asset or a measure, the projects
    that have it, so a type's share is of the measure's projects."""
    b = base()
    lens, value = lens or input.lens(), value if value is not None else input.pick()
    if lens in ("country", "project"):
        return b[b[format.LENS_COLUMN[lens]] == value]
    return b[b["project_id"].isin(lens_frame(lens, value)["project_id"])]


def tally(df, *by, of=None):
    """counts.tally in the unit the switch says; of: the projects a share is taken
    of (default: every project of the cohort)."""
    return counts.tally(df, *by, unit=input.unit(), base=base() if of is None else of)


def linked_share(df):
    """The share of the frame with a linked package, in the unit the switch says (commitments, or projects with a
    commitment); None when the frame is empty."""
    if df.empty:
        return None
    linked = df["stage"] != "No package linked"
    return df.loc[linked, "project_id"].nunique() / df["project_id"].nunique() if by_projects() else float(linked.mean())


def cell_text(r, one_base=False):
    """What a bar shows: the count; in the project view also its share, and
    its base ("6 of 10") unless every bar of the chart has the same base,
    which the chart then says once (base_line)."""
    if by_projects() and pd.notna(r["share"]):
        return format.share_text(r["n"], r["of"], base=not one_base)
    return f"{int(r['n']):,}"


def one_base(c):
    """Whether every row of a tally is a share of the same number of projects."""
    return by_projects() and c["of"].notna().all() and c["of"].nunique() == 1


def base_what(of):
    """In words, the projects a share is taken of (of as given to tally)."""
    if of is None:
        return f"{cohort_noun()} read"
    return {"country": f"{cohort_noun()} read here", "project": "projects",
            "asset": "projects with this asset", "measure": "projects with this measure"}[input.lens()]


def cell_hover(name, r):
    if by_projects():
        return f"{name}: {format.share_text(r['n'], r['of'])} projects"
    return f"{name}: {int(r['n']):,} commitments"


def splitting():
    """Whether investment and policy are told apart: not when the filter has already chosen one."""
    return instrument() is None


def split_counts(df, *by):
    """Investment and policy counts per group of df, in the unit the switch says: {group key: (investment, policy)}.
    In the project view a project with both counts in both."""
    if df.empty:
        return {}
    t = tally(df, *by, "instrument")
    out = {}
    for r in t.itertuples(index=False):
        key = tuple(getattr(r, c) for c in by)
        inv, pol = out.get(key, (0, 0))
        n = int(r.n)
        out[key] = (inv + n, pol) if r.instrument == "investment" else (inv, pol + n)
    return out


def split_tip(inv, pol):
    if by_projects():
        return (f"{inv:,} with an investment commitment, {pol:,} with a policy commitment "
                "(a project can have both)")
    return f"of which {inv:,} investment, {pol:,} policy"


# ---------------------------------------------------------------- the drill

drill = reactive.value(None)        # {"title": str, "where": {column: value}}


def open_drill(title, **where):
    drill.set({**drill_payload(title, None, **where), "at": time.time()})


@reactive.effect
@reactive.event(drill)
def _show_panel():
    if drill.get():
        ui.update_sidebar("panel", show=True)


@reactive.effect
@reactive.event(input.card)
def _card_clicked():
    c = input.card()
    if c.get("go"):
        go_to(c["go"], c["value"])
    else:
        open_drill(c["title"], **c["where"])


def go_to(lens, value):
    """Open Explore on one country, project (by id), asset or measure."""
    ui.update_navset("view", selected="Explore")
    with reactive.isolate():
        same = input.lens() == lens
    if same:
        # The picker already lists this lens: choose in it. (A pending pick
        # is only read when the lens changes, so it would wait for the next.)
        ui.update_selectize("pick", selected=value)
    else:
        pending_pick.set(value)
        ui.update_radio_buttons("lens", selected=lens)


pending_pick = reactive.value(None)


HANDLERS: dict = {}     # chart output id -> what its click does (this session)


def clickable(name, fig, keys, on_click):
    """Chart `name` with keys[i] (or keys[i][j] for a grid) behind each point;
    a click calls on_click(key)."""
    if len(fig.data):
        fig.data[0].customdata = keys
    HANDLERS[name] = on_click
    return fig


# The charts left in Plotly: the maps and the time chart. Every other chart is HTML (kit.heat_table, kit.bar_rows)
# whose click sets the same input as a card does.
CHARTS = ("ov_map", "ov_fy", "a_map", "m_map")
for _name in CHARTS:
    kit.on_click(input, _name, lambda pt, n=_name: HANDLERS[n](pt["customdata"]) if n in HANDLERS and pt.get("customdata") is not None else None)


# ---------------------------------------------------------------- layout


@reactive.effect
def _find_choices():
    df = frame()
    names = project_names()

    def ordered(col):
        # Most commitments first: the order the Explore picker uses.
        return [v for v in counts.count(df, col)[col].tolist() if pd.notna(v) and v != lists.NO_ASSET]
    groups = {"Countries and regions": {f"country|{v}": v for v in ordered("place")},
              "Projects": {f"project|{v}": names.get(v, v) for v in ordered("project_id")},
              "Digital assets": {f"asset|{v}": v for v in ordered("asset_name")},
              "Measures": {f"measure|{v}": v for v in ordered("measure_name")}}
    ui.update_selectize("find", choices=groups, selected="", server=False)


@reactive.effect
@reactive.event(input.find)
def _found():
    if input.find():
        lens, value = input.find().split("|", 1)
        go_to(lens, value)


def sentence_item(s, where):
    """One sentence of a project in the side panel: what it commits to
    (measure, solid), how (type, outline) and for what (asset, tint), where
    its procurement stands, then the words and their page."""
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
                kit.dot(stage, format.STAGE_COLOR.get(stage), hollow=stage == "No package linked"),
                class_="d-flex justify-content-between align-items-start gap-2"),
        kit.quote(s["text"], format.strength(s["p"]), format.source(s["document_kind"], s["document_date"]),
                  cui.a(f"page {int(s['page_number'])}", href=s["pdf_url"], target="_blank")
                  if s["pdf_url"] and pd.notna(s["page_number"]) else None),
        class_="mb-2")


with ui.sidebar(id="panel", position="right", open="closed", width=520, title="What is behind it"):

    @render.ui
    def panel_body():
        d = drill.get()
        if not d:
            return ui.p("Click a bar, a cell, a country or a card.")
        df = drill_frame(d)
        if df.empty:
            return cui.div(cui.h5(d["title"]), cui.p("Nothing under the filters set now."))
        sent = store.sentences_of(df["commitment_id"]).merge(
            df[["commitment_id", "project_id", "measure_name", "type_name", "asset_name", "stage", "instrument"]],
            on="commitment_id")
        # A sentence behind commitments at several stages shows the most pressing.
        order = {s: i for i, s in enumerate(lists.STAGE_URGENCY)}   # the most pressing stage first
        # One row per project and sentence: a sentence behind several commitments (two
        # assets, two types) is shown once, with every tag it carries.
        per = (sent.sort_values("posterior_probability", ascending=False)
                   .groupby(["project_id", "text"], sort=False)
                   .agg(measures=("measure_name", lambda v: sorted(set(v))),
                        types=("type_name", lambda v: sorted(set(v))),
                        assets=("asset_name", lambda v: sorted(set(v))),
                        instruments=("instrument", lambda v: sorted({x for x in v if x})),
                        stage=("stage", lambda v: min(v, key=lambda s: order.get(s, 99))),
                        p=("posterior_probability", "max"), page_number=("page_number", "first"),
                        pdf_url=("pdf_url", "first"), document_kind=("document_kind", "first"),
                        document_date=("document_date", "first"))
                   .reset_index().sort_values("p", ascending=False))
        projects = (df.groupby(["project_id", "project_name", "place"], dropna=False)
                      .agg(commitments=("commitment_id", "size"), measures=("measure_name", lambda v: sorted(set(v))))
                      .reset_index().sort_values(["commitments", "project_name"], ascending=[False, True]))
        inv = int((df["instrument"] == "investment").sum())
        head = [cui.div(cui.h5(d["title"], class_="mb-1"),
                        cui.download_button("dl_panel", "Download these", class_="btn btn-sm btn-outline-primary"),
                        class_="d-flex justify-content-between align-items-start gap-2"),
                cui.p(f"{format.plural(len(projects), 'project')} · {format.plural(len(df), 'commitment')} · "
                      f"{format.plural(len(per), 'sentence')} · {format.places(df['place'].nunique())}", class_="small mb-1"),
                cui.p(f"Of these commitments, {inv:,} are investment and {len(df) - inv:,} policy. A commitment in a "
                      "document is intent, not delivery.", class_="small mb-1", style="color:#4b5563"),
                cui.p(kit.tag("Measure", "solid"), kit.tag("Instrument", "plain"), kit.tag("Type", "outline"),
                      kit.tag("Digital asset", "tint"), class_="mb-2")]
        # Many projects: each comes closed with its strongest few sentences and the rest on its page, so a
        # click on a big cell sends a short list, not every sentence behind it (megabytes at live size).
        cap = format.SENTENCES_MAX if len(projects) <= format.OPEN_UP_TO else format.SENTENCES_SHOWN
        if len(projects) > format.OPEN_UP_TO:
            head.append(cui.p("Open a project for its strongest sentences; its page has them all.", class_="small mb-2"))
        body = []
        by_project = dict(tuple(per.groupby("project_id", sort=False)))
        for p in projects.head(format.PANEL_PROJECTS).itertuples():
            mine = by_project.get(p.project_id, per.iloc[:0])
            rows = [sentence_item(s, d["where"]) for _, s in mine.head(cap).iterrows()]
            shown, more = rows[:format.SENTENCES_SHOWN], rows[format.SENTENCES_SHOWN:]
            lines = [p.place, f"{format.plural(int(p.commitments), 'commitment')} · {format.plural(len(mine), 'sentence')}"
                     + ("" if "measure_name" in d["where"] else f" · {format.plural(len(p.measures), 'measure')}")]
            body.append(kit.fold(
                p.project_name, lines, *shown,
                cui.tags.details(cui.tags.summary(f"Show {format.plural(len(more), 'more sentence')}",
                                                  class_="small fw-semibold text-primary mb-2", style="cursor:pointer"),
                                 *more) if more else None,
                cui.p(f"{len(mine) - cap:,} more are on the project's page.", class_="small")
                if len(mine) > cap else None,
                cui.tags.button("Open the project's page", type="button", class_="btn btn-sm btn-outline-primary",
                                onclick="Shiny.setInputValue('card', "
                                + json.dumps(go_payload("project", p.project_id)) + ", {priority: 'event'})"),
                open=len(projects) <= format.OPEN_UP_TO))
        if len(projects) > format.PANEL_PROJECTS:
            body.append(cui.p(f"These are the {format.PANEL_PROJECTS} projects with the most commitments here. The other "
                              f"{len(projects) - format.PANEL_PROJECTS:,} are in the download.", class_="small mt-2"))
        return cui.div(*head, *body)


def drill_frame(d):
    """The commitments of the frame that a drill (its title and where) opens: a column equal to a value, or in a list."""
    df = frame()
    for col, val in d["where"].items():
        df = df[df[col].isin(val)] if isinstance(val, list) else df[df[col] == val]
    return df


# ======================================================= home
def enter(f, lens=None, value=None):
    """Look at family f: its Overview, or one country or project of it."""
    family.set(f)
    drill.set(None)
    ui.update_sidebar("panel", show=False)
    if lens:
        go_to(lens, value)
    else:
        ui.update_navset("view", selected="Overview")


@reactive.effect
@reactive.event(input.family_pick)
def _family_picked():
    c = input.family_pick()
    if c.get("family") in families():
        enter(c["family"], c.get("lens"), c.get("value"))


@reactive.effect
@reactive.event(input.go_home)
def _go_home():
    ui.update_navset("view", selected=format.HOME)


@reactive.effect
def _from_link():
    # .../wbg/?family=cloud_data opens that family: a link to hand to someone.
    from urllib.parse import parse_qs
    want = parse_qs(session.clientdata.url_search().lstrip("?")).get("family", [None])[0]
    fams = families()
    with reactive.isolate():
        if want in fams and len(fams) > 1 and family.get() is None:
            enter(want)


@reactive.effect
async def _address():
    # The address bar names the family being looked at, so the page's link
    # can be copied and sent: .../wbg/?family=cloud_data. Home has none.
    f = chosen()
    await session.send_custom_message("wbg_address", f"?family={f}" if f and input.view() != format.HOME else "")


@reactive.effect
def _one_place_at_a_time():
    # Overview and Explore show one family: with none chosen, back to the
    # Home page. A store with a single family has nothing to choose, so its
    # Home page is skipped and hidden.
    view, many = input.view(), len(families()) > 1
    if not many:
        ui.update_nav_panel("view", target=format.HOME, method="hide")
        if view == format.HOME:
            ui.update_navset("view", selected="Overview")
    elif view in ("Overview", "Explore") and family.get() is None:
        ui.update_navset("view", selected=format.HOME)


def crumb():
    """Where the reader is: Home, then the family the view shows. Home is the
    way back to the choice. Nothing when the store has one family."""
    f = chosen()
    if not f:
        return None
    return cui.div(
        cui.tags.a("Home", href="#", title="Choose another group",
                   onclick="Shiny.setInputValue('go_home', Date.now(), {priority: 'event'}); return false;"),
        cui.span(" › ", style="color:#6b7280"), cui.tags.strong(format.family_name(f)),
        class_="mt-3", style="font-size: 15px")


with ui.nav_panel(format.HOME):
    ui.tags.script("Shiny.addCustomMessageHandler('wbg_address', function(q) {"
                   " history.replaceState(null, '', q || window.location.pathname); });")
    ui.h2("What do you want to look at?", class_="h3 mt-4 mb-1")
    ui.p("World Bank project documents are read for what each project commits to for its digital assets. The "
         "commitments are kept in separate groups: choose one. Each group has its own measures, counts and "
         "procurement; the projects and documents read are the same.",
         class_="mb-3", style="max-width: 90ch; color:#4b5563")

    @render.ui
    def home():
        df, ft, b = everything(), family_table(), base()       # every commitment: Home has no instrument filter
        items = []
        for f in families():
            mine = format.family_rows(df, f)
            n, of = mine["project_id"].nunique(), len(b)
            measures = format.plural(int((ft["family"] == f).sum()), "measure")
            if len(mine):
                counts = [measures, format.plural(len(mine), "commitment") + f" ({format.of_which(mine)})",
                          f"{format.share_text(n, of)} {cohort_noun()} read"]
            else:
                counts = [measures, "no commitments to show here"]
            js = ("Shiny.setInputValue('family_pick', " + json.dumps({"family": f}) + ", {priority: 'event'})")
            items.append(cui.tags.button(
                {"type": "button", "class": "kit-card", "onclick": js, "style": "padding: 20px 22px; gap: 8px"},
                cui.span(format.family_name(f), class_="t", style="font-size: var(--k-fs-t)"),
                cui.span(format.FAMILIES[f][1] if f in format.FAMILIES else "", class_="s"),
                cui.span(" · ".join(counts), style="font-weight: 600")))
        return cui.div(*items, style="display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); "
                                     "gap: 16px; max-width: 1100px")


# ======================================================= overview
with ui.nav_panel("Overview"):

    @render.ui
    def ov_crumb():
        return crumb()

    with ui.div(class_="d-flex flex-wrap justify-content-between align-items-start gap-3 mt-2 mb-0"):

        @render.ui
        def ov_intro():
            f = chosen()
            what = format.FAMILIES[f][2] if f in format.FAMILIES else "Commitments" if f is None else f"{format.family_name(f)} commitments"
            return cui.p(f"{what} in World Bank project documents, with the digital assets they name and "
                         "the procurement linked to them. A commitment is one project, measure and instrument "
                         "(investment in a digital asset, or policy), grouped by asset type or measure type: "
                         "what a document says the project will or may do, not delivery. Click any bar, cell, country "
                         "or card for the commitments and sentences behind it. The About tab sets out the method "
                         "and its limits.", class_="mb-0 wbg-lead", style="flex: 1 1 560px")

        cui.download_button("dl_overview", "Download commitments (Excel)", class_="btn btn-sm btn-outline-primary flex-none")

    @render.ui
    def tiles():
        df, b = frame(), base()
        h = counts.headline(df)
        n, of = h["projects"], len(b)
        linked = linked_share(df)
        share = "—" if linked is None else f"{linked:.0%}"
        linked_note = f"of {'projects with a commitment' if by_projects() else 'commitments'} · leads, not a full account"
        return cui.layout_column_wrap(
            kit.tile("Projects with a commitment", f"{n:,}",
                     f"of {of:,} {cohort_noun()} read ({n / of:.0%})" if of else None),
            kit.tile("Commitments", f"{h['commitments']:,}",
                     format.of_which(df) if splitting()
                     else f"{instrument()} only"),
            kit.tile("Countries", f"{h['countries']:,}", "plus regional projects"),
            kit.tile("Measures", f"{h['measures']:,}"),
            kit.tile(("Projects" if by_projects() else "Commitments") + " with a linked package", share, linked_note,
                     color="secondary"),
            width="200px", fill=False, class_="my-3")

    @render.ui
    def ov_note():
        if not by_projects():
            return None
        return cui.div(f"Counting projects: a project counts once in each bar or cell it has a commitment in, so the "
                       f"bars do not add up to the number of projects. A chart names its base once when every bar "
                       f"shares it (of the {len(base()):,} {cohort_noun()} with a document read); where the base "
                       f"differs by country, region or year, each bar or cell says \"6 of 10\".",
                       class_="alert alert-light border py-2 small mb-3")

    with ui.card():
        ui.card_header("Procurement coming up, soonest first", cui.download_button(
            "dl_packages", "Download all coming up (Excel)", class_="btn btn-sm btn-outline-primary"))

        @reactive.calc
        def coming_list():
            """The linked packages still to come, soonest first, with the measures of the commitments they serve."""
            c = package_frame(stage="Coming up")
            day = pd.Timestamp.today().normalize()
            ahead = c[c["date"] >= day].sort_values(["date", "project_name"]).head(format.COMING_ROWS).reset_index(drop=True)
            ahead["measures"] = [", ".join(package_measures(r)) for r in ahead.itertuples()]
            return ahead

        @render.data_frame
        def ov_coming():
            c = coming_list()
            return render.DataGrid(pd.DataFrame({
                "Date": [format.fdate(d) for d in c["date"]],
                "Project": c["project_name"].tolist(), format.PLACE: c["place"].tolist(),
                "Measures": c["measures"].tolist(),
                "Package": [(d or "")[:120] for d in c["description"]],
                "Link": [format.LINK_WORDS.get(k, ("", ""))[0] for k in c["link_strength"]],
                "Status": c["package_status"].tolist(),
                "Estimate": [format.money(a) for a in c["estimated_amount_usd"]]}), width="100%",
                height=f"{min(330, 60 + 86 * max(len(c), 1))}px",
                selection_mode="row")

        @reactive.effect
        def _coming_clicked():
            sel = ov_coming.cell_selection()
            rows = list(sel["rows"]) if sel else []
            if rows:
                c = coming_list()
                r = c.iloc[rows[0]]
                ids = [i for i in r["commitment_ids"].split("; ") if i]
                with reactive.isolate():
                    open_drill(f"{(r['description'] or 'Package')[:80]} · {r['project_name']}", commitment_id=ids)

        @render.text
        def ov_coming_note():
            c = package_frame(stage="Coming up")
            day = pd.Timestamp.today().normalize()
            dates = pd.to_datetime(c["date"])
            ahead, past, none = int((dates >= day).sum()), int((dates < day).sum()), int(dates.isna().sum())
            return (f"{format.plural(ahead, 'linked package')} with a date still ahead"
                    + (f"; the first {format.COMING_ROWS} are listed" if ahead > format.COMING_ROWS else "")
                    + f". Not listed: {past:,} past their planned date or tender deadline with no contract recorded, "
                      f"and {none:,} with no date. A link is the model's reading: a lead to check. Link says how the "
                      "package was matched: it names the measure, or only shares a digital asset with the "
                      "commitment. Click a row for the commitments behind it.")

    with ui.card():
        ui.card_header("Where")

        @kit.plot
        def ov_map():
            return lens_map("ov_map", frame(), None, height=460, click=lambda place: go_to("country", place))

        @render.text
        def ov_regional():
            reg = frame()[frame()["is_regional"].fillna(False).astype(bool)]
            n = n_in_unit(reg)
            return (f"{format.plural(n, unit_word(1))} {'are' if n != 1 else 'is'} regional and not on the map."
                    if by_projects() else
                    f"{format.plural(n, 'commitment')} sit in regional projects and are not on the map.")

    with ui.layout_columns(col_widths=[7, 5]):
        with ui.card():
            ui.card_header("By measure")

            @render.ui
            def ov_measure():
                return bar_chart(frame(), "measure_name", go="measure", split=True, label_w=230)

        with ui.card():
            ui.card_header("By digital asset")

            @render.ui
            def ov_asset():
                return bar_chart(frame(), "asset_name", label=format.short_asset, go="asset", label_w=170)

    with ui.card():
        ui.card_header("Measures by asset, with investment and policy")

        @render.ui
        def ov_heat():
            return heat_chart(frame(), "measure_name", "asset_name", xlab=format.short_asset, row_go="measure", col_go="asset")

    with ui.layout_columns(col_widths=[7, 5]):
        with ui.card():
            ui.card_header("By approval year")

            @kit.plot
            def ov_fy():
                c = tally(frame(), "approval_fiscal_year").dropna(subset=["approval_fiscal_year"]) \
                    .sort_values("approval_fiscal_year")
                if c.empty:
                    return kit.empty("", "nothing under these filters")
                names = [f"FY{int(y)}" for y in c["approval_fiscal_year"]]
                fig = kit.bar(names, c["n"].tolist(), height=300, text=[cell_text(r) for _, r in c.iterrows()],
                              hover=[cell_hover(k, r) for k, (_, r) in zip(names, c.iterrows())])
                fig.update_xaxes(type="category")
                return clickable("ov_fy", fig, c["approval_fiscal_year"].tolist(),
                                 lambda y: open_drill(f"Approved in FY{int(y)}", approval_fiscal_year=int(y)))

            @render.text
            def ov_fy_note():
                missing = frame()[frame()["approval_fiscal_year"].isna()]
                n = n_in_unit(missing)
                return f"FY is the World Bank fiscal year, July to June. Not shown: {format.plural(n, unit_word(1))} with no approval year." \
                    if n else "FY is the World Bank fiscal year, July to June."

        with ui.card():
            ui.card_header("Linked procurement so far")

            @render.ui
            def ov_stage():
                return bar_chart(frame(), "stage", order=list(lists.STAGES[:-1]), colors=format.STAGE_COLOR, title_prefix="Linked procurement: ",
                                 label_w=130)

            @render.text
            def ov_stage_note():
                share = linked_share(frame())
                found = "" if share is None else (f"Package links are found for {share:.0%} of "
                                                  f"{'projects with a commitment' if by_projects() else 'commitments'}; "
                                                  "the rest are not shown here. ")
                return (found + "Completed means a linked contract is completed: it is not delivery of the commitment. "
                        "Coming up includes packages past their planned date. Package dropped means a linked "
                        "package was cancelled or left the plan, not that the commitment was dropped.")

# ======================================================= explore
with ui.nav_panel("Explore"):

    @render.ui
    def ex_crumb():
        return crumb()

    with ui.div(class_="d-flex flex-wrap gap-3 align-items-end my-3"):
        ui.input_radio_buttons("lens", "View by", format.LENSES, selected="country", inline=True)
        ui.input_selectize("pick", None, choices=[], width="460px")

    @reactive.effect
    def _pick_choices():
        df, lens = frame(), input.lens()
        col = format.LENS_COLUMN[lens]
        c = counts.count(df, col)
        c = c[c[col] != lists.NO_ASSET]
        with reactive.isolate():
            # Keep what was picked when only the cohort changed.
            want = pending_pick.get() or input.pick()
            pending_pick.set(None)
        choices = c[col].tolist()
        if lens == "project":
            # Projects are picked by id and listed by name, so two of one name stay apart.
            names = project_names()
            choices = {pid: names.get(pid, pid) for pid in choices}
        ui.update_selectize("pick", choices=choices,
                            selected=want if want in choices else (next(iter(choices), None)))

    @render.ui
    def lens_empty():
        if len(frame()):
            return None
        return cui.div(f"No commitments were found among the {cohort_noun()}.", class_="alert alert-light border")

    # ---------------------------------------------- one country
    with ui.panel_conditional("input.lens === 'country'"):

        @render.ui
        def c_head():
            df = lens_frame()
            if df.empty:
                return None
            return cui.TagList(facts(input.pick(), format.PLACE, df, of=lens_base(), of_what=f"{cohort_noun()} read here"),
                               also_here("country", input.pick(), input.pick()))

        with ui.card():
            ui.card_header("Its projects")

            @render.ui
            def c_projects():
                df = lens_frame()
                items = []
                for (pid, pname), rows in df.groupby(["project_id", "project_name"]):
                    ms = sorted(rows["measure_name"].unique())
                    items.append(kit.card(pname, [format.plural(len(rows), "commitment")
                                                  + (f" ({format.of_which(rows)})" if splitting() else "")
                                                  + f" · {format.plural(len(ms), 'measure')}",
                                                  " · ".join(ms)],
                                          input_id="card", payload=drill_payload(f"{pname} in {input.pick()}", {"project_id": pid})))
                return kit.cards(items)

        with ui.card():
            ui.card_header("Who commits to what")

            @render.ui
            def c_heat():
                return heat_chart(lens_frame(), "measure_name", "project_name", where={"place": input.pick()},
                                  of=lens_base(), cell_w=90)

        with ui.card():
            ui.card_header("Where each project stands, by linked procurement")

            @render.ui
            def c_board():
                return stand(lens_frame(), {"place": input.pick()})

        with ui.card():
            ui.card_header("Digital assets")

            @render.ui
            def c_assets():
                return bar_chart(lens_frame(), "asset_name", where={"place": input.pick()}, label=format.short_asset,
                                 of=lens_base(), split=True, label_w=230)

    # ---------------------------------------------- one project
    with ui.panel_conditional("input.lens === 'project'"):

        @reactive.calc
        def project_packages():
            """The project's packages linked to the commitments shown, with their link strength."""
            pid = lens_frame("project", input.pick())["project_id"].iloc[0]
            return package_frame(project=pid)

        @reactive.calc
        def project_parts():
            df = lens_frame("project", input.pick())
            if df.empty:
                return None
            pid = df["project_id"].iloc[0]
            return store.stored(("project", pid), lambda: lists.project(kit.query_df, pid))

        @render.ui
        def p_head():
            parts, df = project_parts(), lens_frame()
            if parts is None or parts["header"].empty:
                return None
            h = parts["header"].iloc[0]
            bits = [h["project_id"], h["country_name"] or h["region"], h["status"],
                    f"approved FY{int(h['approval_fiscal_year'])}" if pd.notna(h["approval_fiscal_year"]) else None,
                    format.money(h["commitment_usd_m"] * 1e6) if pd.notna(h["commitment_usd_m"]) else None,
                    f"closes {format.fdate(h['closing_date'])}" if pd.notna(h["closing_date"]) else None,
                    format.plural(int(h["documents_read"]), "document") + " read"]
            return cui.TagList(cui.card(cui.card_body(
                cui.h3(h["project_name"], class_="h4 mb-1"),
                cui.p(" · ".join(str(b) for b in bits if b), class_="mb-1", style="color:#4b5563"),
                cui.p(f"{format.plural(len(df), 'commitment')}"
                      + (f" ({format.of_which(df)})" if splitting() else "")
                      + f" under {format.plural(df['label_set'].nunique(), 'measure')} · "
                      f"{format.plural(len(project_packages()), 'linked package')}", class_="mb-0 fw-semibold"))),
                also_here("project", input.pick(), "This project"))

        with ui.layout_columns(col_widths=[6, 6]):
            with ui.card():
              ui.card_header("Digital assets its sentences name")

              @render.ui
              def p_assets():
                  # From the commitments in view (family, cohort, instrument), so a bar and what it opens agree:
                  # the sentences of those commitments that name the asset, each counted once.
                  df = lens_frame()
                  df = df[df["asset_name"] != lists.NO_ASSET]
                  a = counts.sentences_by(df, store.sentences_of(df["commitment_id"]), "asset_name")
                  if a.empty:
                      return cui.p("No asset named.", class_="wbg-bar-note")
                  pid = input.pick()
                  return kit.bar_rows([
                      {"label": format.short_asset(name), "value": float(n), "text": cui.tags.b(f"{int(n):,}"),
                       "tip": f"{name}\n{format.plural(int(n), 'sentence')} name it",
                       "payload": drill_payload(format.short_asset(name), {"project_id": pid}, asset_name=name)}
                      for name, n in zip(a["asset_name"], a["sentences"])], label_w=170, value_w=60)

            with ui.card():
              ui.card_header("Components, with cost from all funding sources")

              @render.data_frame
              def p_components():
                  parts = project_parts()
                  if parts is None:
                      return None
                  c = parts["components"]
                  return render.DataGrid(pd.DataFrame({
                      "Component": [f"{n} {name}" if n else name for n, name in zip(c["component_number"].fillna(""), c["component_name"])],
                      "US$ million": c["cost_usd_millions"].round(1)}), width="100%")


        with ui.card():
            ui.card_header("What it commits to, with the strongest sentence")

            @render.ui
            def p_commits():
                df = lens_frame()
                if df.empty:
                    return None
                ev = store.evidence_of(df["commitment_id"]).merge(
                    df[["commitment_id", "measure_name"]], on="commitment_id")
                best = ev.sort_values("posterior_probability", ascending=False).drop_duplicates("measure_name")
                out = []
                pname = df["project_name"].iloc[0]
                for m, rows in df.groupby("measure_name"):
                    b = best[best["measure_name"] == m]
                    types = sorted({format.short_type(t) for t in rows["type_name"] if t != lists.NO_TYPE})
                    assets = sorted({format.short_asset(a) for a in rows["asset_name"] if a != lists.NO_ASSET})
                    out.append(cui.div(
                        kit.card(m, [format.plural(len(rows), "commitment") + (f" ({format.of_which(rows)})" if splitting() else "")],
                                 input_id="card",
                                 payload=drill_payload(f"{m} · {pname}", {"project_id": input.pick(), "measure_name": m})),
                        cui.div(*[kit.tag(t, "outline", title="Type") for t in types],
                                *[kit.tag(a, "tint", title="Digital asset") for a in assets], class_="mt-1"),
                        kit.quote(b["text"].iloc[0], format.strength(b["posterior_probability"].iloc[0]),
                                  format.source(b["document_kind"].iloc[0], b["document_date"].iloc[0]),
                                  cui.a(f"page {int(b['page_number'].iloc[0])}", href=b["pdf_url"].iloc[0], target="_blank")
                                  if pd.notna(b["page_number"].iloc[0]) else None) if len(b) else None,
                        class_="mb-3", style="break-inside: avoid"))
                return cui.div(*out, style="columns: 2 440px; column-gap: 16px")

        with ui.card():
            ui.card_header("Its linked packages, by date")

            @kit.plot
            def p_packages():
                pk = project_packages().dropna(subset=["date"])
                if pk.empty:
                    return kit.empty("Packages", "no dated package linked")
                amount = pk["estimated_amount_usd"].fillna(0)
                # Sized within the project, between 9 and 33 pixels, so one large package cannot cover the chart.
                size = 9 + 24 * (amount / (amount.max() or 1)) ** 0.5
                hover = [f"{(d or '')[:90]}<br>{format.fdate(t)} ({k}) · {format.money(a)}<br>{format.LINK_WORDS.get(ls, ('', ''))[0]}"
                         for d, t, k, a, ls in zip(pk["description"], pk["date"], pk["date_kind"],
                                                   pk["estimated_amount_usd"], pk["link_strength"])]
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
                              line={"color": "#6b7280", "width": 1, "dash": "dot"})
                fig.add_annotation(x=today, y=1, yref="paper", yanchor="top", xanchor="left", xshift=4, text="today",
                                   showarrow=False, font={"size": 11, "color": "#6b7280"})
                return kit.figure(fig, height=300)

            @render.text
            def p_packages_note():
                pk = project_packages()
                if pk.empty:
                    return ""
                n = int(pk["date"].isna().sum())
                return ("Each bubble is a linked package at its planned date, its signing date once signed, or the date it "
                        "was due (the hover says which), sized by estimated value within this project. A filled bubble "
                        "is a package that names the measure; an open one is a package for the same asset only."
                        + (f" Not shown: {format.plural(n, 'linked package')} with no date." if n else ""))

        with ui.card():
            ui.card_header("Its linked packages")

            @render.ui
            def p_package_list():
                pk = project_packages()
                if pk.empty:
                    return cui.p("No package is linked to the commitments shown.", class_="wbg-bar-note")
                items = []
                for r in pk.sort_values(["link_rank", "date"], na_position="last").itertuples():
                    word, tip = format.LINK_WORDS.get(r.link_strength, (str(r.link_strength), ""))
                    ms = package_measures(r)
                    when = (f"{format.fdate(r.date)} ({r.date_kind})" if pd.notna(r.date) else "no date")
                    items.append(cui.div(
                        cui.span((r.description or "(no description)")[:220], class_="d"),
                        cui.span(format.money(r.estimated_amount_usd), class_="a"),
                        cui.div(kit.dot(r.stage, format.STAGE_COLOR.get(r.stage), hollow=r.stage == "No package linked"),
                                cui.span(r.package_status), cui.span(when),
                                cui.span(word, class_=f"wbg-link {r.link_strength}", title=tip),
                                cui.span("Serves: " + ", ".join(ms)) if ms else None, class_="m"),
                        class_="wbg-pkg"))
                return cui.div(*items, class_="wbg-pkgs")

            @render.text
            def p_package_list_note():
                return ("How each package was matched to the commitments: it names the measure (the package, asked on its "
                        "own, is about it), or it is for the same asset (it shares a digital asset with a sentence, which "
                        "does not say it delivers the commitment). A link is the model's reading: a lead to check.")

        with ui.card():
            ui.card_header("Documents read")

            @render.ui
            def p_docs():
                parts = project_parts()
                if parts is None:
                    return None
                return cui.tags.ul(*[cui.tags.li(cui.a(f"{r.title or r.document_kind}", href=r.pdf_url, target="_blank"),
                                                 f" · {format.DOC_KIND.get(r.document_kind, 'Project document')} · {format.fdate(r.document_date)}"
                                                 if pd.notna(r.document_date) else "")
                                     for r in parts["documents"].itertuples()])

    # ---------------------------------------------- one asset
    with ui.panel_conditional("input.lens === 'asset'"):

        @render.ui
        def a_head():
            df = lens_frame()
            if df.empty:
                return None
            d = asset_table()
            d = d[d["asset_name"] == input.pick()]
            return facts(input.pick(), "Digital asset", df, d["definition"].iloc[0] if len(d) else None)

        with ui.card():
            ui.card_header("Measures committed for it")

            @render.ui
            def a_measures():
                return bar_chart(lens_frame(), "measure_name", where={"asset_name": input.pick()}, of=lens_base(),
                                 split=True, label_w=260)

        with ui.card():
            ui.card_header("Measures by region")

            @render.ui
            def a_heat():
                return heat_chart(lens_frame(), "measure_name", "region", where={"asset_name": input.pick()},
                                  of=lens_base(), xlab=format.short_region, xtip=format.region_tip)

        with ui.card():
            ui.card_header("Where each project stands, by linked procurement")

            @render.ui
            def a_board():
                return stand(lens_frame(), {"asset_name": input.pick()})

        with ui.card():
            ui.card_header("Where")

            @kit.plot
            def a_map():
                return lens_map("a_map", lens_frame(), {"asset_name": input.pick()})

    # ---------------------------------------------- one measure
    with ui.panel_conditional("input.lens === 'measure'"):

        @render.ui
        def m_head():
            df = lens_frame()
            if df.empty:
                return None
            m = measure_table()
            m = m[m["measure_name"] == input.pick()]
            acc = None
            if len(m) and pd.notna(m["precision"].iloc[0]):
                # graded_sheet: holdout, evaluation (both final) or training (the tuning sample, provisional);
                # graded_scope "overall": too few graded rows for this measure, the figure is over all measures.
                overall = m["graded_scope"].iloc[0] == "overall"
                acc = (f"Precision {m['precision'].iloc[0]:.0%}: the share of the sentences counted "
                       + ("for all measures together (too few were graded for this measure alone)" if overall
                          else "for this measure")
                       + f" that a grader agreed with, on {int(m['graded_units'].iloc[0])} graded sentences"
                       + (" (the sample used for tuning, so provisional)" if m["graded_sheet"].iloc[0] == "training" else "")
                       + ". It does not measure commitments the method missed.")
            return facts(input.pick(), "Measure", df, m["definition"].iloc[0] if len(m) else None, acc)

        with ui.card():
            ui.card_header("The types")

            @render.ui
            def m_types():
                df = lens_frame()
                if df.empty:
                    return None
                defs = type_table()
                defs = defs[defs["label_set"] == df["label_set"].iloc[0]].drop_duplicates("type_name").set_index("type_name")["definition"]
                of = lens_base()      # the projects with this measure: a type's share is of these, said once below
                c = tally(df, "type_name", of=of)
                counts = df.groupby("type_name").agg(commitments=("commitment_id", "size"),
                                                     projects=("project_id", "nunique"))
                items = []
                for t in c["type_name"]:
                    k = counts.loc[t]
                    items.append(kit.card(format.short_type(t), [(f"{format.share_text(k['projects'], len(of), base=False)} projects · "
                                                          f"{format.plural(int(k['commitments']), 'commitment')}"),
                                                          defs.get(t, "Commitments that name no specific type." if t == lists.NO_TYPE else "")],
                                          input_id="card",
                                          payload=drill_payload(f"{format.short_type(t)} · {input.pick()}",
                                                                {"measure_name": input.pick(), "type_name": t})))
                return cui.div(kit.cards(items), cui.p(format.base_line(len(of), base_what(of)), class_="wbg-bar-note"))

        with ui.card():
            ui.card_header("Where each project stands, by linked procurement")

            @render.ui
            def m_board():
                return stand(lens_frame(), {"measure_name": input.pick()})

        with ui.card():
            ui.card_header("Where")

            @kit.plot
            def m_map():
                return lens_map("m_map", lens_frame(), {"measure_name": input.pick()})

        with ui.card():
            ui.card_header("Types by region")

            @render.ui
            def m_heat_region():
                return heat_chart(lens_frame(), "type_name", "region", ylab=format.short_type, xlab=format.short_region, xtip=format.region_tip,
                                  where={"measure_name": input.pick()}, of=lens_base(), label_w=220)

        with ui.card():
            ui.card_header("Types by asset")

            @render.ui
            def m_heat_asset():
                return heat_chart(lens_frame(), "type_name", "asset_name", ylab=format.short_type, xlab=format.short_asset,
                                  where={"measure_name": input.pick()}, of=lens_base(), label_w=220)


# ======================================================= about
@reactive.effect
@reactive.event(input.view)
def _about_has_no_panel():
    # The side panel belongs to the charts; the About view reads better at full width.
    if input.view() == "About":
        ui.update_sidebar("panel", show=False)


with ui.nav_panel("About"):
    # Written out with the page, not as a render output: an output in a panel that starts hidden never ran in
    # the served app (Shiny 1.8: the view changed and the page stayed blank). The page is built once per publish
    # (this file runs for every visitor), and a database that does not answer costs the About view, not the app.
    ui.div(cui.HTML(store.about_html()))


ui.nav_spacer()

SEARCH_ICON = ('<svg width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">'
               '<circle cx="8.5" cy="8.5" r="6"/><path d="M13 13l5 5" stroke-linecap="round"/></svg>')

with ui.nav_control(), ui.div(class_="wbg-top"):
    ui.input_select("unit", None, format.UNITS, selected="commitments", width="195px")
    ui.input_select("instrument", None, format.INSTRUMENTS, selected="", width="160px")
    ui.input_select("cohort", None, {"": "All projects"}, selected="", width="200px")
    with ui.div(class_="wbg-find", id="wbg_find"):
        cui.tags.button(cui.HTML(SEARCH_ICON), type="button", class_="btn wbg-find-btn",
                        title="Find a country, project, asset or measure",
                        **{"aria-label": "Search", "onclick": "wbgFind()"})
        with ui.div(class_="box", **{"data-bs-theme": "light"}):
            ui.input_selectize("find", None, choices=[], width="360px",
                               options={"placeholder": "Find a country, project, asset or measure"})


@reactive.effect
def _cohort_choices():
    """All projects, the sets, then the sector lists: the values lists.cohorts gives, as the reader takes them."""
    cl = cohort_list()
    with reactive.isolate():
        now = input.cohort() or ""
    sets = {v: cohort_label(v) for v in [x for x in lists.COHORT_NAMES if x in set(cl["value"])]
            + [x for x in cl.loc[cl["kind"] == "set", "value"] if x not in lists.COHORT_NAMES]}
    sectors = {v: cohort_label(v) for v in cl.loc[cl["kind"] == "sector", "value"]}
    choices = {"": "All projects"}
    if sets:
        choices["Sets of projects"] = sets
    if sectors:
        choices["Sector lists"] = sectors
    ui.update_select("cohort", choices=choices, selected=now if now in {"", *sets, *sectors} else "")


# ---------------------------------------------------------------- downloads

def workbook(sheets):
    """An Excel file in memory: sheets {name: frame}, header bold, columns sized to their content, first row frozen;
    the Notes sheet wraps its text."""
    from openpyxl.styles import Alignment, Font
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for name, df in sheets.items():
            df.to_excel(xw, sheet_name=name, index=False)
            ws = xw.sheets[name]
            ws.freeze_panes = "A2"
            for cell in ws[1]:
                cell.font = Font(bold=True)
            for i, col in enumerate(df.columns, 1):
                width = max([len(str(col))] + [len(str(v)) for v in df[col].head(200)]) + 2
                letter = ws.cell(row=1, column=i).column_letter
                ws.column_dimensions[letter].width = min(width, 60 if name != "Notes" else (24 if i < 3 else 120))
            if name == "Notes":
                for row in ws.iter_rows(min_row=2):
                    row[-1].alignment = Alignment(wrap_text=True, vertical="top")
    return buf.getvalue()


def book(level, sheet, *, shown=None, **filters):
    """A workbook of what is shown: sheet one the rows of `level` for the family, the cohort and the instrument in force
    (and `filters`); sheet two the notes (what each column means, the measures, the data date, the filters and
    the standing statements). shown: a sentence for the notes saying what the rows were chosen by."""
    f, c, i = chosen(), cohort_value(), instrument()
    flt = dict(filters)
    if i and "commitment_id" not in flt:
        flt["instrument"] = i
    data = downloads.download(kit.query_df, level, f, cohort=c, **flt)
    said = {k: v for k, v in flt.items() if k != "commitment_id"}
    if c:
        said["cohort"] = cohort_label(c)
    if i and "instrument" not in said:
        said["instrument"] = i
    if shown:
        said["rows"] = shown
    notes = downloads.download_notes(kit.query_df, level, f, said)
    return workbook({sheet: data, "Notes": notes})


def stamp():
    return f"{pd.Timestamp.today():%Y%m%d}"


def file_part():
    return "_".join(x for x in (chosen() or "all", (cohort_value() or "").replace(":", "-"), instrument() or "") if x)


@session.download(id="dl_overview", filename=lambda: f"wbg_{file_part()}_commitments_{stamp()}.xlsx")
def dl_overview():
    yield book("commitment", "Commitments")


@session.download(id="dl_packages", filename=lambda: f"wbg_{file_part()}_packages_{stamp()}.xlsx")
def dl_packages():
    yield book("package", "Packages", status="Coming up",
               shown="every linked package still to come, including those past their planned date and those "
                     "beyond the first 40 listed on the page")


@session.download(id="dl_panel", filename=lambda: f"wbg_{file_part()}_selection_{stamp()}.xlsx")
def dl_panel():
    d = drill.get()
    ids = drill_frame(d)["commitment_id"].unique().tolist() if d else []
    yield book("sentence", "Sentences", commitment_id=ids or "-",
               shown=(f"{len(ids):,} commitments opened from: {d['title']}. A sentence printed in several documents has a "
                  "row for each printing, so the rows can outnumber the sentences counted on screen.") if d else None)


# ---------------------------------------------------------------- the pieces the views share

def also_here(lens, value, name):
    """What the other families hold for this country or project: a line each,
    which opens it there. None when they hold nothing."""
    f = chosen()
    if not f:
        return None
    df = everything()
    other = by_instrument(df[df[format.LENS_COLUMN[lens]] == value])
    out = []
    for g in [x for x in families() if x != f]:
        rows = format.family_rows(other, g)
        if rows.empty:
            continue
        js = ("Shiny.setInputValue('family_pick', "
              + json.dumps({"family": g, "lens": lens, "value": value}) + ", {priority: 'event'})")
        out.append(cui.tags.button(
            {"type": "button", "class": "btn btn-sm btn-outline-primary me-2", "onclick": js},
            f"{format.family_name(g)}: {format.plural(len(rows), 'commitment')} under {format.plural(rows['label_set'].nunique(), 'measure')}"))
    if not out:
        return None
    return cui.div(cui.span(f"{name} also has commitments in ", class_="small me-1", style="color:#4b5563"), *out,
                   class_="mb-3")


def facts(name, kind, df, definition=None, note=None, *, of=None, of_what=None):
    """The head of a lens: what it is, and how many projects of how many have
    it (of: the projects it could be; default every project of the cohort)."""
    # The measure and asset heads (of=None) say how many of all the projects read have it; the charts below them
    # take the projects with that measure or asset as their base (lens_base), so a share inside is of those.
    b = base() if of is None else of
    places = df.loc[~df["is_regional"].fillna(False).astype(bool), "country_code"].nunique()
    n = df["project_id"].nunique()
    line = [f"{format.share_text(n, len(b))} {of_what or cohort_noun() + ' read'}",
            format.plural(len(df), "commitment") + (f" ({format.of_which(df)})" if splitting() else "")]
    if places and kind != format.PLACE:
        line.append(f"{places} {'country' if places == 1 else 'countries'}")
    if kind != "Measure":
        line.append(format.plural(df["label_set"].nunique(), "measure"))
    return cui.card(cui.card_body(
        cui.span(kind, class_="small", style="color:#4b5563"), cui.h3(name, class_="h4 mb-2"),
        cui.p(definition, style="max-width: 80ch") if definition else None,
        cui.p(" · ".join(line), class_="mb-0 fw-semibold"),
        cui.p(note, class_="small mb-0", style="color:#4b5563") if note else None))


def native(v):
    """A value that goes into a click's payload as plain JSON."""
    if hasattr(v, "item"):
        v = v.item()
    return int(v) if isinstance(v, float) and not math.isnan(v) and v == int(v) else v


def drill_payload(title, where, **more):
    """What a click that opens the commitments behind it sends: a title and the columns they are chosen by."""
    return {"title": title, "where": {k: native(v) for k, v in {**(where or {}), **more}.items()}}


def go_payload(lens, value):
    """What a click on a name sends to open Explore on one country, project, asset or measure."""
    return {"go": lens, "value": native(value)}


def bar_chart(df, col, *, where=None, of=None, label=lambda v: v, go=None, split=False, order=None, colors=None,
              title_prefix="", label_w=220):
    """Bars as rows, one per value of col, of commitments or projects (as the switch says). A click opens the
    commitments behind the bar in the side panel; with go (a lens), a click on the name opens the page of that
    country, project, asset or measure. split: investment and policy told apart beside each count. order: the values to show, in order, with
    zero where there is none."""
    if df.empty:
        return cui.p("Nothing under these filters.", class_="wbg-bar-note")
    c = tally(df, col, of=of)
    if order:
        c = c.set_index(col).reindex(order).reset_index()
        c["n"] = c["n"].fillna(0)
    elif col == "asset_name":
        c = pd.concat([c[c[col] != lists.NO_ASSET], c[c[col] == lists.NO_ASSET]])
    same = one_base(c.dropna(subset=["of"]))
    sp = split_counts(df, col) if split and splitting() else {}
    rows = []
    for r in c.to_dict("records"):
        k = r[col]
        text = cell_text(r, same) if pd.notna(r["n"]) else "0"
        tip = cell_hover(label(k), r)
        text_tag = cui.tags.b(text)
        if sp:
            inv, pol = sp.get((k,), (0, 0))
            text_tag = cui.span(text_tag, format.split_marks(inv, pol))
            tip += "\n" + split_tip(inv, pol)
        rows.append({"label": label(k), "value": float(r["n"]), "text": text_tag, "tip": tip,
                     "payload": drill_payload(title_prefix + label(k), where, **{col: k}),
                     "nav": go_payload(go, k) if go and k != lists.NO_ASSET else None,
                     "color": (colors or {}).get(k)})
    note = cui.p(format.base_line(c["of"].dropna().iloc[0], base_what(of)), class_="wbg-bar-note") if same else None
    return cui.div(kit.bar_rows(rows, label_w=label_w, value_w=250 if sp else 110), note)


def heat_chart(df, rows, cols, *, where=None, of=None, xlab=lambda v: v, xtip=lambda v: v, ylab=lambda v: v, row_go=None,
               col_go=None, label_w=250, cell_w=56):
    """A rows x cols grid of commitments or projects as an HTML table with totals; with investment and policy as a
    second column group (unless the filter has chosen one). xtip: the hover of a column name (a region's full name). A click on a cell, a total or a name opens what is behind
    it. In the project view a total counts each project once."""
    if df.empty:
        return cui.p("Nothing under these filters.", class_="wbg-bar-note")
    c = tally(df, rows, cols, of=of).dropna(subset=[rows, cols])
    if c.empty:
        return cui.p("Nothing under these filters.", class_="wbg-bar-note")
    r_t = tally(df, rows, of=of).dropna(subset=[rows])
    c_t = tally(df, cols, of=of).dropna(subset=[cols])
    r_order, c_order = r_t[rows].tolist(), c_t[cols].tolist()
    if lists.NO_ASSET in c_order:
        c_order = [x for x in c_order if x != lists.NO_ASSET] + [lists.NO_ASSET]
    look = {(r[rows], r[cols]): r for r in c.to_dict("records")}
    one = one_base(c)
    sp_row = split_counts(df, rows) if splitting() else None
    # a cell: its count; where the bases differ (a region, a year), its base under it
    def shown(r):
        if by_projects() and not one and pd.notna(r["of"]):
            return cui.span(cui.tags.b(f"{int(r['n']):,}"), cui.tags.br(), cui.tags.small(f"of {int(r['of']):,}"),
                            style="line-height:1.15")
        return None
    z, text, keys, hover = [], [], [], []
    for y in r_order:
        zr, tr, kr, hr = [], [], [], []
        for x in c_order:
            r = look.get((y, x))
            zr.append(int(r["n"]) if r is not None else None)
            tr.append(shown(r) if r is not None else None)
            kr.append(drill_payload(f"{ylab(y)} · {xlab(x)}", where, **{rows: y, cols: x}))
            hr.append(cell_hover(f"{ylab(y)} · {xlab(x)}", r) if r is not None else "")
        if sp_row is not None:
            inv, pol = sp_row.get((y,), (0, 0))
            zr += [inv or None, pol or None]
            tr += [None, None]
            kr += [drill_payload(f"{ylab(y)} · Investment", where, **{rows: y, "instrument": "investment"}),
                   drill_payload(f"{ylab(y)} · Policy", where, **{rows: y, "instrument": "policy"})]
            hr += [f"{ylab(y)} · investment\n{inv:,} {unit_word(inv)}", f"{ylab(y)} · policy\n{pol:,} {unit_word(pol)}"]
        z.append(zr)
        text.append(tr)
        keys.append(kr)
        hover.append(hr)
    names = [xlab(x) for x in c_order]
    groups = [(None, len(c_order))]
    col_tot = [int(c_t.set_index(cols).loc[x, "n"]) for x in c_order]
    col_keys = [drill_payload(xlab(x), where, **{cols: x}) for x in c_order]
    col_nav = [(go_payload(col_go, x) if col_go and x != lists.NO_ASSET else None) for x in c_order]
    col_tip = [xtip(x) for x in c_order]
    if sp_row is not None:
        inv_all = n_in_unit(df[df["instrument"] == "investment"])
        pol_all = n_in_unit(df[df["instrument"] == "policy"])
        names += ["Investment", "Policy"]
        groups = [("Digital asset" if cols == "asset_name" else None, len(c_order)), ("Instrument", 2)]
        col_tot += [inv_all, pol_all]
        col_keys += [drill_payload("Investment", where, instrument="investment"), drill_payload("Policy", where, instrument="policy")]
        col_nav += [None, None]
        col_tip += ["Investment", "Policy"]
    row_tot = [int(r_t.set_index(rows).loc[y, "n"]) for y in r_order]
    grand = n_in_unit(df)
    table = kit.heat_table(
        [ylab(y) for y in r_order], names, z, row_tot=row_tot, col_tot=col_tot, grand=grand,
        keys=keys, row_keys=[drill_payload(ylab(y), where, **{rows: y}) for y in r_order], col_keys=col_keys,
        grand_key=drill_payload("All of these", where),
        row_nav=[(go_payload(row_go, y) if row_go else None) for y in r_order], col_nav=col_nav, col_hover=col_tip,
        hover=hover, text=text, groups=groups, label_w=label_w, cell_w=cell_w, tot_label="All")
    note = (format.base_line(c["of"].dropna().iloc[0], base_what(of)) + ". " if one else "") \
        + ("A total counts each project once, so it is not the sum of its cells. " if by_projects() else "") \
        + ("Investment and policy: a project with both counts in both." if by_projects() and sp_row is not None else "")
    return cui.div(table, cui.p(note.strip(), class_="kit-heat-note") if note.strip() else None)


def lens_map(name, df, where, *, height=420, click=None):
    """Countries with a commitment. In the project view a country's hover
    says how many of its projects (of the cohort) are in the frame."""
    c = tally(df[~df["is_regional"].fillna(False).astype(bool)], "country_code", "place")
    if c.empty:
        return kit.empty("", "nothing on the map under these filters")
    fig = kit.world(c["country_code"], c["n"], c["place"], height=height, label=unit_word(),
                    hover=[cell_hover(r["place"], r) for _, r in c.iterrows()])
    names = list(fig.data[0].text) if len(fig.data) else []
    return clickable(name, fig, names, click or (lambda place: open_drill(place, **where, place=place)))


def stand(df, where):
    """The board: a column per stage, a card per project; a click opens that
    project's commitments at that stage. A project with commitments at
    several stages has a card in each."""
    b = counts.board(df)
    columns = []
    for s in lists.STAGES:
        rows = b[b["stage"] == s]
        items = [kit.card(r.project_name, [f"{r.place} · {format.plural(int(r.commitments), 'commitment')}",
                                           "; ".join(format.short_type(t) for t in r.types[:2]) + (f" and {len(r.types) - 2} more" if len(r.types) > 2 else "")],
                          input_id="card", payload=drill_payload(f"{r.project_name} · {s}", where,
                                                                 project_id=r.project_id, stage=s))
                 for r in rows.itertuples()]
        columns.append((s, format.STAGE_STYLE.get(s, ""), items))
    return kit.board(columns, limit=8)
