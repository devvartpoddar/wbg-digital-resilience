# Reading the published data

Schema `wbg` is what the app reads, rebuilt by every publish; `wbg_store` is the record (answers, grades, fits, spend). On the box, query them with `psql postgresql:///work` or psycopg from the Python `AGENTS.md` names; anywhere else, with the Raven `sql_query` tool (read-only, one statement a call, 30 s limit, 500 rows). Every query here is a pattern: put in the measure, country or project, and read the numbers fresh. The column lists are in `docs/method/dashboards.md` and `docs/method/postgres.md`; `information_schema.columns` (or `pg_attribute` for the materialised views) gives them live.

## Contents

1. Which table answers what
2. The brief
3. Query patterns
4. Traps

## 1. Which table answers what

| Table or view | One row per | Use it for |
|---|---|---|
| `data_as_of` | the release loaded | which code and data release the answer is about; say it in a report |
| `labels` | label (`label_set`, `label_id`); `family` is null for the asset map (`label_set = 'assets'`) | the measures and assets, their names, definitions, families, whether active |
| `measure_types` | measure x type | the types inside each measure, with definitions (ids starting `OTH.`, short for "other", are proposed by the model) |
| `measure_summary` | measure | counts per measure, and its precision and recall with `graded_scope` and `graded_units` |
| `project_header`, `project_info`, `projects` | project | name, country (`country_code` ISO alpha-2), region, `cohort_set`, sector, status, approval year, amount; `projects.managing_unit` and `practice` are the route to the Task Team Leader (TTL), the staff member leading the project |
| `project_assets` | project x asset | which assets a project finances, with the best probability |
| `commitment_summary` (stored but for `status` and `next_date`, which are as of today) | commitment, with the dashboards' filters applied | the commitments the app shows: place, measure, family, instrument, key, label, asset and type, counts, `strongest_p`, `linked_packages`, `best_link_level`, `status`, `next_date` |
| `commitments` | commitment, every one the rule made | only when you need what the dashboards filter out |
| `commitment_sentences` | commitment x distinct sentence | the evidence: text, posterior, firmness, document, `page_number`, `pdf_url` |
| `commitment_package_status` (stored but for `package_status` and `next_date`, which are as of today) | commitment x linked package | what is linked and when it comes: `strength`, `level`, `level_rank`, the two flags, `package_status`, `next_date`, amount |
| `packages_with_commitments` | package | a package's view: the measures and commitments linked to it, best level |
| `package_status`, `upcoming_packages` | package | where a package stands and its next date; `upcoming_packages` is those still ahead |
| `measure_findings_in_context` | sentence x measure scored | below the commitment: every scored sentence, `is_committed`, `posterior_probability`, `route`, `feedback_round`, `template_wording_share`; `passes_measure_rule`, `score_first` and `score_context` are on `measure_findings`, not on this view |
| `not_digital_findings` | sentence that passed the band rule but not the digital question | why a measure's hits were dropped |
| `measure_overlap` | pair of measures | how many kept sentences two measures share |
| `paragraphs`, `paragraphs_with_document` | paragraph (`project_ids` is an array) | free word search over the corpus |
| `scratch_sets` and `scores` (kind `scratch`) | scratch measure tried; its scores | what `try` found |
| `wbg_store.spend` | step x payment | what was spent, by `stage` and `at` |

## 2. The brief

When `./wbg_portfolio status` is not available:

```sql
select (select release_id||' @ '||left(commit,7)||' loaded '||loaded_at::date from wbg.data_as_of) release,
       (select count(*) from wbg.labels where is_active and family is not null) active_measures,
       (select count(*) from wbg.commitment_summary) commitments,
       (select count(distinct project_id) from wbg.commitment_summary) projects_with_commitments,
       (select count(*) from wbg.projects) cohort_projects,
       (select round(sum(cost_usd)::numeric,2) from wbg_store.spend) spend_all,
       (select round(sum(cost_usd)::numeric,2) from wbg_store.spend where at > now() - interval '7 days') spend_7d,
       (select count(*) from wbg.scratch_sets) scratch_tried
```

## 3. Query patterns

**The measures** (never assume the list):

```sql
select label_set, measure_name, family, commitments, projects, graded_scope, graded_units, precision, recall
from wbg.measure_summary order by family, label_set
```

**Is a topic already a measure or a type?**

```sql
select 'measure' kind, label_set, label_id id, label_name name from wbg.labels
where label_name ~* '\mheat' or definition ~* '\mheat'
union all
select 'type', label_set, type_id, type_name from wbg.measure_types
where type_name ~* '\mheat' or definition ~* '\mheat'
```

A type hit means the measure's commitments of that type already answer the question: count them in `commitment_summary` by `type_id`, or by `type_ids` (an array of every type its sentences carry).

**Commitments in a place, by project** (swap the filter for `region ilike '%africa%'`, `family = 'cloud_data'`, `cohort_set = 'sectoral'`, a `label_set`):

```sql
select project_id, project_name, measure_name, count(*) commitments,
       count(*) filter (where commitment_key <> 'paragraph') keyed,
       max(strongest_p) strongest_p, sum(linked_packages) linked_packages
from wbg.commitment_summary
where country_code = 'KE'
group by 1, 2, 3 order by keyed desc, commitments desc
```

**The evidence for a commitment** (quote with the page link):

```sql
select text, posterior_probability, firmness, document_kind, page_number, pdf_url
from wbg.commitment_sentences
where commitment_id = '<id>'
order by posterior_probability desc
```

**What is coming up against commitments** (who to talk to, and when):

```sql
select s.project_id, s.project_name, p.package_id, p.package_status,
       p.next_date, p.notice_deadline, p.due_date,
       p.description_clean, p.estimated_amount_usd,
       min(p.level_rank) best_level_rank, string_agg(distinct s.measure_name, '; ') measures,
       count(distinct s.commitment_id) commitments
from wbg.commitment_summary s
join wbg.commitment_package_status p using (commitment_id)
where s.country_code = 'KE'
  and p.package_status in ('Planned', 'Tendered') and p.next_date is not null
  and not p.package_cancelled and not p.package_generic
group by 1, 2, 3, 4, 5, 6, 7, 8, 9
order by best_level_rank, p.next_date
```

One package often serves several commitments, so this groups by package. Drop the grouping (and add `s.commitment_label`, `p.level`) to see each commitment a package serves. For a Tendered package `next_date` is the bid deadline and `due_date` the contract date; for a Planned one they are the same. Join `wbg.projects` for `managing_unit`.

**One project at a glance**:

```sql
select h.project_name, h.country_name, h.cohort_set, h.status, h.approval_fy, h.commitment_usd_m,
       a.asset_name, a.best_probability
from wbg.project_header h left join wbg.project_assets a using (project_id)
where h.project_id = 'P170941'
```

**Words in the corpus, before any scratch measure** (free; a whole-word regular expression, `\m` and `\M` are word edges):

```sql
select h.project_id, h.project_name, h.country_name, h.cohort_set, count(*) paragraphs
from (select unnest(p.project_ids) project_id from wbg.paragraphs p
      where p.text ~* '\m(heat ?waves?|extreme heat)\M') x
join wbg.project_header h using (project_id)
group by 1, 2, 3, 4 order by paragraphs desc
```

A word count says a topic is mentioned, not committed to. Read a few paragraphs (`paragraphs_with_document` gives the document and pages) before saying what they show, and say it is a word search.

**Why a measure looks noisy**: `measure_overlap` for a pair that shares most of its sentences; `not_digital_findings` for what the digital question dropped; in `measure_findings_in_context`, `route` and `feedback_round` say how a sentence was found, and `template_wording_share` flags boilerplate.

**Spend this week, by step**:

```sql
select stage, round(sum(cost_usd)::numeric, 2) usd, count(*) payments
from wbg_store.spend where at > now() - interval '7 days'
group by 1 order by 2 desc
```

## 4. Traps

- **Upcoming.** Two words, so say which. The stage "Coming up" (`wbg.package_stage(package_status)`) is Overdue, Planned or Tendered. What is still ahead, the list to act on, is `wbg.is_still_ahead(package_status, next_date)`: Planned or Tendered with a `next_date`; the view `upcoming_packages` holds those packages. A package planned years ago that never moved is Overdue, not still ahead.
- **Quality figures.** A measure with `graded_scope = 'overall'` shows the overall holdout figure, not its own. Say so, or quote only the measures with their own, always with `graded_units`. The graders are models, not a person.
- **Dates.** `next_date` means different things by status (bid deadline when Tendered, due date when Planned); `planned_date` is the plan's first date and can be years stale. Say which date you show.
- **Paragraph buckets.** `commitment_key = 'paragraph'` rows are leftovers grouped by paragraph; count them apart from keyed commitments.
- **Double counting.** A sentence with two assets or two types is in two commitments, and a paragraph in two projects gives its sentences to both. Count distinct sentences from `commitment_sentences`, not sums of `sentences`.
- **Which table.** `commitment_summary` has the dashboards' filters (investment project financing only); `commitments` has every commitment. Use the summary to match the app.
- **Same asset is not delivery.** Links at level 4 and 5 share an asset only. A signed or completed contract is not delivery either.
- **Regional projects.** `country_name` can be a region ("Western and Central Africa"); `is_regional` marks them.
- **Wrong place, odd rows.** If a row looks wrong (a package under another country's project, a date decades out), report it as a possible data issue with its ids; do not fix it or drop it silently.
