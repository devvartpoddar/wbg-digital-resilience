# Storage

Part of the method (`docs/methodology.md` is the index). Measured results and trials: `docs/method/history.md`.

## 6. Storage

**Files**: `data/` in the main checkout (on the box the folder `AGENTS.md` names under "Where it runs"; `$WBG_DATA` overrides, for tests). Gitignored, never deleted. Every file has one home, named once in `src/wbg_portfolio/shared/paths.py`:

- `raw/`: what was fetched, as published (`pdf/`, `pdf_text/`, `plans/`, `plan_pdf/`, `notices/`, `awards/`, `projects/`, `documents.csv`, `fetch_log.csv`);
- `appraisal/`: cleaned text (`text/`), per-document caches (`cache/`), `paragraphs.csv`, `sentences.csv`, `rejected.csv`, `components.csv`, `document_parts.csv`;
- `procurement/`: packages, notices and awards, raw and cleaned, and superseded package versions;
- `projects/projects.csv`;
- `embeddings/`: the content-addressed vector cache, `sentence_emb.npy` and `sentence_index.csv`;
- `search/`: one folder per label set and version of the cosines (section 5);
- `types/`: proposed type lists (`<set>_types.csv`, `<set>_oth_types.csv`);
- `review/`: the grading tasks and fills (`tasks_s<seed>.jsonl`, `fills_s<seed>.jsonl`, `spotcheck_s<seed>.xlsx`);
- `releases/`: one folder per data release with its manifest and a copy of the cleaned tables, and `index.csv`;
- `scratch/`: the label sets a person tries before they join `analysis/labels/` (`labels.py`);
- `samples/s<seed>/`: the evaluation sample (`measure.jsonl`, `package_measure.jsonl`, `link.jsonl`, `asset.jsonl`, `sample.json`, and `person.csv` for the owner's grades): data with document text, never committed (`docs/method/evaluation.md`);
- `reports/`: every stage's report, the evaluation (`evaluate.md`, `evaluation_s<seed>.md`, `holdout_s<seed>.json`), the run notes;
- `classify/answers/` and `labels/`: what the file-based pipeline wrote before 2026-10-24. The answers are read once into `wbg_store.answers` as they are needed; the grades are imported by `./wbg_portfolio check import`. Nothing is deleted.

The record of every model answer, grade, fit and payment is Postgres (`docs/method/postgres.md`), not a file.

**How the tables join.** Every link is a column; nothing is joined on a guess.

| From | To | On |
|---|---|---|
| projects | cohort | `project_id` |
| documents, paragraphs | projects | `document_parts.csv`: which project each stretch of a document belongs to; a paragraph's `project_ids` are its part's |
| paragraphs, sentences | documents | `doc_id`; sentences also `paragraph_id` |
| paragraphs | components | `doc_id` and `component_number` / `subcomponent_number` |
| components | components | `name_key`: the same component in another document, even when a restructuring renumbered it |
| packages | projects, components | `project_id`; `component_doc_id` and `component_number` when matched by name, `component_number` alone when the plan printed only a number |
| notices, awards | packages | `package_id`, with `package_link` saying how |
| awards | notices | `notice_ids` |
| scores, decisions | search units, labels | `item_id` (a unit, a package, or `unit|package`), `label_set`, `label_id` |
| grades | search units, packages | the text's SHA-256 (`item_sha`), never a position: a re-parse moves unit ids |

**The cohort**: `inputs/config/cohort.csv`, hand-kept, in three sets named in its `cohort_set` column and carried into `projects.cohort_set` and every findings view. A project is in the first set that applies: `digital` (operations whose object is a digital asset), then `digital_contributor` (where a digital asset contributes to another sector's object), then `sectoral` (an investment project of a sector read in full, whatever it says about digital). The `sector` column names the sector lists a project came from (`energy`, `education`, `health`, `urban`, joined by `|`); a digital contributor project can carry one too, and it is carried into `projects.sector`. Only Investment Project Financing operations are included: a digital contributor or sectoral row whose instrument is another one, or is not recorded by the projects interface, is kept with `included = false` and the reason, so it can be looked at again when the record fills in. The cohort file carries seven reasons, in two groups. By the project's record: `instrument_dpo`, `instrument_pforr` and `instrument_not_recorded` (the lending instrument is a development policy operation, a Program-for-Results operation, or one the projects interface does not record) and `no_project_record` (the projects interface has no record of it). By what the Bank has disclosed: `no_appraisal_document_disclosed` (the project has documents but no appraisal document), `appraisal_not_yet_disclosed` (the appraisal document is not published yet) and `no_documents_disclosed` (no document at all is published). Only the first group is a rule applied by instrument; the second is read from the documents interface, and a row can be put back to `included = true` when the document appears. `src/wbg_portfolio/shared/cohort.py` is the one reader of the scope rule (`included = true`): fetching, selection and every paid question take their projects from it. Digital rows are a person's call and are not excluded by this rule. `src/wbg_portfolio/fetch/cohort_list.py` lists the board-approved operations of a range of fiscal years from the projects interface into `data/reports/cohort_candidates_fy<from>-<to>.csv` for a person to choose from; it never writes the cohort.

**Analysis**: `analysis/labels/` (label sets that change often) and `analysis/sql/` (questions over the `wbg` schema) are in git, hand-kept, and read by nothing in `src/` except the label-set lookup.

## Assumptions the shared code makes

- **Dates** (`shared/dates.py`): a numeric date such as `03/06/2024` that reads both ways is left blank unless the caller says the interface's order (`mdy` or `dmy`); the project and procurement interfaces that do say it are read in that order. A two-digit year is read as 20xx and a three-digit year is no date (blank). A date written with digits may be followed by a space and any text, which is ignored (`2026-09-14 garbage` is `2026-09-14`); an ISO date may also carry a time after a `T`.
- **Label files** (`shared/labels.py`): a blank `active` means active, any other value is read as every on/off value is (see below) and a mistyped one stops the run; the label id is the first column ending in `_id`. `flags.csv` is a file people keep (the yes/no questions asked of a sentence: `digital`, `policy`), so its rows are "flags" while an on/off value of the control panel is also a "flag" (`control_panel.flag`); the two are not the same thing.
- **Identifiers** (`shared/labels.py`): the ids of one label set are unique, and a set that repeats one stops the run. Where a file is kept in two folders (`flags.csv`), the run stops: one copy only.
- **Component numbers** (`shared/join_keys.py`): the "Component" and "Sub-component" prefix `name_key` drops is English; a heading in French or Spanish keeps its prefix in the key, so the same component printed in another language is not matched by name. a component is numbered with digits, a letter or a roman numeral; the top-level component of a lettered plan is read as the letters A to H.
- **A missing table** (`shared/files.py`): `read_csv` reads a missing file as an empty table, which is what a first run needs; a table that must exist (`document_parts.csv` in the project summary) is read with `read_csv_required`, which stops with what to run; a person-grade file named on the command line is checked by its own reader.
- **Cohort and on/off values** (`shared/cohort.py`, `shared/control_panel.py`): `included` and every on/off setting is read one way (`true`, `on`, `yes` or `1` is on; `false`, `off`, `no` or `0` is off) and any other value stops the run.
- **Schemas** (`shared/db.py`): names are compared as Postgres reads an unquoted name (folded to lower case). The presentation schema may not be a store, and the store may not be named `wbg`, the default presentation schema.
- **The spend cap** (`shared/spend.py`): a cap set by hand with no window start (`WBG_SPEND_SINCE`) counts everything the ledger holds, the stricter reading. A request that is sent again after a lost reply is held once and recorded once; the earlier try's charge, if it was made, is not in the ledger.
- **Selecting projects** (`shared/selection.py`): a project id filter is upper case; a country filter is exact, against any of the codes the cohort joins with `|`; `approval_fy` is a four-digit year (`24` and `FY24` read as 2024); region, practice and unit match as a substring, whatever the case.
- **Retry-After** (`shared/http.py`): whole seconds only; the HTTP-date form is ignored and the doubling wait is used. A server error outside the retry list fails the request at once as `http.Transport`.
- **Checkout** (`shared/paths.py`): the main checkout is the parent of a git folder called `.git`; in any other layout the checkout is itself, except in a linked worktree (`.git` is a file), where a failing `git rev-parse` stops the run.
