"""The run sheet: the pipeline's stages in order, one line each.

    ./wbg_portfolio run [--from S] [--to S] [--only S]

A run goes from fetch to publish, or any stretch of it; `defects` runs only when named. paid: the
stage can call a model that is paid for (the embedding model included), so a run of it needs
--max-spend. Each stage's body is in stages.py, the run that walks them in run.py. The corpus stages
(fetch, prepare) skip what is up to date by fingerprint (src/wbg_portfolio/prepare/state.py). The
model stages share one process, one Postgres connection and one reading of the corpus, and ask only
what the answer store lacks (src/wbg_portfolio/decide/ask.py). A failed stage stops the run; a run
again resumes from the store. docs/method/running.md says what each stage reads, writes and costs."""
from collections import namedtuple

from wbg_portfolio import stages
from wbg_portfolio.run import Run, walk

# named_only: left out unless --to or --only names it (or --from, when nothing is after it).
# estimates: a dry run prices it; fetch, prepare and defects call no model, so there is nothing to
# price, and a dry run writes nothing.
Stage = namedtuple("Stage", "name run paid named_only estimates", defaults=(False, True))
STAGES = (
    Stage("fetch",    stages.fetch,    paid=False, estimates=False),
    Stage("prepare",  stages.prepare,  paid=False, estimates=False),
    Stage("embed",    stages.embed,    paid=True),
    Stage("search",   stages.search,   paid=True),
    Stage("classify", stages.classify, paid=True),
    Stage("measure",  stages.measure,  paid=True),
    Stage("link",     stages.link,     paid=True),
    Stage("publish",  stages.publish,  paid=False),
    Stage("defects",  stages.defects,  paid=False, named_only=True, estimates=False),
)
NAMES = tuple(s.name for s in STAGES)
NOT_ESTIMATED = tuple(s.name for s in STAGES if not s.estimates)
# The stretch a new measure touches: its phrases are searched, then its questions asked up to the measure.
ADD_FROM, ADD_TO = "search", "measure"


def stages_between(start=None, stop=None, only=None):
    """The names of the stages a run walks: one, or from start to stop. With no stop it is the last
    stage that runs by default (publish), or start itself when start is a stage that runs only when named."""
    if only:
        return [only]
    i = NAMES.index(start) if start else 0
    j = NAMES.index(stop) if stop else max(n for n, s in enumerate(STAGES) if not s.named_only)
    if stop is None and start and STAGES[i].named_only:
        j = i
    if j < i:
        raise SystemExit(f"run: --to {stop} comes before --from {start}")
    return list(NAMES[i:j + 1])


def run(args, data, selected, projects):
    """The pipeline, or any stretch of it. selected() gives the cohort projects the fetch and
    prepare stages cover; projects is the ids a run over named projects is cut to, else None.
    The connection is closed however the run ends."""
    names = stages_between(args.from_stage, args.to_stage, args.only)
    if args.dry_run:
        names = [n for n in names if n not in NOT_ESTIMATED]
        if not names:
            raise SystemExit(f"run: --dry-run estimates what models would cost, and {' and '.join(NOT_ESTIMATED)} "
                             f"call none; there is nothing to estimate. Run it without --dry-run.")
    this = Run(args, data, selected, projects)
    try:
        return walk(this, [s for s in STAGES if s.name in names])
    finally:
        this.close()


def add_measures(args, data, selected, projects):
    """./wbg_portfolio add: the new measures' search, first pass and later questions."""
    args.from_stage, args.to_stage, args.only = ADD_FROM, ADD_TO, None
    args.measures, args.update, args.refresh_projects = args.label_set, False, False
    return run(args, data, selected, projects)
