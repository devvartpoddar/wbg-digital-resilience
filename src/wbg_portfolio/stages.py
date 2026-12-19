"""The stages' bodies, one function per stage of the run sheet (pipeline.py). Each takes the run
(run.py, Run) and returns whether it finished."""
import os

from wbg_portfolio import stage_processes
from wbg_portfolio.corpus_update import bring_up_to_date
from wbg_portfolio.decide import funnel, second_look
from wbg_portfolio.decide import links
from wbg_portfolio.decide import types
from wbg_portfolio.decide import questions as Q
from wbg_portfolio.publish import tables


def fetch(this):
    """What the selected projects lack, from the Bank's interfaces; then what that changes."""
    bring_up_to_date(this.selected(), update=this.args.update, data=this.data, fetch=True,
                     refresh_projects=this.args.refresh_projects)
    return True


def prepare(this):
    """The cleaned tables, rebuilt where their code or inputs changed; nothing is fetched."""
    bring_up_to_date(this.selected(), data=this.data, fetch=False)
    return True


def embed(this):
    stage_processes.run_file("search/embed.py", *this.dry_flag, "--context", "none", data=this.data)
    return True


def search(this):
    """Every label set's phrases against the vectors, the sets side by side."""
    return not stage_processes.run_parallel(this.args.jobs, [Q.ASSETS, *this.sets],
                                            lambda name: [["search/score.py", name, *this.dry_flag]],
                                            this.data)


def classify(this):
    """The asset map's first pass."""
    this.open_store(asks=True)
    return this.did(funnel.run(this.conn, this.data, Q.ASSETS, corpus=this.corpus, **this.kw))


def measure(this):
    """Every first pass, then the digital question (a sentence the first pass is unsure of or sure
    of, for any measure), then the measures' second looks only for sentences that may be digital,
    then the policy flag and the assets' second look and kinds (committed and digital sentences).
    The types need none of them, so they come after. Each step runs for every set before the
    next step starts, and a step that failed stops the stage there."""
    this.open_store(asks=True)
    c, data, corpus, sets, kw = this.conn, this.data, this.corpus, this.sets, this.kw
    ok = all([this.did(funnel.run(c, data, name, corpus=corpus, **kw)) for name in sets])
    ok = ok and this.did(second_look.digital(c, data, corpus, sets, every=this.every, **kw))
    ok = ok and all([this.did(second_look.measure_second(c, data, corpus, name, **kw)) for name in sets])
    ok = ok and all([this.did(step(c, data, corpus, sets, every=this.every, **kw))
                     for step in (second_look.policy, second_look.asset_second, second_look.asset_subtype)])
    return ok and all([_types(this, name) for name in sets])


def _types(this, name):
    """A measure's types: proposed where the written ones leave a gap, asked, then placed."""
    c, data, corpus = this.conn, this.data, this.corpus
    types.propose(c, data, corpus, name, api_key=this.key, dry_run=this.dry, projects=this.projects)
    return (this.did(types.types(c, data, corpus, name, **this.kw))
            and this.did(types.place_types(c, data, corpus, name, **this.kw)))


def link(this):
    """Which asset each package has, its second look and type, and its fit to the measures."""
    this.open_store(asks=True)
    c, data, corpus = this.conn, this.data, this.corpus
    if not this.did(links.package_assets(c, data, corpus, **this.kw)):
        return False
    return all([this.did(second_look.package_asset_second(c, data, corpus, **this.kw)),
                this.did(second_look.package_asset_subtype(c, data, corpus, **this.kw)),
                this.did(links.package_measure(c, data, corpus, this.every, **this.kw))])


def publish(this):
    """Every decision table from the scores as the control panel reads them now, then the views."""
    this.open_store()
    if this.dry:
        return True
    # An environment switch, not a tuned value: it says the database is a scratch one, set per run.
    if this.projects and os.environ.get("WBG_PUBLISH_SCOPED") != "1":
        print("  postgres: not written: a run over named projects would replace the "
              "cohort's rows (set WBG_PUBLISH_SCOPED=1 for a scratch database)")
    else:
        tables.publish(this.conn, this.data, corpus=this.corpus)
    return True




def defects(this):
    count_defects(this.data)
    return True


def count_defects(data):
    """The known defects in the cleaned text and the procurement tables (./wbg_portfolio defects
    too); the report is in data/reports/, so only its last lines are shown."""
    stage_processes.run_file("prepare/defects.py", data=data, tail=2)
