# Code map

Where each job's code lives. The folders are in the order a run goes, and a folder imports only from folders above it in this table. `tests/test_shape.py` fails when a source file is missing from the table, when a file named here does not exist, and when an import points backward or closes a ring that is not listed under "Still to put right".

| Folder | Its job | Files | Document |
|---|---|---|---|
| `shared/` | What every job needs: where things live, files, dates, the database, the control panel, the label sets, the provider and the spend ledger. Imports from no other folder. | `paths.py`, `files.py`, `dates.py`, `db.py`, `control_panel.py`, `labels.py`, `join_keys.py`, `openrouter.py` | `docs/method/storage.md`, `docs/method/decisions.md` |
| `fetch/` | Pull from the World Bank interfaces: appraisal documents, procurement plans, notices and awards, project records. | `documents.py`, `procurement.py`, `plan_table.py`, `projects.py`, `cohort_list.py` | `docs/method/fetch.md`, `docs/method/procurement.md` |
| `prepare/` | Turn what was fetched into clean tables, with no model: paragraphs, sentences, components, packages, the projects table. | `pdf_layout.py`, `text_rules.py`, `paragraphs.py`, `sentences.py`, `components.py`, `packages.py`, `plan_pdf.py`, `spacing.py`, `notice_links.py`, `projects.py`, `defects.py`, `sensitivity.py` | `docs/method/appraisal.md`, `docs/method/procurement.md` |
| `search/` | Find the sentences worth asking about: the search units, their vectors, their scores against each label set's queries. | `units.py`, `embed.py`, `score.py` | `docs/method/search.md` |
| `decide/` | Ask the models and read their scores into decisions: the classify, measure and link stages. | `questions.py`, `ask.py`, `chat.py`, `funnel.py`, `feedback.py`, `posterior.py`, `skip.py`, `fits.py`, `decide.py`, `checks.py`, `second_look.py`, `scratch.py` | `docs/method/decisions.md`, `docs/method/asset-map.md`, `docs/method/measures.md`, `docs/method/links.md` |
| `publish/` | Write the tables and views the app reads, and record the release. | `load_pg.py`, `schema.py`, `release.py`, `run_note.py`, `brief.py` | `docs/method/postgres.md`, `docs/method/running.md` |
| `evaluate/` | Draw a sample from what is published, have it graded, tune the thresholds and report. | `sample.py`, `graders.py`, `tune.py`, `grading.py` | `docs/method/evaluation.md` |
| `reader/` | Every query and number the app shows. Read only, no Shiny. | `app.py` | `docs/method/dashboards.md` |
| `web/` | The pages of the app. | `pages.py`, `about.py`, `look.py` | `docs/method/dashboards.md` |
| (top) | The command line, and the one place the stages are ordered. It may import any folder; no folder imports it. | `cli.py` | `docs/method/running.md` |

**Why `reader/` is not inside `web/`.** Importing anything under `web/` loads Shiny, which the pipeline's own environment does not have. The reader's tests run there, so the reader stays outside.

**Why `evaluate/` sits after `publish/`.** The sample is drawn from what is published, and the tuning writes its quality rows through the publish code.

## Still to put right

The files were moved whole into their folders on 18 Dec 2026. Five of them hold two jobs and keep a working name until they are split; the imports listed below are what the splits remove. The test fails when a line here is no longer true, so this section shrinks to nothing and cannot be forgotten.

**Working names, each to be split:** `decide/decide.py`, `decide/checks.py`, `publish/load_pg.py`, `evaluate/grading.py`, `reader/app.py`.

**Imports that point backward:**

| From | Imports | Why it is still there |
|---|---|---|
| `fetch/procurement.py` | `prepare/packages.py` | the fetch file reads a plan into rows with the prepare file's status and method words; the words move to a file both read |
| `decide/decide.py` | `publish/load_pg.py` | the published tables are written beside the rules they read; the writing moves to `publish/` |
| `publish/load_pg.py` | `reader/app.py` | the reader holds one write; it moves to `publish/` |
| `publish/release.py` | `cli.py` | the release reads which stages are stale from the command line; that moves to `prepare/` |

**Files in a ring (each can reach itself through the others):** `cli.py`, `decide/checks.py`, `decide/decide.py`, `decide/scratch.py`, `decide/second_look.py`, `evaluate/graders.py`, `evaluate/grading.py`, `evaluate/sample.py`, `evaluate/tune.py`, `publish/load_pg.py`, `publish/release.py`.
