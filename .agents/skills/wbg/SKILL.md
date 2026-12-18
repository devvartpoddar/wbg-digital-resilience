---
name: wbg
description: Start here for any work on the wbg-digital-resilience pipeline (World Bank appraisal documents, the digital assets a project finances, the climate-resilience, cloud-and-data and solutions measures it commits to, and the procurement coming up against them). Use it for questions about what the published data shows (which projects or countries commit to a measure, what procurement is coming up, the evidence behind a commitment, how good a measure is), for "what is there on X" when X is not a measure, for adding or revising a measure, for changing pipeline code, for running a stage on the box, for the evaluation, and for the Shiny app's reader. Use it even when the request only names a country, a project id (P123456), a measure, a TTL, a PAD or "the WBG data", and for Claude, Hephaestus or any agent in this checkout.
---

# Working in wbg-digital-resilience

This skill tells you where you are, what each word means, and the cheapest way to do each job. It holds definitions, not results: never quote a count, a precision or a spend figure from memory, a doc or this file. Read it fresh from the published data (`references/data.md`) or the status brief.

## 1. Where you are decides what you can do

| You are | You can | You cannot |
|---|---|---|
| **On the box** (`/ygg/projects/wbg-digital-resilience`, a card's worktree; Hephaestus) | everything: `./wbg_portfolio status`, run stages with a cap, `try`, publish | write `data/` by hand; edit code in the main checkout (use the card's worktree) |
| **Anywhere else** (a cloud session, a laptop; `./wbg_portfolio status` fails with no `psycopg` or no `data/`) | read the published data with the Raven `sql_query` tool (read-only, schemas `wbg` and `wbg_store`); edit code, label files and docs; run `python -m pytest`; open a pull request | run any stage, `try`, `add` or publish: there is no corpus and no store here. Ask for a board card for Hephaestus to run it on the box. |

So the first move is: on the box, `./wbg_portfolio status`; anywhere else, the brief query in `references/data.md`. Either gives the release, what is published, the spend and what waits. Do not re-derive it from `src/`.

Then read only what the task needs: `AGENTS.md` (the rules) once, and the one `docs/method/` file the table in `docs/methodology.md` names for the code or idea you touch. `docs/method/history.md` is evidence, not instructions. The status lines in `docs/methodology.md` ("Where the work stands") can lag the box; trust the brief over them.

## 2. What the words mean

The pipeline answers four questions about a lending project: which digital assets it finances, which resilience measures its appraisal document commits to for them, how firm each commitment is, and what procurement is coming up against those assets.

- **Project Appraisal Document (PAD)**: the document the Board approves. **Task Team Leader (TTL)**: the staff member leading the project; the output tells an advisor whom to talk to and when. **STEP**: the system that publishes procurement plans.
- **Cohort** (`inputs/config/cohort.csv`): the projects read, each in a `cohort_set` (`digital`, `digital_contributor`, `sectoral`). Filter on it when a question is about one kind of project.
- **Asset** (`inputs/taxonomy/assets.csv`): a top-level kind of digital thing a project finances, each with **types** (`assets_subtypes.csv`, ending in `unspecified`). The **asset map** says which asset a sentence is about. Cybersecurity is a measure, not an asset.
- **Measure** (a label set, `analysis/labels/<slug>.csv` plus `_queries`, `_patterns`, `_types`): what a project commits to doing for its assets. Each belongs to a **family** (`wbg.labels.family`; a measure can be in two). Families are independent: changing one never re-asks another. The list of measures lives in `wbg.labels`; read it, never assume it.
- **Measure type** (`wbg.measure_types`): a finer kind of commitment inside a measure, written by a person or proposed by the model (an `OTH.` id, shown as "(proposed)"). A topic that is not a measure is often already a type of one, so look here too.
- **Kept sentence** (`is_committed`): a sentence that passes the measure's band rule and is about a digital technology. **`passes_measure_rule`** is the band rule alone.
- **Commitment** (`wbg.commitments`, `wbg.commitment_summary`): one project, one measure, one **instrument** (investment or policy) and one **key**: `asset_type` (an investment sentence's asset and type), `type` (by measure type) or `paragraph` (a bucket of leftover sentences, not a finding; show it as such). A sentence with two assets is in two commitments, so do not sum sentences across commitments.
- **Firmness** (`activity`, `outcome`, `none`): from fixed word lists. A column to filter on, never a cut.
- **Link** from a commitment to a procurement package: `strong` (the package, read alone, is about the measure) or `asset` (they only share an asset). A **level** orders links from most to least telling: 1 strong, 2 same type and component, 3 same type, 4 same asset and component, 5 same asset only. Call level 4 and 5 "same asset", never "procures the commitment". `package_cancelled` and `package_generic` are flags, not cuts.
- **Package status** (`wbg.package_status`): Planned, Tendered, Overdue, Contract signed, Under implementation, Contract completed, Cancelled, Not in latest plan. "Coming up" is used two ways, so say which: the app's stage Coming up is Overdue, Planned or Tendered (`app.STAGE_OF_STATUS`); what is still ahead, the list to act on, is Planned or Tendered with a `next_date`. Do not use `is_upcoming` for either: it reads the plan's status alone, so an overdue package from years ago still counts as upcoming.
- **A package's dates**: `due_date` is when the plan expects the contract (its revised date, else its planned date). `next_date` is the next thing to happen: for a Planned package its due date, for a Tendered one the bid deadline (`notice_deadline`). A Tendered package is already on the market, so its specification is set; a Planned one can still be shaped. Always say which date you show.
- **Who to talk to**: the data holds no staff names (and none may be committed). The route to a TTL is the project id and its managing unit (`wbg.projects.managing_unit`, `practice`).
- **Scratch measure** (`./wbg_portfolio try`): a measure tried against the corpus without touching the label files or the commitments; scores have kind `scratch`.
- **Evaluation**: a sample drawn from what is published, graded by three grader models (not a person), with thresholds tuned on one part and reported on the **holdout** (`docs/method/evaluation.md`). `wbg.measure_summary.graded_scope` says whether a measure's precision and recall are its own (`measure`) or the overall figure lent to it (`overall`), and `graded_units` how many graded pairs it rests on. Say both every time you quote one: a figure on a few dozen pairs has a wide range.
- **The two stores**: `wbg_store` is the record (every answer, grade, fit and payment), never dropped. `wbg` is derived from it at publish and is what the app and your queries read.

## 3. Jobs, cheapest move first

| The ask | First move | Then |
|---|---|---|
| A question about what the data shows: a country, project, measure, family, region, sector, or "who should I talk to" | Query `wbg` (`references/data.md` has the patterns). Free, seconds, no run. | Give the answer with the three statements (section 5). Link the PDF page (`commitment_sentences.pdf_url`, `page_number`) for any sentence you quote. |
| "What is there on X?" | 1. Is X already a measure or a measure type? Search the names and definitions in `wbg.labels` and `wbg.measure_types`; if it is, its commitments answer the question. 2. A word search over `wbg.paragraphs.text`, and over `commitment_sentences.text` for what the measures already keep (free; `references/data.md`). | 3. On the box only: a scratch measure, `./wbg_portfolio try <slug> --expand "<X>" --max-spend 0.50` (or `--definition` and `--phrase` when Dev gives the wording). 4. A real measure only if Dev asks. Say which tier you used and what it cost. |
| Add or revise a measure | The three label files by pull request (`docs/method/running.md`, "Adding a measure"). No reading of `src/`. | On the box after merge: `./wbg_portfolio add <slug> --max-spend 1` (search to measure), then `./wbg_portfolio run --from link --max-spend <US$>` (links, then publishes). |
| Change what a dashboard shows (merge or rename a type) | Rows in the measure's `_types.csv` (`merge_into`, `display_name`) by pull request. | `./wbg_portfolio publish`: free. |
| Move a threshold | A line of `inputs/config/control_panel.csv`, chosen from an evaluation report, never guessed. | Inside the asked range a publish rereads stored scores for free; outside it asks only what it newly lets in (`running.md`, "What a change costs"). |
| Change pipeline code | Search for the code, read around it, change it, update the `docs/method/` file that covers it. | `python -m pytest` where pytest exists; on the box `py_compile` and one real project with `--max-spend`. Pull request; Dev merges. |
| Run a stage | On the box: `--dry-run` only when you cannot estimate the cost; otherwise the real run with `--project <id>` and a cap. | Never the whole cohort to check a change. |
| How good is a measure, or why is it noisy? | `wbg.measure_summary` (with `graded_scope`), `wbg.measure_overlap`, `wbg.not_digital_findings`. | A new evaluation is `check sample`, `grade`, `tune` on the box (`evaluation.md`); grading is paid. |
| Change the app | The app is `src/wbg_portfolio/web/` here (`pages.py`, `about.py`, `look.py`); `devvartpoddar/applications` only mounts it as `apps/wbg` and holds the rules every app follows (its `AGENTS.md`). It reads only through `src/wbg_portfolio/reader/app.py`. `docs/method/dashboards.md`, "Where the app runs", says how to run and look at it. | A new number belongs in `reader/app.py` (and its test), not in the app's layout code. The app keeps every read until the next publish (`app.publish_stamp`) and narrows it in memory: a new read goes through its `stored()` and `warm()`, never one query per filter value. |
| A report | AGENTS.md rule 8: it goes to the notes vault, never the repository. | |

## 4. Spend

Only model answers cost money, and every answer is stored under the model, the exact text and the exact question, so a rerun asks only what the store lacks. Before paying, know what your change re-asks (`running.md`, "What a change costs": a changed definition, scale, model or paragraph note is a new question for everything under it).

Every paid command takes `--max-spend <US$>`, set to what you expect: a rebuild from stored answers costs cents, a scratch measure under US$0.50, a new measure under US$1. The run stops before any request that would pass the cap. Report the spend from `wbg_store.spend` afterwards. If the cap stops a run, say what it would have asked; stop and ask if it would re-ask a whole measure or the whole asset map.

## 5. Reporting

Dev wants a few plain lines: what you found or changed, what you ran, what it cost. No menus of options, no re-checking what he did not ask about, no chatter between steps. For a data answer: the answer in the first two lines, then at most one table of what was asked, then the caveats one line each. Name the release (`data_as_of`) once.

The patterns in `references/data.md` are a start, not the whole answer. When a result looks thin or odd, look at the neighbouring table (types under a measure, the dates behind a status, the sentences behind a count) before you answer.

Anything a person reads keeps to the repository's language rules: expand an abbreviation on first use; a commitment in an appraisal document is design intent, not delivery; nothing is causal; the pipeline misses real commitments and the miss rate is not known; the figures are the models' reading, not a person's. Never characterise a country, government or institution negatively. No staff names in committed files.

## 6. Stop and ask; never

Stop and ask before guessing an asset boundary, a measure definition, a threshold or whether a commitment counts. A task that halts with one clear question is a good outcome; a plausible table built on a guess is the worst one.

Never print, log or commit a key; delete anything under `data/`; drop or truncate `wbg_store`; write `inputs/`, `analysis/labels/` or `data/` from code or by hand outside a pull request; put document text in git.
