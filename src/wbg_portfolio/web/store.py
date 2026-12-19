"""The reads the pages keep. The reads of the published data change only at a publish (wbg.data_as_of) and
when the day turns (a package's status and next date), so each is kept until the next of either: the
keys carry the publish and day they were read at (DATA_KEY, lists.publish_stamp), a new one drops
the old keys, and keep_warm reads them all in a background thread at the start and after each
change. Every read is the one its view makes. One set of reads for every visitor: nothing here is a
visitor's own. A read that fails shows the visitor one plain sentence (READ_FAILED); the cause goes to the log."""
import sys, threading, time

from shiny.types import SafeException

import kit

from wbg_portfolio.reader import about as reader_about, lists, strength as reader_strength
from wbg_portfolio.web import about, display


DATA_KEY = ("wbg", "publish")
READ_FAILED = "The data could not be read just now. Please reload the page in a minute."


def stored(key, fn):
    """A read of the published data, kept until the next publish (see keep_warm). A failure is logged and
    shown as READ_FAILED, not as the database's own text."""
    try:
        return kit.cached(("wbg", kit.peek(DATA_KEY), *key), fn, seconds=None)
    except SafeException:
        raise
    except Exception as e:  # noqa: BLE001 — whatever failed, the visitor reads one plain sentence
        print(f"wbg read {key[0]}: {e!r}", file=sys.stderr, flush=True)
        raise SafeException(READ_FAILED) from None


def cohort_rows():
    return stored(("cohorts",), lambda: lists.cohorts(kit.query_df))


def measure_rows():
    return stored(("measures",), lambda: lists.measures(kit.query_df))


def type_rows():
    return stored(("types",), lambda: lists.measure_types(kit.query_df))


def asset_rows():
    return stored(("assets",), lambda: lists.assets(kit.query_df))


def about_counts():
    return stored(("about",), lambda: reader_about.about(kit.query_df))


def strength_levels():
    """The strength marker's levels, from the published thresholds (reader strength.strength_levels)."""
    return reader_strength.strength_levels(about_counts()["floors"])


def about_html():
    """The About page; a failed read or build costs that page, not the app."""
    try:
        counts = about_counts()
    except SafeException:
        return f"<p class='text-secondary'>The About page's counts could not be read. {READ_FAILED}</p>"
    try:
        return stored(("about_html",), lambda: about.page(counts))
    except SafeException:
        return "<p class='text-secondary'>The About page could not be written from the published counts.</p>"


# One read per cohort, not one read narrowed in memory: a sector list is chosen by the reader's one cohort
# test (lists.sql), which a frame of commitments cannot repeat; the cohorts are few and each read is kept.
def commitments_of(cohort):
    return stored(("commitments", cohort), lambda: lists.commitments(kit.query_df, cohort))


def families_of(cohort):
    return stored(("families", cohort), lambda: lists.families(kit.query_df, cohort))


def projects_of(cohort):
    return stored(("projects", cohort), lambda: lists.projects(kit.query_df, cohort))


def packages_of(f, i):
    """Every linked package of family f and instrument i (None for both), whatever the cohort: one read a
    publish for each, which package_frame narrows. The instrument stays in the read because it decides which
    links are in view (a package's strength and measures are those of the links of that instrument)."""
    extra = {"instrument": i} if i else {}
    return stored(("packages", f, i), lambda: lists.package_dates(lists.packages_detail(kit.query_df, f, **extra)))


def sentences_of(ids):
    """The sentences of the commitments ids, strongest first (lists.sentences): every commitment's is read once a
    publish and narrowed here, so a large drill costs no query."""
    every = stored(("sentences",), lambda: lists.sentences(kit.query_df))
    return every[every["commitment_id"].isin(set(ids))]


def evidence_of(ids):
    """The strongest sentence of each commitment in ids (the evidence a row shows), from sentences_of."""
    return sentences_of(ids).drop_duplicates("commitment_id")


def warm():
    """Read what every view reads, for every cohort and the family each one shows (one family, or none when the
    store has one), so the first visitor after a start or a publish finds the reads kept."""
    def step(name, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001 — one read failing must not hold up the rest
            print(f"wbg warm: {name}: {e!r}", file=sys.stderr, flush=True)

    step("cohorts", cohort_rows)
    for name, fn in (("measures", measure_rows), ("types", type_rows), ("assets", asset_rows),
                     ("about", about_counts)):
        step(name, fn)
    cohorts = [None, *cohort_rows()["value"].tolist()]
    for c in cohorts:
        step(f"commitments {c}", lambda c=c: commitments_of(c))
        step(f"projects {c}", lambda c=c: projects_of(c))
        step(f"families {c}", lambda c=c: families_of(c))
    step("sentences", lambda: sentences_of([]))
    found = list(dict.fromkeys(families_of(None)["family"].dropna().tolist()))
    for f in (found if len(found) > 1 else [None]):
        for i in (None, lists.INVESTMENT, lists.POLICY):
            step(f"packages {f} {i}", lambda f=f, i=i: packages_of(f, i))
    print("wbg warm: done", flush=True)


def keep_warm():
    """The one background thread per process: warm, then look at lists.publish_stamp every few minutes and warm
    again when a new publish has landed or the day has turned (the old keys are dropped first)."""
    while True:
        try:
            stamp = lists.publish_stamp(kit.query_df)
            if stamp is not None and stamp != kit.peek(DATA_KEY):
                old = kit.peek(DATA_KEY)
                kit.put(DATA_KEY, stamp)
                kit.forget(("wbg", old))
                warm()
        except Exception as e:  # noqa: BLE001 — a failed look waits for the next one
            print(f"wbg warm: {e!r}", file=sys.stderr, flush=True)
        time.sleep(display.DATA_CHECK_SECONDS)


def start_warming():
    """Starts keep_warm once per process: kit.cached keeps the thread it returns."""
    return threading.Thread(target=keep_warm, name="wbg-warm", daemon=True).start()
