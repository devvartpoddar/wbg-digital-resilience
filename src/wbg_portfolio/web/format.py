"""The words the pages use and how a value is written: the families, lenses and units a page offers,
the short forms of an asset, a region and a type, money, dates, shares and plurals. No query and
nothing of a visitor's session: every function here gives the same text for the same values."""
from shiny import ui as cui
import pandas as pd

from wbg_portfolio.reader import lists


# The families of measures (the `family` column of a measure's file in the
# pipeline), in the order the Home page lists them: the name shown, what the
# card says it covers, and how the Overview opens. A family the pipeline adds
# before it is named here is shown under its id.
FAMILIES = {
    "climate": ("Climate resilience",
                ("What projects commit to so that digital infrastructure withstands climate and disaster risk and "
                 "uses less energy: backup power, early warning, disaster recovery, climate-informed siting, "
                 "renewable energy and more."),
                "Climate resilience commitments"),
    "cloud_data": ("Cloud, datacenters and data",
                   ("What projects commit to on hosting and data: datacenters, cloud strategy, migration and "
                    "procurement, government cloud, and how data is classified, governed, hosted and shared."),
                   "Cloud, datacenter and data commitments"),
    "solutions": ("Digital access solutions",
                  ("What projects commit to on getting people and institutions online: rural connectivity, "
                   "including schools and health facilities; energy for digital infrastructure and digital tools "
                   "for energy services; and affordable devices."),
                  "Digital access commitments"),
}
HOME = "Home"
PLACE = "Country or region"
LENSES = {"country": PLACE, "project": "Project", "asset": "Digital asset", "measure": "Measure"}
LENS_COLUMN = {"country": "place", "project": "project_id", "asset": "asset_name", "measure": "measure_name"}
# The cohort's sets, then its sector lists, are lists.cohorts(); the words each is read in are the reader's (lists.COHORT_NAMES, label).
UNITS = {"commitments": "Count: commitments", "projects": "Count: projects"}
# A commitment is made for investment (a digital asset the project finances) or for policy.
INSTRUMENTS = {"": "All commitments", "investment": "Investment only", "policy": "Policy only"}
NO_FAMILY = "(no family)"
# The reader's two strengths of a package link, in its own words (wbg_portfolio.reader, packages_detail).
LINK_TIPS = {"strong": "The package, asked on its own, is about this measure.",
             "asset": "The package and a sentence of the commitment concern the same digital asset. "
                      "It does not say the package delivers the commitment."}
LINK_WORDS = {k: (word, LINK_TIPS.get(k, "")) for k, word in lists.LINK_WORDS.items()}
# One colour per stage, wherever a stage is shown.
STAGE_COLOR = {"Completed": "#1f8a70", "Under way": "#2458b3", "Coming up": "#c77d00",
               lists.DROPPED: "#6b7280", "No package linked": "#9aa1ac"}
STAGE_STYLE = {s: f"color:{c}" for s, c in STAGE_COLOR.items()}
SENTENCES_SHOWN = 3     # per project in the side panel before "show more"; all a project brings when it lists more than OPEN_UP_TO
SENTENCES_MAX = 40      # per project, opened
OPEN_UP_TO = 4          # a side panel of this many projects or fewer shows them all open
PANEL_PROJECTS = 50     # projects a side panel lists, most commitments first; the download has every one
COMING_ROWS = 40        # packages the Overview's coming-up list shows
# How far above its threshold a sentence's probability is, shown as one to
# three bars and never as a number: at or above these, three bars and two.
STRENGTH = ((0.95, 3, "Well above the threshold"), (0.88, 2, "Above the threshold"), (0.0, 1, "Near the threshold"))
DOC_KIND = {"pad": "Appraisal document", "additional_financing": "Additional financing paper",
            "restructuring": "Restructuring paper", "project_paper_other": "Project paper"}


def short_asset(a):
    if a == lists.NO_ASSET:
        return "No asset named"
    for long, s in ((" and international connectivity", ""), (" and emergency communication systems", ""),
                    (" and terrestrial wireless networks", " and wireless"), (" and sensor networks", " and sensors"),
                    (" infrastructure", ""), (" systems and applications", " systems")):
        a = a.replace(long, s)
    return a


# The World Bank's own codes for its regions (the data says the region's name; the hover gives name and code).
REGION_SHORT = {"Eastern and Southern Africa": "AFE", "Western and Central Africa": "AFW",
                "East Asia and Pacific": "EAP", "Europe and Central Asia": "ECA",
                "Latin America and Caribbean": "LAC", "South Asia": "SAR",
                "Middle East, North Africa, Afghanistan, and Pakistan": "MENAAP",
                "Middle East and North Africa": "MENAAP"}


def short_region(r):
    return REGION_SHORT.get(r, r)


def region_tip(r):
    """A region's name, with its code, for a hover: 'Eastern and Southern Africa (AFE)'."""
    return f"{r} ({REGION_SHORT[r]})" if r in REGION_SHORT else r


def short_type(t):
    return "No type" if t == lists.NO_TYPE else t.removeprefix("OTH. ")


def plural(n, word):
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def places(n):
    return f"{n:,} {'country or region' if n == 1 else 'countries or regions'}"


def money(usd):
    """One way of writing an amount: US$1.2 million, or US$340,000 under a million."""
    if usd is None or pd.isna(usd):
        return "no estimate"
    return f"US${usd / 1e6:,.1f} million" if abs(usd) >= 1e6 else f"US${usd:,.0f}"


def strength(p):
    """Three small bars for how far above the threshold a sentence sits."""
    if p is None or pd.isna(p):
        return None
    level, label = next((lv, lb) for at, lv, lb in STRENGTH if p >= at)
    bars = [cui.span(style=f"display:inline-block;width:4px;height:{6 + 3 * i}px;margin-right:2px;border-radius:1px;"
                           f"background:{'#2458b3' if i < level else '#d9dde3'}") for i in range(3)]
    return cui.span(*bars, title=label, style="display:inline-flex;align-items:flex-end;margin-right:8px",
                    **{"aria-label": label})


def source(kind, date):
    """'Appraisal document, 12 Mar 2024' for the document a sentence is in."""
    name = DOC_KIND.get(kind, "Project document")
    return f"{name}, {fdate(date)} · " if date is not None and pd.notna(date) else f"{name} · "


def fdate(d):
    """One way of writing a date: 12 Mar 2024."""
    return f"{pd.Timestamp(d):%d %b %Y}"


def share_text(n, of, *, base=True):
    """'37 of 68 (54%)', or just the number when there is no base. base=False leaves the base out
    ('37 (54%)') for a chart that says it once (base_line)."""
    if of is None or pd.isna(of) or not of:
        return f"{int(n):,}"
    return f"{int(n):,} of {int(of):,} ({n / of:.0%})" if base else f"{int(n):,} ({n / of:.0%})"


def base_line(of, what):
    """The line a chart whose bars or cells all share a base says once: 'Projects, of 68 digital projects read'."""
    return f"Projects, of {int(of):,} {what}"


def of_which(df):
    """'of which 12 investment, 10 policy': the split of a frame's commitments (callers add the brackets they need)."""
    inv = int((df["instrument"] == "investment").sum())
    return f"of which {inv:,} investment, {len(df) - inv:,} policy"


def family_name(f):
    if f == NO_FAMILY:
        return "Other measures"
    return FAMILIES[f][0] if f in FAMILIES else str(f).replace("_", " ").capitalize()


def family_rows(df, f):
    """The rows of df whose measure belongs to family f (all of them when f is None). A measure's family may
    read "a|b": it is under both, so this is membership, never equality."""
    if not f:
        return df
    have = df["family"].fillna("").astype(str)
    return df[have == ""] if f == NO_FAMILY else df[have.map(lambda v: f in v.split("|"))]


def split_marks(inv, pol):
    """'60 investment 26 policy' as two small marks."""
    return cui.span(cui.span(f"{inv:,} investment", class_="ip ip-inv"), cui.span(f"{pol:,} policy", class_="ip ip-pol"),
                    class_="wbg-split")
