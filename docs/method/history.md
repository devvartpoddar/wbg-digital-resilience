# History: what runs and trials showed

Dated results the method was tuned on. Not needed to change the code; read when a choice in the method needs its evidence. Figures are from the 70-project and 251-project runs of October 2026 unless dated otherwise. Settings named are those of the time, not always the current ones: a note marked "now" says where the control panel (`inputs/config/control_panel.csv`) differs, and what the table states about a setting is what the trial showed, not what the panel holds.

## Why each control panel value is what it is

Settings with no row were set by judgement, not grades (round sizes, minimum counts, `text.shingle_words` 6 since 2026-10-19). "v1.0" means read off the seed-7 grades on the raw score with the probability layer off (2026-10-23); the floor was chosen on the same sheet, so those figures are upper estimates until an evaluation draw is graded.

| Setting | Evidence |
|---|---|
| `ask.batch_items` 50, `ask.batch_max_chars` 80000 | 2026-10-22: batches of 10 and of 62 to 66 ranked graded sentences as well as one a request (area under the ROC curve (AUC) 0.90 / 0.90 against 0.88 for risk assessment; 0.98 / 0.97 against 0.96 for disaster recovery), but moved first answers: 10 to 12 of 120 crossed 0.5. One a request asked twice: 0 crossed, correlation 0.999. Ten a request cost 74 per cent less than one for measures, 61 per cent less for assets; filled requests to 80,000 characters agreed with ten on 90 per cent of yes/no at 0.5 (mean average precision 0.882 against 0.888). Above 120 was never measured. |
| `measure.gate_cosine` 0.3 | 22 per cent of the earlier runs' commitments came from feedback rounds below the old 0.45 gate; all but 3 sat at a paragraph best of 0.30 or more. About two in five sentences reach 0.3 for a broad measure, one in ten to twenty for a narrow one. |
| `asset.gate_cosine` 0.3 | Set to the measures' value on 2026-10-22 once the asset map had the measures' second look (patterns, rounds). On the paragraph map a 0.30 gate had lost 9 per cent of asset links at 0.5, 0.25 lost 5.8 per cent. |
| `asset.floor` 0.8, `asset.multiple` false (now true on the control panel, which holds true from its first commit, 2026-11-21), `asset.decay` 0 | v1.0: of right commitments, 47 per cent carry the right asset, 0 per cent a wrong one, 53 per cent none; 0.5 gave 14 per cent wrong. The paragraph rule (decay 0.4, floor 0.3) moved agreement with the person's asset from 0.64 to 0.66 on 615 sentences, so it is off. Several assets at 0.8 were not tested. |
| `asset.ask_floor` 0.8, `floor.ask` 0.73 | The floors the v1.0 run asked at. Keep at or below the decision floors. |
| `floor.default` 0.80 (until 2026-11-20 the commitment floor; now the cut the evaluation and scratch tallies read) | 2026-10-24, first evaluation on the full store (700 graded sentences, training draw, raw score): 0.73 gave precision 0.77 and recall 0.85; 0.80 gives 0.79 and 0.78; 0.88 would reach 0.85 at recall 0.62. Dev chose 0.80: fewer, firmer commitments. v1.0 had read 0.73 off the seed-7 grades (85 per cent precision, 59 per cent recall). |
| `floor.types` 0.7 (now 0.6 on the control panel, which holds 0.6 from its first commit, 2026-11-21), `types.multiple` true | v1.0: 85 per cent precision, 42 per cent recall (0.5 gave 82 and 54). On the commitment scale types gave 6.1 a sentence at 0.5; the fit question told the sentence is already committed gave 1.8 at 0.5 and 1.3 at 0.7. |
| `floor.pair_check` 0.58 (removed 2026-11-20) | v1.0: 85 per cent precision keeping 74 per cent of the right sides (58 per cent precision with no check). On 249 sentences the pair answer raised recall at 0.90 precision from 0.78 to 0.87. |
| `link.asset_yes` 0.67, `link.asset_top` 4 | v1.0: 85 per cent precision, 73 per cent recall on 65 graded package lines. On the first full run 479 yes answers fell at rank 4, the last asked. |
| `dashboard.package_link_min_probability` 0.7 (removed 2026-11-20; the strong link's `link.strong_yes` is the same 0.7) | Links never reached 85 per cent precision on seed 7 (AUC 0.66, 13 yes of 60): low confidence (issue #76). |
| `dashboard.commitment_link_levels` unit\|none (no longer a setting: it is in no code, SQL or control panel line in this repository) | With `asset.floor` 0.8 about half the right commitments name no asset, so `none` counts them as `(no asset)`. |
| `posterior.on` false | Every layer tried scored below the raw score at 85 per cent precision out of fold (issue #79: the layers had been fitted on band-drawn sheets without weights). On earlier held-out halves, score + vote + centroid ranked 0.885 against 0.874 for the score alone, and recall at 0.85 precision 0.81 against 0.78; a prior alone ranked 0.765. |
| `posterior.sharpness` 20, `ridge` 1.0, `pool` true | Sharpness 10 to 20 best of 2 to 160 on an earlier sheet. Ridge 1 is a normal prior of standard deviation 1 on each standardised weight. Pooled because a measure has about 40 graded rows, a type or pair side fewer. |
| `posterior.near_copy` off | Only 6 of 1,383 committed governance sentences had a neighbour in another project above 0.95 cosine. |
| `feedback.negative_weight` 0.5 | The first run's plain centroid pulled in the measure's general neighbourhood. Not set from grades; the elusion draw shows what the rounds miss. |
| `skip.max_loss` 0.01 | A 1 per cent loss cannot be vouched for with tens of graded yes: the rule of three gives 30 yes a 10 per cent bound. The report prints the bound. |
| `types.gaps` on | It was off while the first runs were tuned: re-proposing on every run cost new calls and new wording whenever a floor moved. It is on now: the proposals are capped, counted and stored, and a reply that cannot be read proposes nothing. |
| `band.ask_low` 0.5 | Nothing below a first-pass score of 0.50 was right in a trial of 40. |
| `posterior.fit_weight_power` 0 | The reporting weights span 2 to 9,000, so one heavily weighted row would decide a fit; 0 counts every row once. |
| `prepare.pdf_seconds_per_page` 3 | About three times what a page takes to read. |
| `evaluation.grader_max_tokens` 1500 | The request size of the grader trial. |

## Trials not adopted

- **Cheaper decision models** (2026-10-21, US$0.08). On 160 risk-assessment units, Jev 1.13 asked again gave its stored grade on 95 per cent; four cheaper deciders on 53 to 64 per cent, Jev 1.14 on 82 per cent. Too far from a sheet on which Jev's precision was 0.96 to swap without regrading. Gemma 4 31B on 807 graded units: precision 0.70 / 0.74 / 0.78 at recall 0.90 / 0.80 / 0.70, against Jev's 0.65 / 0.70 / 0.74, at about eight times the price.
- **A yes/no pre-filter** ("does this passage concern any digital asset?") kept 99 per cent of paragraphs graded 2 or more while sending 48 per cent on, but cost a quarter of a full asset request itself: less than the gate saves.
- **A one-choice asset question** (which asset, or none) agreed with the person as often as the thirteen graded questions (0.66 against 0.65) at 42 per cent of the cost, but gives no grade. Not taken.
- **The paragraph as context** (PR #48): on an independent sheet the sentence alone ranked better (0.76 against 0.69); with the paragraph the model graded the paragraph and doubled false positives. Yet the person, reading the paragraph, gives an asset the sentence-only question misses (issue #75): `ask.context` is the open test.
- **Splitting the measure question into three yes/no questions**: no gain (0.67 / 0.69 / 0.74 against 0.65 / 0.70 / 0.74).
- **A second pass** on committed units (one-choice asset, delivery mode, conditionality, actor), a scope question and Platt calibration: nothing decided on them; removed 2026-10-22. The second pass had cost US$1.23 against US$0.65 for the other 57,827 units.
- **Per-measure floors on P(grade 3)** read off the v5 sheet (0.3 to 0.6 by measure): sheet s2 mean precision 0.64, recall 0.81; s4 0.61 and 0.69, ranging 0.21 to 0.92 by measure. Replaced by one floor on P(2)+P(3).
- **The paragraph asset map** (every model paragraph graded, 18,834 on 70 projects, US$1.88 for nine assets): replaced by the sentence map on 2026-10-22.

## 2026-11-20 trials

Graded by models, not checked by people: read each figure as a measurement of agreement with the graders used, not as a verified precision. The thresholds of the band rule were chosen on the same 360 items they were measured on.

- **First-pass scores.** Kept sentence x measure pairs scoring 0.90 or more are 96 per cent right; those from 0.80 to 0.90 are 76 to 82 per cent right. 
- **Band rule** (held-out sample of 360 pairs): precision 0.92 to 0.96 and recall 0.41 to 0.61 by a three-grader majority; 0.86 to 0.92 and 0.48 to 0.74 under the strictest grader.
- **"Is this digital"**, asked with the paragraph as context: 96 per cent precision and 90 per cent recall on "not digital"; 2 to 3 per cent of truly digital sentences wrongly excluded. Asked of the sentence alone it wrongly excludes 10 to 12 per cent.
- **Per-measure floors** (removed 2026-11-20 with the band rule). `floor.cyber_security` 0.9: at 0.8 to 0.9 about a third of a read sample was cybersecurity (the rest citizen ID authentication, data protection reviews, generic secure services); 0.9 kept 94 of 108 projects (2026-10-27). `floor.public_institutions` 0.95: in a read sample the sentences at 0.95 and above were all on the measure, 0.90 to 0.95 mixed, 0.80 to 0.90 mostly off it; 0.95 kept 938 sentences in 119 of 146 projects before the pair checks (2026-11-14).
- **Noise in one stored score.** A stored score is one noisy draw (batches of 50): agreement between two batches is 0.96 for measures.
- **Package to asset:** precision 0.96, recall 0.71; with a second look on the band, recall 0.93.
- **Strong link** (the package asked directly about the measure): precision 0.87, recall 0.88, against 0.33 and 0.19 for the old link question read as "names the measure". The old question read as "delivers" gave links by a shared asset that were right about 15 per cent of the time, so the label for a shared-asset link is "same asset".
- **Activities** (a chat model shown a whole project x measure group): pairwise precision 0.93 for groups up to 8 sentences, 0.97 for 12 to 20, 0.78 above 20.

- **Retired (2026-11-20, one pipeline).** The pair check is gone: it removed about 3,000 above-floor pairs, of which about 80 per cent were right, and about 550 sentences lost every measure. The old commitment-to-package question is gone: read as "delivers" it was right about 15 per cent of the time. The band rule, the digital rule, the policy flag, the link strengths and the activities are the pipeline, with no switch; the per-measure floors went with them.
- **Changed (2026-11-21, the question rewrite and the commitment rule).** Read from the published run of 2026-11-21 (`wbg_v2`, read-only SQL and reading by an agent, not graded by people). (1) 1,126 sentence x measure pairs passed the band rule but were not digital (13 per cent of committed pairs), and any reader of `is_committed` alone counted them; `is_committed` now means kept (rule and digital) and `passes_measure_rule` holds the rule alone. (2) The strong link was asked only of packages with an asset, so measures such as climate governance, climate-informed siting, climate risk assessment and data classification had no strong link at all; every package is now asked, about its likeliest measures. (3) Of 40 strong links read, 34 were plainly the thing the measure needs; of same-asset links, 12 to 22 per cent were; a shared top-level component did not measurably raise that share (5 of 45 against 4 of 45) but cut the unrelated share from about 60 to 20 per cent, so links now carry a level and are ordered by it, nothing removed. (4) The activities (a chat model grouping sentences) were rejected by the owner; the commitment rule (asset type, else measure type, else paragraph) made about 4,500 commitments from 8,626 project x sentence pairs, a third of them paragraph buckets; of the 15 largest, read eight sentences each, about half were one thing and the rest mixed two or three (many on platforms with type dpi or unspecified). (5) The digital, asset and paragraph-note questions were rewritten to one plain question each on a four-grade scale, with the asset rule said once; the measure grade of the evaluation is now asked alone in the trial ruler's words.

## 2026-11-22 trial: one rule for every pair

The band rule changed: no first-pass score commits a pair on its own. From `band.low` 0.5 up, a pair is committed when the mean of its first-pass score and its context score is 0.6 or more and the chat grade is 2 or more; a missing second look is waiting, not committed. Why: on a held-back sample of 462 pairs graded by three models, lenient precision went from 0.88 to 0.85 and recall from 0.46 to 0.52; strict precision went from 0.68 to 0.63. The settings `band.keep` and `band.ask_high` and the published column `decided_by` were removed, because the rule no longer has a pair kept on its own score.

Note on `band.context`: this section gives 0.6 as the mean threshold. The control panel then moved it to 0.8 on 2026-12-01 (commit b83758e, "keep a pair at a mean score of 0.8"). This file holds no graded comparison for 0.8; the 462-pair figures above were read at 0.6.

## Definitions

- **v4** (2026-10-20): each measure defined by the intervention, never the asset, with boundaries between neighbours. Before it, climate governance graded 1,300 units committed and about 262 of 680 renewable-energy units were energy-access programmes. The first risk-assessment run had 47 of 153 committed units on the Bank's own concept-stage screening, which the word "screening" invited: a definition is a filter and is tuned like one.
- **v5**: grade 1 adds existing systems, results indicators, economic-analysis assumptions and other projects; a `boundary` column per measure. **v6** (477 graded units): grade 2 takes wording the sentence makes optional; backup power (solar as main supply excluded; precision had been about 0.2) and adaptation applications (about 0.45) tightened. **v7** (331 units, 70 links): physical hardening needs a named engineering measure on a named asset (precision had been 0.40). The v7 run (US$1.06) raised committed units from 1,164 to 2,100, mostly generic sentences; the tightened lines then tested at precision 0.65 / 0.70 / 0.74 at recall 0.90 / 0.80 / 0.70 on 807 units.
- **Taxonomy v2** (2026-10-22): definitions of at most 100 words, one 0-3 scale for assets and measures (committed technical assistance is grade 3), types as overlapping subcategories asked by the fit question. On 131 graded sentences it matched the first draft (risk assessment AUC 0.85, disaster recovery 0.98; US$0.01). The old grades predate the wording: a regrade under it is the real test.
- **Early warning** (2026-10-19): 413 committed units in 39 projects, 287 in one project's restructuring paper reporting a roll-out sentence by sentence. A measure that is itself an asset has a prevalence of 22 per cent in its pool against 4 per cent for risk assessment; "operates" counts every progress sentence; dashboards count projects, not units. Patterns found 7 of the 413, the feedback rounds 137. Results-framework rows read as prose were graded committed, which is why indicators are left out of the search (section 5).

## Corpus figures the parsing rules rest on

- **Amounts in descriptions** (release of 2026-12-01): 12 of 44,632 packages took their estimate from a money figure inside the description. Ten were not the package's estimate: two were "EUR" matched inside a word, one a figure with no currency, three a unit price, two the first lot of several, one a monthly rate and one a "million" lost to a broken word. The step was removed on 2026-12-19; the estimate is the plan's cell or the plan PDF's, or blank.

- **Parse sensitivity** (local copy): a tighter line gap changes 1.2 per cent of the model text, a looser one 3.7 per cent; without closing component tags at the section change 10,086 paragraphs would be tagged instead of 3,349; word minimum 2 or 4 splits 5.6 or 3.6 per cent of paragraphs differently, no abbreviation list 2.2 per cent.
- **70-project run**: 147 documents (65 appraisal, 13 additional financing, 69 restructuring); 52,025 paragraphs, 14,723 given to the model (7,718 narrative, 3,117 annex, 3,888 footnotes); 970 component rows; 3,349 model paragraphs with a component tag. On 64,323 units, references and fragments were 4 per cent of units and 8 per cent of labelled pools; of 312 sentences a person judged about a measure, the rules left out one and no commitment. 13,749 of 64,292 units carry a lead-in. Indicator rows: 2,064 of 8,697 prose table rows.
- **Procurement**: 2,113 plan documents from 55 projects (9 published none, 6 only empty); 131,610 package rows, 6,886 packages after grouping; component by name 5,173, number only 188, none 1,525; notices 5,909 (4,530 linked), awards 3,485 (2,495 linked). Word repair on 120 hand-checked edits: about 5 per cent wrong, 8 per cent before the fused-pair and short-half rules; "unconsultant" occurred in 149 descriptions, which is why fused pairs are split last.
- **Projects interface** (2026-10-20): version 3 held records version 2 lacked for 81 of 251 projects; the two forms disagreed on the commitment for 30 of 131 projects with both. Several restructurings cut component costs sharply (US$56.5 million to 8.1; 200 to 100) before the interface showed it.
- **Links, first full run**: 13,713 packages, 4,530 with an asset at 0.5 (3,218 of them digital systems); 98,539 commitment-package pairs asked, about one in sixteen linking at 0.5, one unit linking to 49 packages. Pairing on a shared asset group rather than a shared asset made the pairs many; the link now pairs on the asset.
- **Sentence length** (327 graded sentences, six measures): precision at 0.5 flat by length (0.83 to 0.88); recall fell only above 50 words (0.86).

## Plan PDF trial

Measured 2026-11-21 on 12 plans of 12 projects, run on a throwaway data folder with the real fetch and clean (no model). Counted per plan document, over the packages of that plan version; "disagreements" are packages where the text reading had a component and the PDF's cell names another (the text reading was kept). No value the text reading had was changed (checked by comparing the two packages tables).

| Plan | Packages | PDF rows read (matched) | Components filled | Amounts filled | Disagreements | Note |
|---|---|---|---|---|---|---|
| 40107975 | 283 | 378 (0) | 0 | 0 | | rejected by the guard: cell text scrambled |
| 40110606 | 243 | 243 (243) | 209 | 243 | 1 | |
| 40115160 | 264 | 264 (236) | 194 | 234 | 7 | |
| 40134071 | 140 | 140 (140) | 0 | 5 | 0 | Component column empty in the PDF |
| 40137886 | 122 | 124 (124) | 0 | 4 | 0 | Component column empty in the PDF |
| 40136923 | 191 | 192 (187) | 0 | 8 | 0 | components already read |
| 40032248 | 63 | 63 (63) | 51 | 0 | 0 | |
| 40121625 | 89 | 90 (90) | 0 | 2 | 0 | Component column empty in the PDF |
| 40134888 | 61 | 62 (61) | 0 | 0 | 0 | no Estimated Amount column; no component printed |
| 40112011 | 67 | 67 (67) | 43 | 0 | 0 | |
| 40130555 | 60 | 15 (15) | 0 | 0 | 0 | the extraction found 15 rows of 60 |
| 40108771 | 165 | 168 (168) | 90 | 127 | 3 | |

The first six are the plans of the trial that chose the method; the last six (different regions, approval years 2020 to 2024, chosen for many packages without a component) were not seen before. Across the 12 plans, 575 packages gained a component and 599 an estimated amount. Reading takes about one second a page, once per PDF (the rows are cached by checksum); a re-run with nothing new gave a byte-identical `packages.csv`.

## 2026-11-21 reading: kept sentences with no type

In the published run of 2026-11-21 (read from the tables, not graded by people), 4,777 kept sentences had no type: between 22 and 72 per cent of a measure's kept sentences. Every one had been asked every type of its measure; about half had a best type score between 0.3 and 0.6, the rest below 0.3. This is the reading the type loop (`types.place_types`, `docs/method/measures.md`) was built on. Today's count is the `measure_findings` rows that are kept with no type.

## 2026-12-19 names and orders the dashboards document used to carry

Moved out of `docs/method/dashboards.md`, which describes what is true now.

- The view `commitment_summary` was called `commitments` until 2026-11-21; that name is now the rule's table.
- `commitment_detail` was `activities` and `commitment_sentences_detail` was `activity_sentences`.
- A package's strength under a family, measure or instrument filter was, before 2026-11-30, the package's best over all its links, so a package could be shown as naming a measure it only shared an asset with. It is now taken over the links in view.
- `is_upcoming()` counted a package overdue for years as upcoming; it was retired on 2026-12-19.
- The page frame `lists.commitments` now holds the rule's commitments.
