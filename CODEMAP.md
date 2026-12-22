# Code map

Where each job's code lives. The folders are in the order a run goes, and a folder imports only from folders above it in this table. `tests/test_shape.py` fails when a source file is missing from the table, when a file named here does not exist, and when an import points backward or closes a ring that is not listed under "The one exception".

**Tests mirror this table.** The test of `prepare/packages.py` is `tests/prepare/test_packages.py`, and the same for `tests/test_cli.py`. The tests of the top-level files `pipeline.py` and `corpus_update.py` are in `tests/end_to_end/` (`test_pipeline.py`, `test_corpus_update.py`), because they run the stages over a database. A test that crosses jobs is in `tests/end_to_end/`, named for what it checks. What several test files share is in `tests/conftest.py` (pytest fixtures) and `tests/fixtures.py` (plain helpers). `tests/test_shape.py` fails on a test file named after no source file.

| Folder | Its job | Files | Document |
|---|---|---|---|
| `shared/` | What every job needs: where things live, files, dates, the database, the control panel, the label sets, the provider and the spend ledger. Imports from no other folder. | `paths.py`, `files.py`, `long_steps.py`, `dates.py`, `db.py`, `control_panel.py`, `labels.py`, `join_keys.py`, `cohort.py`, `selection.py`, `http.py`, `openrouter.py`, `spend.py` | `docs/method/storage.md`, `docs/method/decisions.md` |
| `fetch/` | Pull from the World Bank interfaces: appraisal documents, procurement plans, notices and awards, project records. | `documents.py`, `pages.py`, `listing.py`, `stored_files.py`, `plan_files.py`, `notices_awards.py`, `procurement.py`, `procurement_report.py`, `plan_rows.py`, `plan_table.py`, `projects.py`, `cohort_list.py` | `docs/method/fetch.md`, `docs/method/procurement.md` |
| `prepare/` | Turn what was fetched into clean tables, with no model: paragraphs, sentences, components, packages, the projects table. | `pdf_layout.py`, `text_rules.py`, `layout_cache.py`, `paragraphs.py`, `sentences.py`, `components.py`, `component_tables.py`, `component_tags.py`, `document_projects.py`, `packages.py`, `description_text.py`, `component_match.py`, `value_sets.py`, `package_status.py`, `plan_pdf_merge.py`, `plan_pdf.py`, `spacing.py`, `notice_links.py`, `projects.py`, `state.py`, `defects.py`, `sensitivity.py` | `docs/method/appraisal.md`, `docs/method/procurement.md` |
| `search/` | Find the sentences worth asking about: the search units, their vectors, their scores against each label set's queries. | `units.py`, `unit_texts.py`, `embed.py`, `embed_outputs.py`, `score.py` | `docs/method/search.md` |
| `decide/` | Ask the models and read their scores into decisions: the classify, measure and link stages. | `questions.py`, `corpus.py`, `ask.py`, `chat.py`, `funnel.py`, `feedback.py`, `posterior.py`, `fits.py`, `scores.py`, `kept.py`, `asset_map.py`, `types.py`, `links.py`, `commitments.py`, `second_look.py`, `scratch.py` | `docs/method/decisions.md`, `docs/method/asset-map.md`, `docs/method/measures.md`, `docs/method/links.md` |
| `publish/` | Write the tables and views the app reads, and record the release. | `postgres.py`, `corpus_tables.py`, `decision_tables.py`, `views.py`, `schema.py`, `release.py`, `run_note.py`, `brief.py`, `project_summary.py` | `docs/method/postgres.md`, `docs/method/running.md` |
| `evaluate/` | Draw a sample from what is published, have it graded, tune the thresholds and report. | `sample.py`, `regions.py`, `chances.py`, `populations.py`, `graders.py`, `tune.py`, `estimates.py`, `sweep.py`, `report.py`, `quality_rows.py`, `hashing.py`, `draws.py`, `person_grades.py`, `fit.py`, `layer_fit.py`, `weighted_scores.py`, `skip_gate.py` | `docs/method/evaluation.md`; `draws.py`, `person_grades.py`, `fit.py`, `layer_fit.py`, `weighted_scores.py` and `skip_gate.py`: `docs/method/decisions.md` |
| `reader/` | Every query and number the app shows. Read only, no Shiny. | `lists.py`, `counts.py`, `downloads.py`, `about.py`, `strength.py` | `docs/method/dashboards.md` |
| `web/` | The pages of the app. | `pages.py`, `filters.py`, `packages.py`, `heads.py`, `charts.py`, `side_panel.py`, `downloads.py`, `format.py`, `display.py`, `store.py`, `about.py`, `look.py` | `docs/method/dashboards.md` |
| (top) | The run sheet (`pipeline.py`: the stages in order, one line each; their bodies are in `stages.py`, the run that walks them in `run.py`, its log in `run_log.py`, the fetch and rebuild in `corpus_update.py`, the processes in `stage_processes.py`) and the command line (`cli.py`: reads the arguments, calls the code that does the work: `check.py` for the grading cycle, `commands.py` for the rest). They may import any folder; no folder imports them. | `pipeline.py`, `stages.py`, `run.py`, `run_log.py`, `corpus_update.py`, `stage_processes.py`, `cli.py`, `check.py`, `commands.py` | `docs/method/running.md` |

**Why `reader/` is not inside `web/`.** Importing anything under `web/` loads Shiny, which the pipeline's own environment does not have. The reader's tests run there, so the reader stays outside.

**Why `evaluate/` sits after `publish/`.** The sample is drawn from what is published, and the tuning writes its quality rows through the publish code.

## The one exception

**Imports that point backward:**

| From | Imports | Why it stays |
|---|---|---|
| `fetch/notices_awards.py` | `prepare/text_rules.py` | one function, `fold_chars`, cleans a notice's and an award's text with the same character map as the appraisal side. The map is one of the constants the PDF reader's version is made from, so moving it to another file would re-read every PDF on the box |
