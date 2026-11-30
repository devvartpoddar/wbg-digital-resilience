# Postgres: the record and the copy the app reads

Part of the method (`docs/methodology.md` is the index). Measured results and trials: `docs/method/history.md`.

## 4. The two schemas

Database `work` on the box (`$WBG_PG` overrides; `$WBG_SCHEMA` names the presentation schema, default `wbg`; `$WBG_STORE` names the record schema, default `<schema>_store`, so a run with `WBG_SCHEMA=wbg_v2 WBG_STORE=wbg_store` reuses every stored answer and writes its scores, decision tables and views into `wbg_v2` alone).

**`wbg_store` (`$WBG_STORE`), the record (`src/wbg_portfolio/db.py`), never dropped:**

| Table | One row per | Key |
|---|---|---|
| `answers` | model answer (the decision model's, and the chat model's second looks, whose answer holds the grade or labels, the raw reply and a `failed` flag) | model, the state's SHA-256, the question's SHA-256; holds the raw answer, the snapshot served, the cost share, the call and the time |
| `states`, `questions` | exact state or question sent | its SHA-256 (so an answer can be read back in words) |
| `grades` | grade a person or an agent gave | kind, label set, label, the item's text checksum, design (train, eval, elusion); holds the grade, grader, source, question hash, stratum, weight, rationale |
| `fits` | fitted layer or gate | kind, label set, label; holds the spec and the question it was fitted for |
| `spend` | step that cost money | time; stage, label set, model, calls, US$, seconds |

**`wbg`, the copy the dashboards read (`src/wbg_portfolio/load_pg.py`, `src/wbg_portfolio/decide.py`, `src/wbg_portfolio/schema.py`), rebuilt on load and publish:**

- *Corpus* (`./wbg_portfolio prepare`, when a file's checksum changed): `projects`, `documents`, `paragraphs` (text resolved from offsets), `components`, `search_units`, `search_paragraphs`, `packages`, `notices`, `awards`, `paragraph_projects`, `sentence_vectors` (`halfvec` with an HNSW index where pgvector 0.7 is installed), `data_release`, `loads`.
- *Scores* (the model stages; kinds asset, asset_second, asset_subtype, measure, measure_ctx, measure_second, digital, policy, type, package_asset, package_asset_second, package_asset_subtype, package_measure): `scores`, one row per kind, label set, label and item, with the score, the raw answer, route, round, cosine and rank.
- *Decisions* (`./wbg_portfolio publish`): `measure_findings` (`is_committed`: kept, the band rule and digital; `passes_measure_rule`: the band rule alone; with `score_first`, `score_context`, `second_grade`, `is_digital`, `digital_p` and `instrument` (investment, policy or empty)), `paragraph_grades`, `unit_assets` (with `subtype_id`, `asset_level` `second_look` and `second_look_asset_id`), `package_assets` (with `has_asset` and the asset's type `subtype_id`), `commitment_package_links` (a kept sentence and a package of its project: `strength` strong or asset, `shared_asset_ids`, `strong_p`, `package_category`, `level` and `level_rank`, `same_type`, `component_relation`, the two components, `package_cancelled`, `package_generic`), `commitments` and `commitment_members` (the commitment rule: one row per commitment, and its sentences), `labels`, `measure_types`, `asset_subtypes` (the types of each asset with name and definition, from `assets_subtypes.csv`), `flags` (the digital and policy definitions, from `flags.csv`), `label_queries`, `label_patterns`, `label_scale`, `measure_quality` (the evaluation's headline figures).

**Names for people.** `src/wbg_portfolio/schema.py` renames on the way in: full words (`document_id`, `borrower_reference_normalised`), units in the name (`estimated_amount_usd`, `word_count`), booleans as `is_`, `in_`, `was_`, the grade probabilities as `probability_grade_0` to `_3`, the decision's probability as `posterior_probability`, the same name on both sides of every join. Pipe-joined lists are arrays; `*_date` columns are dates, `*_at` timestamps; a value that does not parse is NULL and counted. A primary key on every table; a comment on every table and every column a reader could misread.

**Memory at publish.** `measure_findings` has a row for every sentence and measure ever asked, by far the largest decision table. Publish writes those rows to a temporary file under the data folder as it makes them and copies the table from that file, keeping in memory only the kept rows the commitment rule reads (`decide.spooled_findings`). On 400,000 invented rows that is 83 MB of memory against 1.8 GB for a list, and about 1 GB of temporary disk per million rows; the file is removed when the publish ends.

**Loading.** A decision table that already exists but lacks a column of the current definition gains that column (empty) before the views are built, so a table left by an earlier publish cannot break the views (`measure_quality.scope`, 2026-11-21). Each table is replaced whole (`DROP`, `CREATE`, `COPY`) inside one transaction with a two-minute lock timeout, so a reader sees the old state or the new and a load behind a dashboard query says who holds the lock rather than hanging. The decision tables are created empty where missing, so every view builds before the first model run. `sql/views/*.sql` run in file order after every load or publish; a file that fails stops the load with its error (a view missing silently is worse). Files that need pgvector or the box's `openrouter()` function are skipped where those are absent.

**Views** (`sql/views/`): the corpus views (`packages_with_project`, `notices_with_package`, `awards_with_package`, `paragraphs_with_document`, `paragraph_grades_with_text`, `asset_map`, `search_paragraphs_with_text`, `measure_findings_in_context`, `not_digital_findings` (sentences that pass the measure rule but the digital question says are not digital: never kept, counted nowhere), `commitment_package_links_in_context` (the links with their levels, the commitment and the package, in order of level), `data_as_of`), the function `similar_units(unit_id, k)`, and the app's views (section 5f). `analysis/sql/` holds questions written on the views.

**Automated checks** (`src/wbg_portfolio/audit.py`, `./wbg_portfolio audit`) count known parse and procurement defects (sections 2 and 3) into `data/reports/audit.txt` and `audit_procurement.txt`; each check has a gate in the tests set just above the measured rate, so a regression fails. **Sensitivity** (`./wbg_portfolio sensitivity`) reports how much the cleaned text depends on the paragraph, tag and sentence settings (`data/reports/sensitivity.md`); it re-reads PDFs and is slow.
