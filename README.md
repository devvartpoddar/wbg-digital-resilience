# WBG Portfolio Review

Reads World Bank appraisal documents for what each project commits to for the digital assets it finances (climate resilience, cloud and data, digital access), and links that to upcoming procurement. Repository `devvartpoddar/wbg-portfolio`; the package and the command are `wbg_portfolio`.

```
./run.sh --max-spend 25                    # everything: fetch what is new, rebuild what changed, publish; at most US$25
./run.sh --update --max-spend 25           # the same, fetching every project again first

./wbg_portfolio run --to prepare --project P171528   # one project's documents and tables
./wbg_portfolio run --from classify --max-spend 5    # the asset map, the measures, the links, the publish; stop at US$5
./wbg_portfolio run --from search --measures cra --max-spend 1   # a changed measure, from its search to Postgres
./wbg_portfolio run --dry-run --from classify        # estimates only; nothing asked, nothing written
./wbg_portfolio add cra --max-spend 1                # a new measure: its search, first pass and later questions
                                                     # (search to measure; then run link and publish for its
                                                     # links and its place on the dashboards; analysis/README.md)
./wbg_portfolio publish                              # every decision read again from the scores, then the views

./wbg_portfolio try e_waste --expand "e-waste" --max-spend 0.50   # a scratch measure, never in the commitments
./wbg_portfolio check sample --seed 1                # the evaluation: draw a sample from what is published (data/samples/s1/)
./wbg_portfolio check grade  --seed 1 --max-spend 4  # three grader models grade every item
./wbg_portfolio check tune   --seed 1                # tune the band rule on one part, report precision and recall on the other (asks no model)
                                                     # docs/method/evaluation.md; the grades are the models', not a person's

# the older person-graded path, kept because it fits the skip gates (docs/method/decisions.md)
./wbg_portfolio check draw --seed 3                  # grading tasks for a person or an agent (data/review/tasks_s3.jsonl)
./wbg_portfolio check fill --seed 3 --file fills_s3.jsonl --grader <who>   # read the grades into the store
./wbg_portfolio check evaluate                       # precision and recall of every decision from those grades; fits the skip gates
./wbg_portfolio check import                         # once: the grades of the old file sheets into the store

./wbg_portfolio list    --region "South Asia"        # which cohort projects a selection covers
./wbg_portfolio summary --country KE                 # where each selected project stands
./wbg_portfolio status                               # one screen: release, what the store holds, spend
./wbg_portfolio defects                              # known defects counted in the text and the tables (data/reports/)
python -m pytest                                     # tests (not on the box; every pull request runs them with Postgres)
```

`./wbg_portfolio` finds the box's Python (`/opt/yggdrasil/venvs/work/bin/python`; `WBG_PY` overrides it). Every threshold is a line of `inputs/config/control_panel.csv`; no command-line option overrides one.

Selections filter the cohort (`inputs/config/cohort.csv`): `--set` (`digital`, `digital_contributor` or `sectoral`), `--project`, `--country`, `--region` (part of the name is enough), `--fy` (2024, FY24 or FY2024), `--practice` and `--unit`, each repeatable or comma-separated, combined with "and".

Two stores of record: files under the main checkout's `data/` (what was fetched, parsed and embedded; never committed, laid out as `src/wbg_portfolio/shared/paths.py` describes) and Postgres schema `wbg_store` (every model answer, grade, fit and payment). Everything else is derived: a `scores` table and the decision tables and views in schema `wbg`, which the Shiny app reads (`docs/method/postgres.md`, `docs/method/dashboards.md`).

The repository is two things. `src/wbg_portfolio/` is the pipeline (a Python package, `pyproject.toml`), the functions the app reads through (`reader/`) and the Shiny app itself (`web/`, mounted by `devvartpoddar/applications` as `apps/wbg`; `docs/method/dashboards.md`); it takes any label set by name and holds no measure's definition, and `CODEMAP.md` says which folder does which job. `inputs/` and `analysis/` are what is searched for: `inputs/taxonomy/` the assets (changed rarely), `analysis/labels/` the measures and any set being tried (changed freely), `analysis/sql/` questions over Postgres. `analysis/README.md` says what goes where.

## On the box

From the main checkout on the box (`AGENTS.md`, "Where it runs"), the order in `docs/method/running.md` ("Clean run on the box"). The key lives in `.secrets/wbg-openrouter-key`, readable only by the account that runs the pipeline:

```
sudo mkdir -p .secrets && sudo chown svc-hermes .secrets && sudo chmod 700 .secrets
sudo install -m 600 -o svc-hermes /dev/stdin .secrets/wbg-openrouter-key    # paste the key, then Ctrl-D
```

An interrupted run restarts where it stopped: run the same command again. Reports go to the notes vault (AGENTS.md rule 8).

Start with `AGENTS.md`, then `docs/methodology.md`: an index to `docs/method/`, one file per stage.
