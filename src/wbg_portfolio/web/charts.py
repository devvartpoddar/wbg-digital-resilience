"""The charts the views share, as HTML: bars as rows, a grid with totals, the board of where each project
stands, and what a click on any of them sends. Nothing here reads a visitor's inputs: a chart takes the
visitor's way of counting as a Count (pages.py makes one from the top bar), so this file is loaded once
and every number comes from wbg_portfolio.reader.counts."""
from __future__ import annotations

import math
from dataclasses import dataclass

import kit
import pandas as pd
from shiny import ui as cui

from wbg_portfolio.reader import counts, lists
from wbg_portfolio.web import display, format

BASE_WORDS = {"country": "{noun} read here", "project": "projects", "asset": "projects with this asset",
              "measure": "projects with this measure"}


@dataclass(frozen=True)
class Count:
    """How one visitor counts, from the top bar: the unit (commitments or projects), the instrument filter
    (None for both), the projects a share is taken of (base), the cohort in words and the Explore lens."""
    unit: str
    instrument: str | None
    base: pd.DataFrame
    cohort_noun: str
    lens: str

    @property
    def by_projects(self):
        return self.unit == "projects"

    @property
    def splitting(self):
        """Whether investment and policy are told apart: not when the filter has already chosen one."""
        return self.instrument is None

    def tally(self, df, *by, of=None):
        """counts.tally in this unit; of: the projects a share is taken of (default: the cohort's)."""
        return counts.tally(df, *by, unit=self.unit, base=self.base if of is None else of)

    def n(self, df):
        return counts.n_in_unit(df, self.unit)

    def word(self, n=2):
        return ("project" if self.by_projects else "commitment") + ("" if n == 1 else "s")

    def base_what(self, of):
        """In words, the projects a share is taken of (of as given to tally)."""
        if of is None:
            return f"{self.cohort_noun} read"
        return BASE_WORDS[self.lens].format(noun=self.cohort_noun)

    def one_base(self, c):
        """Whether every row of a tally is a share of the same number of projects."""
        return self.by_projects and c["of"].notna().all() and c["of"].nunique() == 1

    def cell_text(self, r, one_base=False):
        """What a bar shows: the count; counting projects also its share, and its base ("6 of 10") unless
        every bar of the chart has the same base, which the chart then says once (format.base_line)."""
        if self.by_projects and pd.notna(r["share"]):
            return format.share_text(r["n"], r["of"], base=not one_base)
        return f"{int(r['n']):,}"

    def cell_hover(self, name, r):
        if self.by_projects:
            return f"{name}: {format.share_text(r['n'], r['of'])} projects"
        return f"{name}: {int(r['n']):,} commitments"

    def split_tip(self, inv, pol):
        if self.by_projects:
            return f"{inv:,} with an investment commitment, {pol:,} with a policy commitment (a project can have both)"
        return f"of which {inv:,} investment, {pol:,} policy"

    def empty(self, what="commitments"):
        """What an empty chart says: what is empty and why."""
        among = f"{self.instrument} " if self.instrument else ""
        return cui.p(f"No {among}{what} of this family among the {self.cohort_noun} under the filters set now.",
                     class_="wbg-bar-note")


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


def bar_chart(view, df, col, *, where=None, of=None, label=lambda v: v, go=None, split=False, order=None, colors=None,
              title_prefix="", label_w=220, narrow=False):
    """Bars as rows, one per value of col, in the view's unit. A click opens the commitments behind the bar in
    the side panel; with go (a lens), a click on the name opens that country, project, asset or measure.
    split: investment and policy beside each count. order: the values to show, in order, zero where none.
    narrow: the window is a phone's (below display.NARROW), so the count keeps little room beside the bar."""
    if df.empty:
        return view.empty()
    c = view.tally(df, col, of=of)
    if order:
        c = c.set_index(col).reindex(order).reset_index()
        c["n"] = c["n"].fillna(0)
    elif col == "asset_name":
        c = pd.concat([c[c[col] != lists.NO_ASSET], c[c[col] == lists.NO_ASSET]])
    same = view.one_base(c.dropna(subset=["of"]))
    sp = counts.split_counts(df, col, view.unit) if split and view.splitting else {}
    rows = []
    for r in c.to_dict("records"):
        k = r[col]
        text = view.cell_text(r, same) if pd.notna(r["n"]) else "0"
        tip = view.cell_hover(label(k), r)
        text_tag = cui.tags.b(text)
        if sp:
            inv, pol = sp.get(k, (0, 0))
            text_tag = cui.span(text_tag, format.split_marks(inv, pol))
            tip += "\n" + view.split_tip(inv, pol)
        rows.append({"label": label(k), "value": float(r["n"]), "text": text_tag, "tip": tip,
                     "payload": drill_payload(title_prefix + label(k), where, **{col: k}),
                     "nav": go_payload(go, k) if go and k != lists.NO_ASSET else None,
                     "color": (colors or {}).get(k)})
    value_w = (display.VALUE_W_PHONE_PROJECTS if view.by_projects else display.VALUE_W_PHONE) if narrow else (display.VALUE_W_SPLIT if sp else display.VALUE_W)
    note = cui.p(format.base_line(c["of"].dropna().iloc[0], view.base_what(of)), class_="wbg-bar-note") if same else None
    return cui.div(kit.bar_rows(rows, label_w=label_w, value_w=value_w), note)


def heat_chart(view, df, rows, cols, *, where=None, of=None, xlab=lambda v: v, xtip=None, ylab=lambda v: v,
               row_go=None, col_go=None, label_w=250, cell_w=display.WIDE_CELL, narrow=False):
    """A rows x cols grid in the view's unit as an HTML table with totals; investment and policy as a second
    column group unless the filter has chosen one. xtip: a column name's full form (a region's name), written
    under the grid. A click on a cell, a total or a name opens what is behind it. Counting projects, a total
    counts each once. narrow: a phone's window, where the row names get less room so the cells show."""
    c = view.tally(df, rows, cols, of=of).dropna(subset=[rows, cols]) if len(df) else df
    if c.empty:
        return view.empty()
    r_t = view.tally(df, rows, of=of).dropna(subset=[rows])
    c_t = view.tally(df, cols, of=of).dropna(subset=[cols])
    r_order, c_order = r_t[rows].tolist(), c_t[cols].tolist()
    if lists.NO_ASSET in c_order:
        c_order = [x for x in c_order if x != lists.NO_ASSET] + [lists.NO_ASSET]
    look = {(r[rows], r[cols]): r for r in c.to_dict("records")}
    one = view.one_base(c)
    sp_row = counts.split_counts(df, rows, view.unit) if view.splitting else None

    def shown(r):
        # a cell: its count; where the bases differ (a region, a year), its base under it
        if view.by_projects and not one and pd.notna(r["of"]):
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
            hr.append(view.cell_hover(f"{ylab(y)} · {xlab(x)}", r) if r is not None else "")
        if sp_row is not None:
            inv, pol = sp_row.get(y, (0, 0))
            zr += [inv or None, pol or None]
            tr += [None, None]
            kr += [drill_payload(f"{ylab(y)} · Investment", where, **{rows: y, "instrument": lists.INVESTMENT}),
                   drill_payload(f"{ylab(y)} · Policy", where, **{rows: y, "instrument": lists.POLICY})]
            hr += [f"{ylab(y)} · investment\n{inv:,} {view.word(inv)}", f"{ylab(y)} · policy\n{pol:,} {view.word(pol)}"]
        z.append(zr)
        text.append(tr)
        keys.append(kr)
        hover.append(hr)
    names = [xlab(x) for x in c_order]
    groups = [(None, len(c_order))]
    col_tot = [int(c_t.set_index(cols).loc[x, "n"]) for x in c_order]
    col_keys = [drill_payload(xlab(x), where, **{cols: x}) for x in c_order]
    col_nav = [(go_payload(col_go, x) if col_go and x != lists.NO_ASSET else None) for x in c_order]
    col_tip = [(xtip or xlab)(x) for x in c_order]
    if sp_row is not None:
        names += ["Investment", "Policy"]
        groups = [("Digital asset" if cols == "asset_name" else None, len(c_order)), ("Instrument", 2)]
        col_tot += [counts.instrument_n(df, lists.INVESTMENT, view.unit), counts.instrument_n(df, lists.POLICY, view.unit)]
        col_keys += [drill_payload("Investment", where, instrument=lists.INVESTMENT),
                     drill_payload("Policy", where, instrument=lists.POLICY)]
        col_nav += [None, None]
        col_tip += ["Investment", "Policy"]
    row_tot = [int(r_t.set_index(rows).loc[y, "n"]) for y in r_order]
    table = kit.heat_table(
        [ylab(y) for y in r_order], names, z, row_tot=row_tot, col_tot=col_tot, grand=view.n(df),
        keys=keys, row_keys=[drill_payload(ylab(y), where, **{rows: y}) for y in r_order], col_keys=col_keys,
        grand_key=drill_payload("All of these", where),
        row_nav=[(go_payload(row_go, y) if row_go else None) for y in r_order], col_nav=col_nav, col_hover=col_tip,
        hover=hover, text=text, groups=groups, label_w=min(label_w, display.NARROW_LABEL) if narrow else label_w,
        cell_w=min(cell_w, display.NARROW_CELL) if narrow else cell_w, tot_label="All")
    # a column name shortened on the page (a region's code) is written out under the grid, not only on hover
    legend = "; ".join(f"{xlab(x)}: {xtip(x).removesuffix(f' ({xlab(x)})')}" for x in c_order
                       if xtip and xtip(x) != xlab(x))
    note = (format.base_line(c["of"].dropna().iloc[0], view.base_what(of)) + ". " if one else "") \
        + ("A total counts each project once, so it is not the sum of its cells. " if view.by_projects else "") \
        + ("Investment and policy: a project with both counts in both. " if view.by_projects and sp_row is not None else "") \
        + (legend + "." if legend else "")
    return cui.div(table, cui.p(note.strip(), class_="kit-heat-note") if note.strip() else None)


def stand(df, where):
    """The board: a column per stage, a card per project; a click opens that project's commitments at that
    stage. A project with commitments at several stages has a card in each."""
    b = counts.board(df)
    columns = []
    for s in lists.STAGES:
        rows = b[b["stage"] == s]
        items = [kit.card(r.project_name, [f"{r.place} · {format.plural(int(r.commitments), 'commitment')}",
                                           "; ".join(format.short_type(t) for t in r.types[:2])
                                           + (f" and {counts.n_distinct(r.types) - 2} more" if counts.n_distinct(r.types) > 2 else "")],
                          input_id="card", payload=drill_payload(f"{r.project_name} · {s}", where,
                                                                 project_id=r.project_id, stage=s))
                 for r in rows.itertuples()]
        columns.append((s, format.STAGE_STYLE.get(s, ""), items))
    return kit.board(columns, limit=display.BOARD_ROWS)
