# Running the pipeline

Part of the method (`docs/methodology.md` is the index). Measured results and trials: `docs/method/history.md`.

## 0. Running it

```
./wbg_portfolio run --max-spend 25                   # fetch > prepare > embed > search > classify > measure > link > publish
./wbg_portfolio run --from search --measures cra --max-spend 1     # a changed measure, from its search to Postgres
./wbg_portfolio run --only measure --measures a b c --max-spend 3  # three measures through the funnel, together
./wbg_portfolio run --from classify --max-spend 10      # the asset definitions changed: the map and everything after it
./wbg_portfolio run --to prepare --project P180495   # (no model: no cap needed) one project's documents and tables
./wbg_portfolio run --from classify --max-spend 5    # stop before any request that would pass US$5
./wbg_portfolio run --dry-run --from classify        # estimates only; nothing asked, nothing written
./wbg_portfolio add cra --max-spend 1                # the same as run --from search --to measure --measures cra --max-spend 1
./wbg_portfolio publish                              # every decision read again from the scores, then the views
```

Every command and option of `./wbg_portfolio` (`./wbg_portfolio <command> --help` prints them):

| Command | What it does | Options |
|---|---|---|
| `run` | the stages of the run sheet, or any stretch of them | `--from`, `--to`, `--only` (a stage name); `--measures a b` (one or more sets; an empty `--measures` is refused); `--jobs`, `--workers`; `--update` (fetch the selected projects again); `--refresh-projects` (fetch every project record again); `--dry-run`; `--max-spend`; `--fresh-store`; the selection filters |
| `add <set>...` | new measures: `run --from search --to measure` for those sets | `--jobs`, `--workers`, `--dry-run`, `--max-spend`, `--fresh-store`, the selection filters |
| `prepare` | the command fetches what the selected projects lack and then rebuilds the cleaned tables whose code or inputs changed: the run sheet's `fetch` stage followed by its `prepare` stage (`run --to prepare`). The `prepare` stage alone fetches nothing. No model is asked, so no cap is needed | `--update`, the selection filters |
| `publish` | every decision read again from the scores, then the views | none |
| `try <slug>` | a scratch measure | `--expand`, `--name`, `--definition`, `--phrase`, `--pattern`, `--note`, `--list`, `--workers`, `--dry-run`, `--max-spend`, `--fresh-store`, the selection filters |
| `check <what>` | the grading cycle: `draw`, `fill`, `evaluate`, `spotcheck`, `import`, `sample`, `grade`, `tune` | `--seed`, `--design`, `--file`, `--grader`, `--out`, `--grid`, `--graders` (three models), `--max-spend`, `--fresh-store`, `--workers`, `--export-for-person`, `--read-person`, `--setting`, `--replace-partly-graded`, `--dry-run` |
| `list`, `summary` | the cohort projects a selection covers; where each stands | the selection filters |
| `status`, `release`, `defects` | the one-screen brief; record a release; count known defects | none |
| `sensitivity` | how much the cleaned text depends on its settings | `--docs` |

The selection filters are `--project`, `--set`, `--country`, `--region`, `--fy`, `--practice` and `--unit`; `--data` (before the command) names another data folder. `run --from defects` runs `defects` alone, and `run --dry-run` of `fetch`, `prepare` or `defects` alone is refused: they ask no model, so there is nothing to estimate, and a dry run writes nothing.

| Stage | What it does | Reads | Writes |
|---|---|---|---|
| fetch | the appraisal documents, procurement records and project records the selected projects lack | the Bank's interfaces | `data/raw/` |
| prepare | read the PDFs, clean, sentences, components, procurement tables (the plan PDFs in `data/raw/plan_pdf/` fill blank components and amounts); load the corpus tables and cut a release when they changed | `data/raw/` | `data/appraisal/`, `data/procurement/`, Postgres corpus tables |
| embed | the sentence vectors, only what the cache lacks | `data/appraisal/` | `data/embeddings/` |
| search | every label set's phrases against the vectors (cosines) | `data/embeddings/`, the label files | `data/search/<set>-<version>/` |
| classify | the asset map, first pass: the funnel over the four assets (section 5b) | the search run, the store | `wbg.scores` (kind asset) |
| measure | every measure through the funnel; then the digital question for every sentence in the asked band of any measure; then each measure's second look for every first score of `band.ask_low` or more (decision model with the paragraph, chat model grade) for the sentences with a digital score (P(2)+P(3)) of `digital.ask_low` or more; then the policy flag, and for the kept ones the assets' second look and then the type of every asset that counts; then the measure types and the type loop for the sentences no type reaches (they need none of those) (5b, 5c, 5d, 5g) | the search runs, the store, `wbg.scores` | `wbg.scores` (kinds measure, measure_ctx, measure_second, digital, policy, asset_second, asset_subtype, type) |
| link | which asset each package has (first pass, then the chat model's second look on the band), the type of each asset it has, and each package's fit to its likeliest measures of its project, the strong link (5e) | `data/procurement/packages.csv`, `wbg.scores` | `wbg.scores` (kinds package_asset, package_asset_second, package_asset_subtype, package_measure) |
| publish | every decision table from the scores as the control panel reads them now, the link levels and the commitments (the commitment rule, no model call), then the views (5g) | `wbg.scores`, the panel, the fits | schema `wbg` |
| defects | known defects counted in the cleaned text and the procurement tables, only with `--to defects` or `--only defects` | | `data/reports/defects*.txt` |

The model stages run in one process, with one Postgres connection and one reading of the corpus. Each asks only what the store lacks and stops on a failed request; the next run resumes. **Spend.** A run that includes a stage that can call a paid model (`embed`, `search`, `classify`, `measure`, `link`; and `try`) does not start without `--max-spend X` (or `--dry-run`); the message says so. Every paid path refuses with no cap, whoever calls it: a step started any other way (a script, a test) stops with a message that names the missing cap (`spend.require_window`). `--max-spend X` caps what the whole run may spend: the ledger (`wbg_store.spend`) is read before each step, which stops when its estimate would pass what is left; before each request, which stops when what is spent, what the requests in flight may cost and its own estimate would pass the cap; and after each request. A request the transport tries again (a timeout, a busy reply) is held again before each further try (`http.request`, `before_retry`), because a try whose reply was lost may have been charged. Each step's ledger row is written at its first request and brought up to date at every request, so a kill loses at most the request in flight from the ledger. The cap counts from the moment the command first started: a run that stops before it ends (a kill, a failed request, the cap) and is started again with the same command (same stages, measures and projects; the cap may differ) counts what the earlier starts spent, and the run prints `spend cap US$X, counted from <time>` with a note when it is such a restart. The window is recorded in `data/reports/spend_windows.json` and closes when the command ends without error. A file that cannot be read, or that is not an object of windows, is an error that names it (read as empty, a restarted run would forget what the interrupted one spent); mend it, or delete it to count every cap from now. It counts everything in the ledger since that time, other commands' spend included, so a window left open by a run that was never finished can only stop a run early, never let it spend more. The embedding of sentences, of new search phrases and of new package descriptions (stage `link:embed`) is counted and capped like the questions. When the cap is reached, the requests already in flight finish, are stored, and their cost still reaches the ledger. A chat step's estimate, which the cap checks before the step starts, is the ledger's measured cost per request of that step (or, when the step has no record yet, of the chat model over every step), once there are 20 paid requests to average; only with neither is it the upper bound (every reply priced at `second.max_tokens`). The step's estimate line says which it used (`estimate measured: ...` or `estimate upper bound`). `--dry-run` skips fetch and prepare and prints each model stage's estimate (stored answers, requests to make, about how much) without writing anything.

**The measure stage's second looks.** They honour `--project` (only those projects' sentences are asked and only their rows replaced), `--dry-run` (an estimate line per step: `digital`, `second:<set>:context`, `second:<set>:chat`, `policy`, `asset_second`, `asset_subtype`; each says how many answers are stored and how many requests it would make, which is what a changed question re-asks) and `--max-spend`, and ask nothing the store holds; a pair whose second look failed or could not be read waits (not committed) and the run says how many. The pairs asked are those whose first-pass score is `band.ask_low` or more (`docs/method/decisions.md`, "What is asked and what decides"); the digital question is asked first, and the second looks only for sentences with a digital score (P(2)+P(3)) of `digital.ask_low` or more, so a step's count is an upper bound until the first run has shown how many are not digital. How many pairs and sentences each step holds, and what it costs, is not written here, because a publish overtakes it: the dry run prints the stored answers, the requests and the estimate for the store as it stands; the cost per request of each step is the ledger's (`wbg_store.spend`, by `stage` and `model`), which is also what a chat step's estimate uses; dated measurements are in `docs/method/history.md`. `./wbg_portfolio status` shows the rows of each new kind.

**The link stage.** `link` honours `--project`, `--dry-run` and `--max-spend` the same way and prints an estimate line per step (`link:assets`, `package_asset_second`, `package_asset_subtype`, `package_measure:<set>`). A dry run estimates what the stored scores before it make askable: on an empty store the later steps show zero, because nothing is kept yet. A dry run also prices the package descriptions it has not embedded yet as zero vectors and names them, so an estimate can be read before the embedding has run; a real run with no key to ask with still stops when one is missing. A chat step's estimate is its measured cost per request where the ledger has one, else an upper bound that prices every reply at its token cap (`second.max_tokens`) and reads well above what a run costs; the line says which. The commitments are made at publish from the kept sentences and cost nothing. A reply the chat model gives that is not the JSON asked for is stored as a failure, counted and asked again at the next run; it is never read as a yes.

**Isolation.** `WBG_SCHEMA=wbg_v2 WBG_STORE=wbg_store ./wbg_portfolio run ...` writes scores, decision tables and views into `wbg_v2` and reuses every stored answer (the store is additive and keyed on model, exact state and exact question); `WBG_DATA` points at a copy of `data/`. `$WBG_STORE` defaults to `<schema>_store`.

**What a run cost.** The run prints one line per stage when it ends and appends it to `data/reports/run_stages.jsonl`, one line per run; a run that stops on a failed stage records what ran before it. `src/wbg_portfolio/publish/run_note.py` reads the last line, the spend ledger for that run's window (folded to the pipeline stages) and the evaluation's precision and recall per measure, and writes the note a person reads (AGENTS.md rule 8). The note carries numbers only; the reader adds the decisions.

**No option overrides a threshold.** Every gate, floor, depth and round setting, every model name and price, the provider's and the World Bank interfaces' addresses, every page size, time limit, retry count and pace are lines of `inputs/config/control_panel.csv` (section 5g), each naming the stages and the file that read it; a line the code needs and the sheet lacks stops the run with its name. The options that carry a number say how much to run or spend, not what a threshold is: `--max-spend`, `--workers` (default `ask.workers`), `--jobs` (default `search.jobs`), `--seed`, `--docs`. `check tune --setting NAME=VALUE` reports a setting's other value on the holdout set and writes nothing. A stage file started alone may take its own options (`--delay` of the fetch files, `docs/method/fetch.md`). The evaluation's settings are `evaluation.*` lines, but the sizes of its draws and the targets per cell are constants of `evaluate/draws.py` and `evaluate/regions.py` (`TARGETS`). A prepare stage's fingerprint covers the panel lines its code reads (`prepare/state.settings_read`), so a changed line runs the stage again as a changed line of its code would.

**Selecting projects.** Filters on the included rows of `inputs/config/cohort.csv`: `--project`; `--country` (code); `--region` (part of the name); `--fy` (approval fiscal year); `--practice` (Global Practice name or code, or part); `--unit` (managing unit or code, or part); `--set` (`digital`, `digital_contributor` or `sectoral`). Each takes several values; different filters combine with "and". A project outside the cohort is refused. A run over named projects writes scores for those units only and is not published (set `WBG_PUBLISH_SCOPED=1` for a scratch database). `./wbg_portfolio list` prints a selection, `./wbg_portfolio summary` where each project stands: from the cleaned tables, its documents, components, packages, notices and contracts, and its packages Coming up (the app's stage: Overdue, Planned or Tendered), how many of those are Overdue, how many are still ahead (Planned or Tendered with a next date) and the soonest next date. Where a package stands is worked out by the published views' own functions (`package_status_on()`, `package_stage()`, `is_still_ahead()`; `docs/method/dashboards.md`, "Package status"), so the summary needs the views published once and stops with a plain message where they are not.

**The cohort file is the scope.** `inputs/config/cohort.csv` is the scope for fetching and for every paid question: a sentence or a procurement package is asked about only when at least one of its projects is an `included = true` row (`corpus.Corpus.in_scope`, `links.load_packages`; a document shared by an included and a not included project stays in scope). A project marked not included is not asked about even when its documents are already parsed; its paragraphs and search units stay in the published corpus tables, which are text and not decisions, but it gets no question and no score row. Each paid stage prints how many sentences are in scope and how many are left out, and `./wbg_portfolio status` shows the count of included projects.

## Running a long stage unattended

A full run takes hours and is often run by an agent whose process can be stopped at any moment. It is built to be stopped and started again with the same command.

- **Run it as a service, with its output in a log file**, so it outlives the shell that started it, for example `systemd-run --user --unit wbg-run --working-directory=<checkout> ./wbg_portfolio run --from classify --max-spend 25` and `journalctl --user -u wbg-run -f`, or `nohup ./wbg_portfolio run ... > data/reports/run.log 2>&1 &` and `tail -f` on the log. Output is not buffered: the command and every stage it starts (`PYTHONUNBUFFERED`) write each line as it is printed.
- **Give the unit a memory ceiling** (`systemd-run --user -p MemoryMax=8G -p MemorySwapMax=0 ...`), so a fault in a stage can never push the machine into swap and stall the other services on it. Each PDF reader has its own ceiling as well (`prepare.reader_memory_gib`, read by `shared/long_steps.py`): a reader that needs more fails alone and its PDF is named and left out. Plan PDFs are read a page at a time and each page is released, because held whole in memory the longest plan would not fit.
- **Watch the lines.** Every long step prints `<step>: n of total` on its first item, then at least once a minute while items finish, and on its last (`shared/long_steps.py`, `Progress`): the fetches (plan PDFs, notices, awards; plan listings one line a project), the PDF reads of `clean`, the component tables, the plan PDF tables, the embedding requests and every model step (`<stage>: requests: n of total, k failed, US$...`). A step whose line has not moved for several minutes is stuck; one that prints is working. An item a step leaves out is named on its own line, with why, and counted at the end of the step with when it is tried again: a prepare stage that left items out runs again on the next run (`... skipped (tried again on the next run): ...`); a fetch that failed (a plan listing, a plan PDF, notices, awards) leaves its project not fully fetched, and the project is fetched again on the next day's run, or at once with `--update` (`... skipped (the project is fetched again on the next day's run, or now with --update): ...`).
- **Each heavy item has a time limit.** A PDF (appraisal document, component table pages, plan) is read in a child process that is stopped after `prepare.pdf_seconds_per_page` seconds a page, never less than `prepare.pdf_min_seconds` (`shared/long_steps.py`: `limited`, `pdf_seconds`): a PDF that never finishes, or brings its reader down, is named and left out, and the others go on. A stage that left items out ends with status 3: the run goes on with what it has and runs that stage again the next time (it then reads only those items). Every network request has a timeout and a bounded number of retries (`http.request`).
- **What a restart keeps.** **A first run finishes in one go.** A plan's PDF is downloaded only once the cleaned packages draw on that plan, so when procurement was fetched for projects in a run and the clean then ran, the plan PDFs are fetched and the procurement clean runs once more in the same run. The load into Postgres is marked as owed before it starts and cleared when it ends, so a load that failed or was stopped runs again on the next run even though every stage's files are up to date; a store that has never been searched gets an empty `search_paragraphs`, so the views build on the first load. Everything finished: every PDF read (`data/appraisal/cache/`, `components_cache.json`, `plan_pdf_rows.csv`, each written as soon as its item is read), every downloaded file, every vector (one file each), every answer (committed as it arrives) and its cost in the ledger, the funnel's feedback rounds (`wbg.funnel_rounds`, so a restart replays the same rounds from the store), and every file written whole or not at all (`files.write_atomic`: a kill mid-write leaves the old file). The stages before the one that stopped skip in seconds: a fetch only asks for projects not yet fetched (a project whose fetch failed, a plan PDF that could not be downloaded included, is tried again on the next day's run, or at once with `--update`, and is named each time), and each prepare stage runs only when its code or inputs changed (or when it left items out). Nothing paid for is asked again; the cap counts the earlier starts (above). A test kills `run --from classify --to publish` before each of its requests in turn and in the middle of the publish, starts it again, and checks that no request is repeated and that the published schema is the same as an uninterrupted run's (`tests/end_to_end/test_pipeline.py`).
- **What it does not keep.** A stage's work on the item in flight (one PDF, one request). A fetch stopped part way lists every project of that fetch again on the next start (the files already downloaded are not downloaded again). The publish is one transaction: stopped, it leaves the last publish in place and is done again whole.

## Running beside the live data

To try this code on the real corpus without touching `wbg` (the schema the dashboards read) or `data/`, run it into another schema, reading the stored answers of the live store. Nothing in `wbg`, `wbg_store`'s existing answers or `data/` changes: a test (`tests/end_to_end/test_pipeline.py`) publishes into one schema over another schema's store and checks that nothing in the first is created, dropped or written. The live schema `wbg` is untouched while the trial runs.

1. A copy of the data folder, because the corpus stages re-read components and rewrite files under it:

   ```
   cp -a data data-v2          # from the main checkout
   ```

2. The environment, in every shell that runs the pipeline for this trial:

   ```
   export WBG_SCHEMA=wbg_v2 WBG_STORE=wbg_store WBG_DATA=$PWD/data-v2
   ```

   `WBG_SCHEMA` is where scores, decision tables and views go; `WBG_STORE` is where answers are read from and added to (the record is additive: it only gains answers); `WBG_DATA` is the copy. `./wbg_portfolio status` then describes `wbg_v2`. The settings are the one file, `inputs/config/control_panel.csv`.
   With `types.gaps` on, the run also proposes types for sentences no listed type fits: for each measure the committed, digital sentences no listed type reaches go to the chat model once (`chat.generate`), which proposes "OTH." types. They are written to `data/types/<measure>_oth_types.csv` (the copy's `data-v2`), asked of those sentences and used as soon as they are stored, marked as proposed (their id and name start "OTH."; the question sends the name without it); no person approves them first. A person may move good ones into `analysis/labels/<measure>_types.csv` by pull request. This costs one generative call per measure, a few cents, counted by `--max-spend`; an answer already stored is not asked again.
3. Bring the copy up to date with the code, which asks no model for answers (new search phrases are embedded; that is a few cents): `./wbg_portfolio run --to search --max-spend 2`.

   **Before any paid run, read what the new component rules changed.** A lettered component read in a document that has only numbered ones moves every later sentence to another component, and the component is part of every sentence's question, so those sentences are asked again. After the re-parse, list the documents whose `component_number` values differ from the live `wbg.paragraphs`; zero documents is the expected answer for those that have only numbered components. It reads the copy's `appraisal/paragraphs.csv` and the live table, writes nothing and asks no model (run it with the box's Python, from the repository root):

   ```
   PYTHONPATH=src WBG_DATA=$PWD/data-v2 python - <<'PY'
   import csv, collections
   from wbg_portfolio.shared import db
   from wbg_portfolio.shared.paths import where, data_root
   conn = db.connect()
   live = {p: c or "" for p, c in conn.execute("SELECT paragraph_id, component_number FROM wbg.paragraphs")}
   changed = collections.defaultdict(list)
   with open(where(data_root(), "appraisal", "paragraphs.csv"), newline="", encoding="utf-8") as fh:
       for r in csv.DictReader(fh):
           if r["paragraph_id"] in live and live[r["paragraph_id"]] != (r["component_number"] or ""):
               changed[r["doc_id"]].append((live[r["paragraph_id"]], r["component_number"]))
   for doc, ch in sorted(changed.items(), key=lambda x: -len(x[1])):
       print(doc, len(ch), "paragraph(s); first:", ch[0][0] or "-", "->", ch[0][1] or "-")
   print(len(changed), "document(s) changed")
   PY
   ```

   Read the first rows against the document before going on. (`sentence_index.csv` and `components.csv` in the two data folders hold the same numbers if a file diff is easier.)
4. A single-project dry run, to see what each step would ask: `./wbg_portfolio run --from classify --dry-run --project <project id>`. It prints one estimate line per step. On a fresh `wbg_v2` the steps after the first show little, because they wait on the scores before them.
5. The same project for real, with a small cap: `./wbg_portfolio run --from classify --project <project id> --max-spend 0.50`. A run over named projects is not published (`WBG_PUBLISH_SCOPED=1` publishes it into `wbg_v2` for a look: it is a scratch schema, so that is safe here). Read the output, then `./wbg_portfolio status`. Also read the count of unreadable chat replies in the log; more than a few per hundred means the reasoning switch is not being honoured - stop and report.
6. The full dry run, to read the estimate: `./wbg_portfolio run --from classify --dry-run`. Stop and ask if it is more than expected (the second looks and the digital question for each committed sentence are the bulk, section above).
7. The full run: `./wbg_portfolio run --from classify --max-spend <the estimate, rounded up>`. If the cap stops it, run it again: it resumes from the store.

**Check the store first.** Every paid stage starts by printing the answer store it uses and how many answers it holds (per model), for example `store wbg_store (scores in wbg_v2): 412,000 answers (...)`. Setting `WBG_SCHEMA` without `WBG_STORE` makes the store `<schema>_store`, which is empty: every question would be asked and paid for again. A run with an empty store, under any pair other than the default `wbg` and `wbg_store`, therefore refuses to start (plain message, non-zero exit). Say `--fresh-store` only when a new, empty store is really meant.

**Comparing `wbg_v2` with `wbg`** (psql, database `work`; the first three are model readings and will differ, which is the point):

```sql
-- 1. committed sentences per measure
SELECT 'wbg' AS schema, label_set, count(*) FROM wbg.measure_findings WHERE is_committed GROUP BY label_set
UNION ALL
SELECT 'wbg_v2', label_set, count(*) FROM wbg_v2.measure_findings WHERE is_committed GROUP BY label_set
ORDER BY label_set, schema;
-- 2. commitments (the commitment rule, in both schemas) and projects with one
SELECT 'wbg' AS schema, count(*) AS commitments, count(DISTINCT project_id) AS projects FROM wbg.commitment_summary
UNION ALL SELECT 'wbg_v2', count(*), count(DISTINCT project_id) FROM wbg_v2.commitment_summary;
-- 3. packages linked, strong and by any link
SELECT 'wbg_v2 strong' AS source, count(DISTINCT package_id) FROM wbg_v2.commitment_package_links WHERE strength = 'strong'
UNION ALL SELECT 'wbg_v2 any link', count(DISTINCT package_id) FROM wbg_v2.commitment_package_links;
-- 4. the digital rule, the commitments by key and the chat model's asset second look
SELECT (SELECT count(*) FROM wbg_v2.commitments WHERE commitment_key = 'paragraph') AS paragraph_buckets,
       (SELECT count(*) FROM wbg_v2.not_digital_findings) AS rule_but_not_digital,
       (SELECT count(*) FROM wbg_v2.unit_assets WHERE asset_level = 'second_look') AS asset_rows_from_second_look;
```

Compare assets by count, not by id, when the two schemas' asset sets differ. Delete the trial with `DROP SCHEMA wbg_v2 CASCADE` (never `wbg_store`) and remove `data-v2` only after asking.

## What a change costs

Answers are the only thing that costs money. An answer is stored under the model, the exact state sent (the sentence with its lead-in, section and component; a package with its description and component) and the exact question (its wording and scale, not its id). A stage asks only the keys the store lacks, so changing anything that sits inside a state or a question asks again for every answer that held it. Settle the things below, in this order, before paying; the first rows cost the most to redo. What a row costs is read, not quoted: `./wbg_portfolio run --from classify --dry-run` (add `--project <id>` for one project) prints, for each step, its stored answers, the requests it would make and an estimate from the ledger's measured cost per request.

| What must be final before paying | What it re-asks |
|---|---|
| The parse: the document set, `data/appraisal/*.csv`, `data/text/*.txt` (section titles, component names and numbers, lead-ins, sentence and paragraph boundaries) and `data/procurement/packages.csv` (description, component, category) | Every sentence under anything that changed, in every stage; a changed sentence is also embedded again. Check a dry run against the store on exactly the data to be paid on. |
| The grade scale (`analysis/labels/scale.csv`, or a `<set>_scale.csv`) and the decision model version (`questions.MODEL`) | Every first pass (the assets and every measure) and every second look of the decision model |
| The chat model version (`second.model`) | Every chat second look, the policy flag, the asset second look and types, the package second look and the package asset types |
| The taxonomy scale (`inputs/taxonomy/assets_scale.csv`) or the digital flag definition (`inputs/taxonomy/flags.csv`, row `digital`) | The scale: every asset first pass, every package asset question and the digital question. The digital definition: the digital question for every sentence in the asked band, then the later questions of the sentences it newly lets in |
| An asset definition (`inputs/taxonomy/assets.csv`) or the shared rule (`questions.ASSET_RULE`) | That asset's (or every asset's) first pass, its package questions (first pass and second look), and the asset second look of every kept sentence; its search runs again (a few cents of embedding) |
| A measure definition or name (`analysis/labels/<id>.csv`) | That measure's first pass (and its feedback rounds), its second looks and its package-to-measure question; its search runs again |
| The paragraph note (`questions.CONTEXT_NOTE`) | Every question that carries the paragraph and uses it: the measure context look of every pair in the asked band, the digital question, the asset second look and the asset types (the policy question keeps its own note) |
| A measure type (name or definition) | That type for the measure's committed, digital sentences |
| `second.context_chars` | The questions that carry the paragraph, for the paragraphs longer than it only (the window is centred on the sentence) |
| `ask.context` | Every sentence-level question (it changes the state every one of them sends, the first pass included): the whole asset map and every measure |
| A threshold inside the asked range (`band.low`, `band.context`, `band.second_grade`, `digital.floor` down to `digital.ask_low`, `link.asset_yes`, `link.asset_band_low`, `link.strong_yes`, `asset.floor`, `floor.types`, `types.multiple`, `posterior.*`, `dashboard.*`) | Nothing: `./wbg_portfolio publish` rereads the stored scores |
| A threshold outside the asked range (`band.ask_low` or `digital.ask_low` lowered, `link.asset_ask_low` lowered, `asset.floor` lowered) | Only the pairs newly let in; the dry run prices them, and the ledger's cost per request (`wbg_store.spend`) is the figure to read |

What else is free or cheap. A set whose questions, gates, patterns, search run and round settings match its last finished run is skipped whole (`wbg.funnel_state` holds the fingerprint). A phrase or pattern edit asks only the sentences it newly admits. A gate, an ask floor (`floor.ask`, `asset.ask_floor`) or a round setting asks only the sentences newly let in; the feedback rounds run only when round 0 asked something new. A measure of another family changes nothing here: a measure's own questions hold only its own definition; what every family shares is the scale, the asset map, `ask.context`, `floor.ask` and the model. A new document asks its own sentences only. The code of a corpus stage runs that stage and what follows again at no model cost (`clean` reads every PDF again: hours). The order of rows in a file never changes a question: the assets and asset types a question lists are sorted by id. Setting a reply or a request knob (`second.max_tokens`, `second.reasoning`) asks nothing again but changes the answers still to come, so fix them with the model.

**After a question's wording changes.** The next run asks again each step that holds the changed question, and the dry run says which and how many. The steps, in order: the asset first pass (`classify`); each measure's first pass, then the digital question, the context look and chat grade, the policy flag, the assets' second look and the asset types and measure types of the kept sentences (`measure`); the package asset first pass, second look and types, and the strong link of a package to a measure (`link`); and the evaluation's grader questions (`check grade`). A step whose question did not change asks only the sentences newly let in. The counts that a rewrite re-asked are in `docs/method/history.md`; the tests that pin each question's wording are in `tests/decide/test_questions.py`.

**What a run never loses.** Each answer is committed as it arrives, so a crash, a kill or the spend cap loses nothing already paid for. A batch with one unreadable answer keeps its good ones and the bad one alone is asked again. Identical (state, question) items in one stage are asked once. An empty reply from the chat model is asked again within the run and never counts toward `second.max_attempts`; only a reply with content that cannot be read does. An item the provider refuses alone (an HTTP 4xx for that request, after the run has had answers from the same model) is recorded in `<store>.refused`, skipped, and listed at the end of the run; delete its row there to ask it again. A refusal about the whole request (a bad key, no credit, or nothing answered at all) stops the run.

## Clean run on the box

1. The key: `.secrets/wbg-openrouter-key` in the main checkout, mode 0600, owned by the account that runs the pipeline; or `$WBG_OPENROUTER_KEY`. Postgres: `postgresql:///work` (`$WBG_PG` overrides).
2. `./wbg_portfolio check import`: the grades of the file-based sheets (`data/labels/*_units.csv`, `package_assets.csv`) into `wbg_store.grades`, once.
3. `./wbg_portfolio run --to search --max-spend 2`: fetch, prepare, embed, search (the dry run says what the embedding costs). A changed parser version reads every PDF again (hours); embeddings come from the cache where the text is unchanged.
4. `./wbg_portfolio run --from classify --max-spend <US$>`: the asset map and the measures from the store (every answer asked before is reused), the types and links from the store.
5. `./wbg_portfolio check evaluate`: every kind against every grade; the layers and gates fitted and written; `data/reports/evaluate.md` and `wbg.measure_quality`. Set the panel from it; `./wbg_portfolio publish`.
6. Grading rounds: `./wbg_portfolio check draw --seed <n> --design train` writes `data/review/tasks_s<n>.jsonl`; a person or an agent writes `fills_s<n>.jsonl` (`{"task_id", "grade", "rationale"}` per task); `./wbg_portfolio check fill --seed <n> --file fills_s<n>.jsonl --grader <who>`; `./wbg_portfolio check evaluate`; `./wbg_portfolio publish`. `./wbg_portfolio check spotcheck --seed <n> --file fills_s<n>.jsonl` writes a thin workbook for a person to check an agent's fills. An evaluation draw (`--design eval`) is graded afresh and fits nothing. The measures' figures to quote are the evaluation sample's (`check sample`, `grade`, `tune`; `docs/method/evaluation.md`): see "What the app sees".

## Adding a measure

A measure is three small files and one command; the only part a person must write is the definition:

- `analysis/labels/<id>.csv`: `measure_id`, `measure_name`, `definition` (three to six sentences: what counts, what does not; name the measure, never the digital asset, the asset map supplies that link), `theme`, `family` (the family it belongs to, one per measure: `climate`, `cloud_data`, `solutions`; see section 5c), `active`, `version`;
- `<id>_queries.csv`: six to ten search phrases, each a sentence a document might write;
- `<id>_patterns.csv` (optional): one or two whole-word patterns (`\bunderground\b`, not `ducts?`, which also matches "conducted");
- `<id>_types.csv` (optional): the measure's types; without one, the first run proposes a list into `data/types/<id>_types.csv` and uses it at once (no person approves it first); writing this file takes its place.

The grade scale is shared (`analysis/labels/scale.csv`); a `<id>_scale.csv` beside the set overrides it. Then `./wbg_portfolio add <id> --max-spend 1` (several: `./wbg_portfolio add a b c --max-spend 3`), which runs search to measure; then `./wbg_portfolio run --from link --max-spend <US$>`, which links the measure's sentences to packages and publishes (publish is the last stage of `run`). Stop and ask if the stage's estimate is above US$1. Merging two types (`merge_into`) or renaming one (`display_name`) is a file edit and a publish; dropping a type or changing its definition re-asks that measure's types.

## Exploring: a scratch measure

`./wbg_portfolio try <slug>` answers "what is there on X?" before X is a measure. It writes the three label files under `data/scratch/` (outside git), then runs the measures' own search and funnel: the phrases are embedded, the gate and the word patterns choose the sentences, the decision model grades each on the shared scale, the feedback rounds look below the gate, and every answer is stored and reused. The scores land in `wbg.scores` with kind `scratch`, which the publish never reads, so the commitments do not move; the command prints what it found (`scratch.summary`).

```
./wbg_portfolio try e_waste --expand "e-waste: collection, recycling or safe disposal of ICT equipment" --max-spend 0.50
./wbg_portfolio try e_waste --definition "..." --phrase "..." --phrase "..." --pattern '\be-waste\b'
./wbg_portfolio try e_waste --project P171305           # one project only
./wbg_portfolio try --list                              # what has been tried, with counts
```

`--expand` is one generative call (the chat model, `second.model`, through `chat.generate`; a few cents, stored under its ask so the same ask gives the same files) that writes a name, a definition of 60 to 100 words, 8 to 10 phrases and up to 3 patterns; they are printed (a pattern that does not compile is left out, and the log names it), and `--definition`, `--phrase` or `--pattern` given alongside override them. The tally is a first-pass tally only, and says so: a sentence counts in it when its first score alone reaches `floor.default`. It is not the published rule (which also needs both second looks and the digital question), so a measure added from the same files may keep fewer. Trying again with a sharper definition re-asks only the sentences whose question changed. A scratch set graduates when a person copies its files into `analysis/labels/` (a pull request) and runs `./wbg_portfolio add <slug>`; the stored answers are reused.

`./wbg_portfolio status` prints the brief an agent or a person needs at the start of a session (`src/wbg_portfolio/publish/brief.py`): the release lines, the active measures, scores per kind, stored answers, grades, fits, spend, the last publish, the scratch measures tried, whether a key is present. It does not say what is waiting for a second look: the publish prints that (the pairs in the band waiting, and those with no digital answer yet). A table not made yet leaves its line out; any other error stops the brief.

**Releases.** `./wbg_portfolio release` records the store's current data as a release (`src/wbg_portfolio/publish/release.py`); the prepare stage cuts one too whenever it loads the corpus. A release is `data/releases/<id>/manifest.json` and a row of `data/releases/index.csv`: the commit and whether the code or the hand-kept inputs had uncommitted changes, the SHA-256 of the cohort and of every label file, the control panel's settings, the PDF reader's version, when each kind was last fetched, and each cleaned table's rows and SHA-256. Its id is a hash of the tables, the inputs and the control panel's settings, so the same data read at the same thresholds is the same release however often it is cut, and a changed threshold is a new one. A release holds checksums, not a copy of the tables: two releases say whether a table changed, not how. A git command that fails stops the release (it never records a blank commit). The release lines of `status` say which release the store is, the commit it was made with and whether the checkout is behind `origin/main` as last fetched.

## What the app sees

Schema `wbg` only, through the functions of `src/wbg_portfolio/reader/` (section 5f); the record schema `wbg_store` is for the pipeline and for querying grades and spend. Every count in the findings is the pipeline's decision, not a person's: the precision and recall to quote beside a measure are its row of `wbg.measure_summary` (which reads `wbg.measure_quality_quoted`), always with `graded_scope` (the measure's own figure, or the overall figure lent to it) and `graded_units` (how many graded pairs it rests on). Which sheet a figure comes from, and when a measure has its own, is `docs/method/evaluation.md`; the measure page and the run note (`publish/run_note.py`) read the same row.

## Assumptions of the run sheet

- A "day" for the failed-fetch retry is the UTC calendar date (`corpus_update.py`, `_fetch_missing`): "the next day's run" means the next UTC date.
- A relative `--data` or `WBG_DATA` is resolved from the repository root, because the launcher `wbg_portfolio` changes to it and the stages run there (`stage_processes.py`); so is a relative `--file` of `check`, such as `fills_s3.jsonl`.
- A project whose status is `Closed` never has its record fetched again (`state.record_due`); its documents and procurement are fetched again only with `--update`.
- A run that stops in a stage for any reason (a failed step, the spend cap, a missing key, an interrupt) is logged in `data/reports/run_stages.jsonl` with `ended_early`.
