# The pages of WBG Portfolio Review: what World Bank appraisal documents commit to
# for the digital assets a project finances. Every query and every number computed
# beyond the views is in wbg_portfolio.reader; this file only lays them out, with the
# charts in charts.py, the side panel in side_panel.py and the files in downloads.py. Read only:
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

import json
import time

import pandas as pd
import plotly.graph_objects as go
from shiny import reactive, render, req
from shiny import ui as cui
from shiny.express import input, session, ui

from wbg_portfolio.reader import about as reader_about, counts, lists
from wbg_portfolio.web import charts, downloads, format, look, side_panel, store
from wbg_portfolio.web.charts import drill_payload


TITLE = "WBG Portfolio Review"      # the host's apps/catalog.json carries the same words
kit.page(TITLE, navbar="view", css=look.CSS, script=look.SCRIPT)


def project_names():
    """{project_id: its name}, with the place added where two projects share a name (counts.project_names)."""
    return counts.project_names(frame())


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
    """The commitments of every family (the cohort's), whatever the instrument."""
    return store.commitments_of(cohort_value())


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


def coming_row(r):
    """One package of the coming-up list as a row a finger can use: a button that opens the commitments it
    serves. Columns on a wide screen, stacked lines on a phone (look.CSS, .wbg-coming)."""
    ids = [i for i in r.commitment_ids.split("; ") if i]
    payload = drill_payload(f"{(r.description or 'Package')[:80]} · {r.project_name}", None, commitment_id=ids)
    return cui.tags.button(
        {"type": "button", "class": "wbg-coming-row",
         "onclick": "Shiny.setInputValue('card', " + json.dumps(payload) + ", {priority: 'event'})"},
        cui.span(format.fdate(r.date), class_="dt"),
        cui.span(cui.tags.b(r.project_name), cui.tags.br(), r.place, class_="pr"),
        cui.span(", ".join(package_measures(r)), class_="ms"),
        cui.span((r.description or "(no description)")[:160], class_="ds"),
        cui.span(cui.span(format.LINK_WORDS.get(r.link_strength, ("", ""))[0], class_=f"wbg-link {r.link_strength}"),
                 cui.tags.br(), r.package_status, class_="lk"),
        cui.span(format.money(r.estimated_amount_usd), class_="am"))


@reactive.calc
def measure_table():
    return format.family_rows(store.measure_rows(), chosen())


@reactive.calc
def type_table():
    return store.type_rows()


@reactive.calc
def asset_table():
    return store.asset_rows()


def by_projects():
    return input.unit() == "projects"


def cohort_noun():
    v = input.cohort() or ""
    if not v:
        return "projects"
    label = cohort_label(v)
    return label[:1].lower() + label[1:]


@reactive.calc
def view():
    """How this visitor counts, from the top bar: what every chart takes (charts.Count)."""
    return charts.Count(unit=input.unit(), instrument=instrument(), base=base(), cohort_noun=cohort_noun(),
                        lens=input.lens())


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


narrow_window = reactive.value(False)     # the visitor's window is a phone's: below charts.NARROW pixels


@reactive.effect
@reactive.event(input.wbg_narrow)
def _window_width():
    # look.SCRIPT says it at connect and on a resize; a chart is laid out wide until then
    narrow_window.set(bool(input.wbg_narrow()))


def narrow():
    return narrow_window.get()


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


with ui.sidebar(id="panel", position="right", open="closed", width=520, title="What is behind it"):

    @render.ui
    def panel_body():
        d = drill.get()
        if not d:
            return ui.p("Tap or click a bar, a cell, a country or a card to see the commitments behind it here.")
        df = drill_frame(d)
        return side_panel.body(d, df, store.sentences_of(df["commitment_id"]), store.strength_levels())


def drill_frame(d):
    """The commitments of the frame that a drill (its title and where) opens: a column equal to a value, or in a list."""
    df = frame()
    for col, val in d["where"].items():
        df = df[df[col].isin(val)] if isinstance(val, (list, tuple)) else df[df[col] == val]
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
        class_="mt-3 wbg-crumb", style="font-size: 15px")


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
            h = counts.headline(mine)
            measures = format.plural(int(ft.loc[ft["family"] == f, "family_measures"].iloc[0]), "measure")
            if len(mine):
                said = [measures, format.plural(h["commitments"], "commitment") + f" ({format.of_which(mine)})",
                        f"{format.share_text(h['projects'], len(b))} {cohort_noun()} read have one"]
            else:
                said = [measures, f"no commitments among the {cohort_noun()}"]
            js = ("Shiny.setInputValue('family_pick', " + json.dumps({"family": f}) + ", {priority: 'event'})")
            items.append(cui.tags.button(
                {"type": "button", "class": "kit-card", "onclick": js, "style": "padding: 20px 22px; gap: 8px"},
                cui.span(format.family_name(f), class_="t", style="font-size: var(--k-fs-t)"),
                cui.span(format.FAMILIES[f][1] if f in format.FAMILIES else "", class_="s"),
                cui.span(" · ".join(said), style="font-weight: 600")))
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
                         "what a document says the project will or may do, not delivery. Tap or click any bar, cell, country "
                         "or card for the commitments and sentences behind it. The About tab sets out the method "
                         "and its limits.", class_="mb-0 wbg-lead", style="flex: 1 1 560px")

        cui.download_button("dl_overview", "Download commitments (Excel)", class_="btn btn-sm btn-outline-primary flex-none")

    @render.ui
    def tiles():
        df, b, v = frame(), base(), view()
        h, of = counts.headline(df), len(base())
        linked = counts.linked_share(df, v.unit)
        share = "—" if linked is None else f"{linked:.0%}"
        linked_note = f"of {'projects with a commitment' if v.by_projects else 'commitments'} · leads, not a full account"
        in_family = family_table()
        if chosen():
            in_family = in_family[in_family["family"] == chosen()]
        return cui.div(
            kit.tile("Projects with a commitment", f"{h['projects']:,}",
                     f"of {of:,} {cohort_noun()} read ({h['projects'] / of:.0%})" if of else None),
            kit.tile("Commitments", f"{h['commitments']:,}",
                     format.of_which(df) if v.splitting else f"{instrument()} only"),
            kit.tile("Countries", f"{h['countries']:,}",
                     f"of {counts.countries(b):,} with a project read, plus regional projects"),
            kit.tile("Measures", f"{h['measures']:,}", f"of {in_family['label_set'].nunique():,} in this group"),
            kit.tile(("Projects" if v.by_projects else "Commitments") + " with a linked package", share, linked_note,
                     color="secondary"),
            class_="wbg-tiles my-3")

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

        @render.ui
        def ov_coming():
            c = counts.coming_up(package_frame(stage="Coming up")).head(format.COMING_ROWS)
            if c.empty:
                return cui.p("No linked package of this group has a date still ahead.", class_="wbg-bar-note")
            rows = [coming_row(r) for r in c.itertuples()]
            head = cui.div(*[cui.span(x) for x in ("Date", "Project", "Measures", "Package", "Link and status",
                                                    "Estimate")], class_="wbg-coming-head")
            shown, rest = rows[:format.COMING_SHOWN], rows[format.COMING_SHOWN:]
            return cui.div(head, *shown, cui.tags.details(
                cui.tags.summary(f"Show the next {len(rest):,}", class_="wbg-tap fw-semibold text-primary"), *rest)
                if rest else None, class_="wbg-coming")

        @render.text
        def ov_coming_note():
            n = counts.coming_counts(package_frame())
            return (f"{format.plural(n['ahead'], 'linked package')} with a date still ahead (planned or out to tender)"
                    + (f"; the first {format.COMING_ROWS} are listed" if n["ahead"] > format.COMING_ROWS else "")
                    + f". Not listed: {n['past']:,} past their planned date or bid deadline with no contract recorded, "
                      f"and {n['undated']:,} with no date. A link is the model's reading: a lead to check. Link says how "
                      "the package was matched: it names the measure, or only shares a digital asset with the "
                      "commitment. Tap or click a row for the commitments behind it.")

    with ui.card():
        ui.card_header("Where")

        @kit.plot
        def ov_map():
            return lens_map("ov_map", frame(), None, height=460, click=lambda place: go_to("country", place))

        @render.text
        def ov_regional():
            df, v = frame(), view()
            n = v.n(df[df["is_regional"].fillna(False).astype(bool)])
            return f"{n:,} of {v.n(df):,} {v.word()} are in regional projects and not on the map."

    with ui.layout_columns(col_widths=[7, 5]):
        with ui.card():
            ui.card_header("By measure")

            @render.ui
            def ov_measure():
                return charts.bar_chart(view(), frame(), "measure_name", go="measure", split=True, label_w=230,
                                        narrow=narrow())

        with ui.card():
            ui.card_header("By digital asset")

            @render.ui
            def ov_asset():
                return charts.bar_chart(view(), frame(), "asset_name", label=format.short_asset, go="asset", label_w=170,
                                        narrow=narrow())

    with ui.card():
        ui.card_header("Measures by asset, with investment and policy")

        @render.ui
        def ov_heat():
            return charts.heat_chart(view(), frame(), "measure_name", "asset_name", xlab=format.short_asset,
                                     row_go="measure", col_go="asset", narrow=narrow())

    with ui.layout_columns(col_widths=[7, 5]):
        with ui.card():
            ui.card_header("By approval year")

            @kit.plot
            def ov_fy():
                v = view()
                c = v.tally(frame(), "approval_fiscal_year").dropna(subset=["approval_fiscal_year"]) \
                    .sort_values("approval_fiscal_year")
                if c.empty:
                    return kit.empty("", "no commitment with an approval year under these filters")
                names = [f"FY{int(y)}" for y in c["approval_fiscal_year"]]
                fig = kit.bar(names, c["n"].tolist(), height=300, text=[v.cell_text(r) for _, r in c.iterrows()],
                              hover=[v.cell_hover(k, r) for k, (_, r) in zip(names, c.iterrows())])
                fig.update_xaxes(type="category")
                return clickable("ov_fy", fig, c["approval_fiscal_year"].tolist(),
                                 lambda y: open_drill(f"Approved in FY{int(y)}", approval_fiscal_year=int(y)))

            @render.text
            def ov_fy_note():
                df, v = frame(), view()
                n = v.n(df[df["approval_fiscal_year"].isna()])
                return (f"FY is the World Bank fiscal year, July to June. Not shown: {n:,} of {v.n(df):,} {v.word()} "
                        "with no approval year." if n else "FY is the World Bank fiscal year, July to June.")

        with ui.card():
            ui.card_header("Linked procurement so far")

            @render.ui
            def ov_stage():
                return charts.bar_chart(view(), frame(), "stage", order=list(lists.STAGES[:-1]), colors=format.STAGE_COLOR,
                                        title_prefix="Linked procurement: ", label_w=130, narrow=narrow())

            @render.text
            def ov_stage_note():
                v = view()
                share = counts.linked_share(frame(), v.unit)
                found = "" if share is None else (f"Package links are found for {share:.0%} of the {v.n(frame()):,} "
                                                  f"{'projects with a commitment' if v.by_projects else 'commitments'}; "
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
        among = f"{instrument()} " if instrument() else ""
        return cui.div(f"No {among}commitments of this group were found among the {cohort_noun()}, so there is "
                       "nothing to pick.", class_="alert alert-light border")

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
                items = []
                for r in counts.by_project(lens_frame()).sort_values("project_name").itertuples():
                    items.append(kit.card(r.project_name, [format.plural(int(r.commitments), "commitment")
                                                           + (f" (of which {int(r.investment):,} investment, "
                                                              f"{int(r.policy):,} policy)" if view().splitting else "")
                                                           + f" · {format.plural(len(r.measures), 'measure')}",
                                                           " · ".join(r.measures)],
                                          input_id="card",
                                          payload=drill_payload(f"{r.project_name} in {input.pick()}", {"project_id": r.project_id})))
                return kit.cards(items)

        with ui.card():
            ui.card_header("Who commits to what")

            @render.ui
            def c_heat():
                return charts.heat_chart(view(), lens_frame(), "measure_name", "project_name", where={"place": input.pick()},
                                         of=lens_base(), cell_w=90, narrow=narrow())

        with ui.card():
            ui.card_header("Where each project stands, by linked procurement")

            @render.ui
            def c_board():
                return charts.stand(lens_frame(), {"place": input.pick()})

        with ui.card():
            ui.card_header("Digital assets")

            @render.ui
            def c_assets():
                return charts.bar_chart(view(), lens_frame(), "asset_name", where={"place": input.pick()},
                                        label=format.short_asset, of=lens_base(), split=True, label_w=230,
                                        narrow=narrow())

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
            h, n = parts["header"].iloc[0], counts.headline(df)
            bits = [h["project_id"], h["country_name"] or h["region"], h["status"],
                    f"approved FY{int(h['approval_fiscal_year'])}" if pd.notna(h["approval_fiscal_year"]) else None,
                    format.money(h["commitment_usd_m"] * 1e6) if pd.notna(h["commitment_usd_m"]) else None,
                    f"closes {format.fdate(h['closing_date'])}" if pd.notna(h["closing_date"]) else None,
                    format.plural(int(h["documents_read"]), "document") + " read"]
            return cui.TagList(cui.card(cui.card_body(
                cui.h3(h["project_name"], class_="h4 mb-1"),
                cui.p(" · ".join(str(b) for b in bits if b), class_="mb-1", style="color:#4b5563"),
                cui.p(f"{format.plural(n['commitments'], 'commitment')}"
                      + (f" ({format.of_which(df)})" if view().splitting else "")
                      + f" under {format.plural(n['measures'], 'measure')} · "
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
                      return cui.p("No sentence of the commitments shown names a digital asset.", class_="wbg-bar-note")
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
                  if c.empty:
                      return None
                  return render.DataGrid(pd.DataFrame({
                      "Component": [f"{n} {name}" if n else name for n, name in zip(c["component_number"].fillna(""), c["component_name"])],
                      "US$ million": c["cost_usd_millions"].round(1)}), width="100%")

              @render.text
              def p_components_note():
                  parts = project_parts()
                  return ("The project's documents read list no component." if parts is not None
                          and parts["components"].empty else "")


        with ui.card():
            ui.card_header("What it commits to, with the strongest sentence")

            @render.ui
            def p_commits():
                df = lens_frame()
                if df.empty:
                    return None
                best = counts.strongest_by(store.evidence_of(df["commitment_id"]).merge(
                    df[["commitment_id", "measure_name"]], on="commitment_id"), "measure_name")
                levels = store.strength_levels()
                out = []
                pname = df["project_name"].iloc[0]
                for m, rows in df.groupby("measure_name"):
                    b = best[best["measure_name"] == m]
                    types = sorted({format.short_type(t) for t in rows["type_name"] if t != lists.NO_TYPE})
                    assets = sorted({format.short_asset(a) for a in rows["asset_name"] if a != lists.NO_ASSET})
                    out.append(cui.div(
                        kit.card(m, [format.plural(len(rows), "commitment") + (f" ({format.of_which(rows)})" if view().splitting else "")],
                                 input_id="card",
                                 payload=drill_payload(f"{m} · {pname}", {"project_id": input.pick(), "measure_name": m})),
                        cui.div(*[kit.tag(t, "outline", title="Type") for t in types],
                                *[kit.tag(a, "tint", title="Digital asset") for a in assets], class_="mt-1"),
                        kit.quote(b["text"].iloc[0], format.strength(reader_about.strength(b["posterior_probability"].iloc[0], levels)),
                                  format.source(b["document_kind"].iloc[0], b["document_date"].iloc[0]),
                                  cui.a(f"page {int(b['page_number'].iloc[0])}", href=b["pdf_url"].iloc[0], target="_blank")
                                  if pd.notna(b["page_number"].iloc[0]) else None) if len(b) else None,
                        class_="mb-3", style="break-inside: avoid"))
                return cui.div(*out, class_="wbg-columns")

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
                        "was due, sized by estimated value within this project; the list below gives each package's "
                        "date and which date it is. A filled bubble is a package that names the measure; an open one "
                        "is a package for the same asset only."
                        + (f" Not shown: {n:,} of {len(pk):,} linked packages with no date." if n else ""))

        with ui.card():
            ui.card_header("Its linked packages")

            @render.ui
            def p_package_list():
                pk = project_packages()
                if pk.empty:
                    return cui.p("No package is linked to the commitments shown.", class_="wbg-bar-note")
                items = []
                for r in pk.sort_values(["link_rank", "date"], na_position="last").itertuples():
                    word = format.LINK_WORDS.get(r.link_strength, (str(r.link_strength), ""))[0]
                    ms = package_measures(r)
                    when = (f"{format.fdate(r.date)} ({r.date_kind})" if pd.notna(r.date) else "no date")
                    items.append(cui.div(
                        cui.span((r.description or "(no description)")[:220], class_="d"),
                        cui.span(format.money(r.estimated_amount_usd), class_="a"),
                        cui.div(kit.dot(r.stage, format.STAGE_COLOR.get(r.stage), hollow=r.stage == "No package linked"),
                                cui.span(r.package_status), cui.span(when),
                                cui.span(word, class_=f"wbg-link {r.link_strength}"),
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
                return charts.bar_chart(view(), lens_frame(), "measure_name", where={"asset_name": input.pick()},
                                        of=lens_base(), split=True, label_w=260, narrow=narrow())

        with ui.card():
            ui.card_header("Measures by region")

            @render.ui
            def a_heat():
                return charts.heat_chart(view(), lens_frame(), "measure_name", "region", where={"asset_name": input.pick()},
                                         of=lens_base(), xlab=format.short_region, xtip=format.region_tip, narrow=narrow())

        with ui.card():
            ui.card_header("Where each project stands, by linked procurement")

            @render.ui
            def a_board():
                return charts.stand(lens_frame(), {"asset_name": input.pick()})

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
                c = view().tally(df, "type_name", of=of)
                per_type = counts.by_type(df).set_index("type_name")
                items = []
                for t in c["type_name"]:
                    k = per_type.loc[t]
                    items.append(kit.card(format.short_type(t), [(f"{format.share_text(k['projects'], len(of), base=False)} projects · "
                                                          f"{format.plural(int(k['commitments']), 'commitment')}"),
                                                          defs.get(t, "Commitments that name no specific type." if t == lists.NO_TYPE else "")],
                                          input_id="card",
                                          payload=drill_payload(f"{format.short_type(t)} · {input.pick()}",
                                                                {"measure_name": input.pick(), "type_name": t})))
                return cui.div(kit.cards(items), cui.p(format.base_line(len(of), view().base_what(of)), class_="wbg-bar-note"))

        with ui.card():
            ui.card_header("Where each project stands, by linked procurement")

            @render.ui
            def m_board():
                return charts.stand(lens_frame(), {"measure_name": input.pick()})

        with ui.card():
            ui.card_header("Where")

            @kit.plot
            def m_map():
                return lens_map("m_map", lens_frame(), {"measure_name": input.pick()})

        with ui.card():
            ui.card_header("Types by region")

            @render.ui
            def m_heat_region():
                return charts.heat_chart(view(), lens_frame(), "type_name", "region", ylab=format.short_type,
                                         xlab=format.short_region, xtip=format.region_tip,
                                         where={"measure_name": input.pick()}, of=lens_base(), label_w=220, narrow=narrow())

        with ui.card():
            ui.card_header("Types by asset")

            @render.ui
            def m_heat_asset():
                return charts.heat_chart(view(), lens_frame(), "type_name", "asset_name", ylab=format.short_type,
                                         xlab=format.short_asset, where={"measure_name": input.pick()}, of=lens_base(),
                                         label_w=220, narrow=narrow())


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

def book(level, sheet, *, shown=None, **filters):
    """downloads.book under this visitor's family, cohort and instrument."""
    return downloads.book(level, sheet, family=chosen(), cohort=cohort_value(), cohort_label=cohort_label(cohort_value()),
                          instrument=instrument(), shown=shown, **filters)


def file_name(what):
    return downloads.file_name(what, family=chosen(), cohort=cohort_value(), instrument=instrument())


@session.download(id="dl_overview", filename=lambda: file_name("commitments"))
def dl_overview():
    yield book("commitment", "Commitments")


@session.download(id="dl_packages", filename=lambda: file_name("packages"))
def dl_packages():
    yield book("package", "Packages", status="Coming up",
               shown="every linked package still to come, including those past their planned date and those "
                     f"beyond the first {format.COMING_ROWS} listed on the page")


@session.download(id="dl_panel", filename=lambda: file_name("selection"))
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
            f"{format.family_name(g)}: {format.plural(counts.headline(rows)['commitments'], 'commitment')} under "
            f"{format.plural(counts.headline(rows)['measures'], 'measure')}"))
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
    h = counts.headline(df)
    line = [f"{format.share_text(h['projects'], len(b))} {of_what or cohort_noun() + ' read'}",
            format.plural(h["commitments"], "commitment") + (f" ({format.of_which(df)})" if view().splitting else "")]
    if h["countries"] and kind != format.PLACE:
        line.append(f"{h['countries']} {'country' if h['countries'] == 1 else 'countries'}")
    if kind != "Measure":
        line.append(format.plural(h["measures"], "measure"))
    return cui.card(cui.card_body(
        cui.span(kind, class_="small", style="color:#4b5563"), cui.h3(name, class_="h4 mb-2"),
        cui.p(definition, style="max-width: 80ch") if definition else None,
        cui.p(" · ".join(line), class_="mb-0 fw-semibold"),
        cui.p(note, class_="small mb-0", style="color:#4b5563") if note else None))


def lens_map(name, df, where, *, height=420, click=None):
    """Countries with a commitment. In the project view a country's hover
    says how many of its projects (of the cohort) are in the frame."""
    v = view()
    c = v.tally(df[~df["is_regional"].fillna(False).astype(bool)], "country_code", "place")
    if c.empty:
        return kit.empty("", "no commitment here is in a single country: regional projects are not mapped")
    fig = kit.world(c["country_code"], c["n"], c["place"], height=height, label=v.word(),
                    hover=[v.cell_hover(r["place"], r) for _, r in c.iterrows()])
    names = list(fig.data[0].text) if len(fig.data) else []
    return clickable(name, fig, names, click or (lambda place: open_drill(place, **where, place=place)))
