"""What a download holds: the detail lists of src/wbg_portfolio/reader/lists.py under the page's
filters, at one of four levels (project, commitment, sentence, package), each column named and
explained in the notes sheet (docs/method/dashboards.md). Read only."""
import pandas as pd

from wbg_portfolio.reader import lists


_PACKAGE_ONLY = ("status", "strength", "package_id")    # no meaning for a commitment or a sentence
SEPARATOR = "; "          # between the values of a column that holds several (ids, names)

# The three statements that go with every output (docs/methodology.md).
STATEMENTS = (
    "A commitment in an appraisal document is design intent, not delivery.",
    "Nothing here is causal.",
    "The pipeline misses real commitments and the miss rate is not known.",
)


# ---------------------------------------------------------------- downloads

# Each level's columns, fixed whatever the filters: (column, where it comes from in the frame the
# level is made of, what it means). project_flags and project are made by one query of their own.
_COMMITMENT_DOWNLOAD = [
    ("commitment_id", "commitment_id", "The commitment's id (stable between publishes)."),
    ("project_id", "project_id", "The World Bank project's id."),
    ("project_name", "project_name", "The project's name."),
    ("country_name", "country_name", "The project's country ('(record pending)' where the record is missing)."),
    ("region", "region", "The project's World Bank region."),
    ("approval_fiscal_year", "approval_fiscal_year", "World Bank fiscal year of Board approval."),
    ("family", "family", "The measure's family (several are joined with |)."),
    ("measure_id", "label_set", "The measure's id."),
    ("measure_name", "measure_name", "The measure's name."),
    ("commitment", "commitment_label", "What the commitment is grouped by: the asset and its type, the measure type, or 'Sentences of one paragraph'."),
    ("grouped_by", "commitment_key", "asset_type (an investment: one commitment per asset type), type (a policy, or an investment with no asset: one per measure type) or paragraph (sentences with nothing else to group them by; a bucket, not a finding)."),
    ("instrument", "instrument", "investment (the project builds, buys or runs something) or policy (a law, strategy, standard or plan); the model's reading of the commitment's sentences. A policy sentence about an asset carries that asset."),
    ("asset", "asset_column", "The asset when there is one (two joined with +); else 'none'. Policy is not an asset, but a policy sentence can be about an asset and then carries it: see instrument."),
    ("asset_id", "asset_id", "The main asset's id: the commitment's own asset, else the one most of its sentences name."),
    ("asset_name", "asset_name", "The main asset's name."),
    ("asset_type_id", "subtype_id", "The main asset's type, id."),
    ("asset_type_name", "subtype_name", "The main asset's type, name."),
    ("second_asset_name", "asset2_name", "A second asset its sentences name, if any."),
    ("second_asset_type_name", "subtype2_name", "The second asset's type."),
    ("type_ids", "type_ids", "The types of the commitment's sentences (ids, joined with ';'); empty when none. An id starting OTH. is a type the chat model proposed from sentences no listed type reaches; it is used as soon as it is stored, and no person approves it first."),
    ("type_names", "type_names", "The same types by name."),
    ("has_proposed_type", "has_proposed_type", "True when one of the types is a proposed OTH. type."),
    ("component_number", "component_number", "The project component its sentences sit under, as the document numbers it."),
    ("component_name", "component_name", "That component's name."),
    ("sentences", "n_sentences", "How many distinct sentences the commitment has: a sentence printed word for word in several documents counts once (the sentence download lists each copy)."),
    ("paragraphs", "n_paragraphs", "How many paragraphs they sit in."),
    ("documents", "n_documents", "How many documents they come from."),
    ("first_document_date", "first_document_date", "Disclosure date of the earliest document with one of its sentences."),
    ("packages_linked", "linked_packages", "Procurement packages of the project linked to its sentences (at any level)."),
    ("packages_linked_strongly", "strong_packages", "Of those, packages whose own description is about the measure."),
    ("next_package_date", "next_package_date", "The soonest date to act on among linked packages still to come."),
    ("best_link_level", "best_link_level", "The best level among its links: strong (a package names the measure), type_and_component, type, component (the same asset and component), asset (the same asset only). Only strong says the package is about the measure."),
]
_SENTENCE_DOWNLOAD = [
    ("commitment_id", "commitment_id", "The commitment the sentence belongs to."),
    ("project_id", "project_id", "The World Bank project's id."),
    ("project_name", "project_name", "The project's name."),
    ("country_name", "country_name", "The project's country."),
    ("region", "region", "The project's World Bank region."),
    ("measure_id", "label_set", "The measure's id."),
    ("measure_name", "measure_name", "The measure's name."),
    ("commitment", "commitment_label", "What the commitment is grouped by."),
    ("grouped_by", "commitment_key", "asset_type, type or paragraph: see the commitment level."),
    ("instrument", "instrument", "The commitment's instrument (investment or policy)."),
    ("asset", "asset_column", "The commitment's asset: the asset, else 'none'. Policy is not an asset, but a policy sentence can be about an asset and then carries it: see instrument."),
    ("sentence_id", "unit_id", "The sentence's id."),
    ("sentence", "text", "The sentence as the document prints it (with its list lead-in where it is an item)."),
    ("document_kind", "document_kind", "pad, additional_financing, restructuring or project_paper_other."),
    ("document_date", "document_date", "The document's disclosure date."),
    ("page", "page_number", "The PDF page the sentence starts on."),
    ("page_link", "pdf_url", "Link to the document at that page."),
    ("section", "section_title", "The section the sentence sits in."),
    ("component_number", "component_number", "The component it sits under."),
    ("component_name", "component_name", "That component's name."),
    ("asset_name", "asset_name", "The sentence's own best asset."),
    ("asset_type_name", "subtype_name", "That asset's type."),
    ("type_ids", "type_ids", "The sentence's types (ids, joined with ';')."),
    ("type_names", "type_names", "The sentence's types by name."),
    ("score_first", "score_first", "The decision model's probability that the sentence is graded 2 or 3 (the project may finance it, or explicitly does), asked alone. Grade 2 counts: a kept sentence is planned or committed."),
    ("score_context", "score_context", "The same with the paragraph beside the sentence; empty unless asked."),
    ("second_grade", "second_grade", "The chat model's grade 0 to 3; empty unless asked."),
    ("probability", "posterior_probability", "The probability every decision reads."),
]
_PACKAGE_DOWNLOAD = [
    ("package_id", "package_id", "The package's id."),
    ("package_number", "package_number", "The borrower's reference number for the package."),
    ("project_id", "project_id", "The World Bank project's id."),
    ("project_name", "project_name", "The project's name."),
    ("country_name", "country_name", "The project's country."),
    ("region", "region", "The project's World Bank region."),
    ("description", "description", "The plan's description, cleaned."),
    ("component_number", "component_number", "The component the plan names."),
    ("component_name", "component_name", "That component's name."),
    ("category", "category", "goods, works, consultant_services, non_consulting_services or unknown."),
    ("method_code", "method_code", "The procurement method code."),
    ("method_name", "method_name", "The procurement method in words."),
    ("market_approach", "market_approach", "Open - National, Limited - International, Direct, as printed."),
    ("estimated_amount_usd", "estimated_amount_usd", "The plan's estimate, US$."),
    ("actual_amount_usd", "actual_amount_usd", "The plan's actual amount, US$."),
    ("contract_amount_usd", "contract_amount_usd", "The signed contract's total, US$."),
    ("planned_date", "planned_date", "The planned date the plan records."),
    ("revised_date", "revised_date", "The revised date the plan records."),
    ("notice_date", "notice_date", "Publication date of the latest linked notice."),
    ("notice_deadline", "notice_deadline", "That notice's bid deadline."),
    ("signed_date", "signed_date", "Date the contract was signed."),
    ("supplier", "supplier", "The supplier of the signed contract."),
    ("supplier_country", "supplier_country", "The supplier's country."),
    ("plan_document_id", "plan_document_id", "The newest plan version that lists the package."),
    ("plan_disclosure_date", "plan_disclosure_date", "That plan's disclosure date."),
    ("package_status", "package_status", "Where the package stands (Planned, Overdue, Tendered, Contract signed, ...). A past date is what the plan records, not evidence of delay."),
    ("next_date", "next_date", "The date to act on, set only while the package is still to come."),
    ("link_strength", "link_strength", "strong (the package, asked alone, is about a measure) or asset (only a shared asset)."),
    ("link_level", "link_level", "The best level of its links: strong, type_and_component, type, component or asset (same asset only)."),
    ("cancelled", "is_cancelled", "True when the plan status is Canceled or Terminated (the same rule as the Cancelled stage)."),
    ("generic", "is_generic", "True when the description is about running the project (project management, audit, vehicles, office furniture, workshops, per diem, accounting, salaries) and names no digital thing (an information system, software, a data centre, SCADA, a platform, a network and the like). A flag, never a cut."),
    ("measures_named", "measure_names", "The measures its strong links name (joined with ';')."),
    ("measures_linked", "linked_measure_names", "Every measure it is linked to, by naming it or by a shared asset (joined with ';')."),
    ("asset_names", "asset_names", "The assets the package is for, best first (joined with ';')."),
    ("asset_type_ids", "asset_type_ids", "Their types (joined with ';')."),
    ("commitments", "commitment_labels", "The commitments it serves (joined with ';')."),
    ("commitments_served", "n_commitments", "How many commitments it serves."),
]
_PROJECT_FACTS = [
    ("project_id", "The World Bank project's id."),
    ("project_name", "The project's name."),
    ("country_name", "The project's country."),
    ("country_code", "ISO 3166 country code (empty for a regional project)."),
    ("region", "The project's World Bank region."),
    ("approval_fiscal_year", "World Bank fiscal year of Board approval."),
]
_PROJECT_COLUMNS = _PROJECT_FACTS + [
    ("status", "The project's status in the projects interface."),
    ("closing_date", "The project's closing date."),
    ("commitment_usd_millions", "Total Bank commitment, US$ millions, from the projects interface."),
    ("practice", "The Global Practice leading the project."),
    ("documents_read", "Appraisal documents read for the project."),
    ("measures", "Measures with at least one commitment in the project (within the family and filters)."),
    ("commitments", "Commitments (within the family and filters), paragraph groups included: keyed_commitments plus paragraph_groups."),
    ("keyed_commitments", "Of those, commitments grouped by an asset type or a measure type."),
    ("paragraph_groups", "Of those, paragraph groups: sentences with nothing else to group them by (a bucket, not a finding)."),
    ("investment", "Of those, commitments whose instrument is investment."),
    ("policy", "Of those, commitments whose instrument is policy."),
    ("assets", "Distinct assets its commitments name."),
    ("packages_linked", "Distinct procurement packages linked to those commitments."),
    ("next_package_date", "The soonest date to act on among those packages still to come."),
]
DOWNLOAD_LEVELS = ("project_flags", "project", "commitment", "sentence", "package")
_DOWNLOAD_SPEC = {"commitment": _COMMITMENT_DOWNLOAD, "sentence": _SENTENCE_DOWNLOAD,
                  "package": _PACKAGE_DOWNLOAD}


def _project_frame(q, family, filters, cohort=None):
    """Projects with their facts, counts and the measures they have: one query for the levels
    project and project_flags. A filter on measure, type, asset, asset type, instrument or key keeps
    the projects with a commitment that meets it, and the counts are of those commitments."""
    p = lists.commitment_params(family, filters, cohort)
    p.update(investment=lists.INVESTMENT, policy=lists.POLICY)
    p["restrict"] = any(p[k] for k in ("measure", "type", "asset", "asset_type", "instrument", "key",
                                       "commitment_id"))
    df = lists.numbers(q(lists.sql("WITH" + lists.COMMITMENT_CTES + """,
        sel AS (SELECT x.* FROM x WHERE""" + lists.COMMITMENT_WHERE + """),
        fm AS (SELECT array_agg(label_set ORDER BY label_set) AS ids FROM (
                 SELECT DISTINCT label_set FROM wbg.labels
                 WHERE label_set <> 'assets' AND is_active
                   AND (%(family)s::text IS NULL OR %(family)s::text = ANY (string_to_array(family, '|')))
               ) m),
        b AS (
          SELECT h.project_id, h.project_name, h.country_name, h.country_code, h.region,
                 h.approval_fiscal_year, h.status, h.closing_date,
                 h.commitment_usd_m AS commitment_usd_millions, i.practice, h.documents_read
          FROM wbg.project_header h
          JOIN wbg.project_info i ON i.project_id = h.project_id
          JOIN wbg.counted_projects cp ON cp.project_id = h.project_id
          WHERE (%(cohort)s::text IS NULL OR i.cohort_set = %(cohort)s::text)
            AND (%(project)s::text[] IS NULL OR h.project_id = ANY (%(project)s::text[]))
            AND (%(country)s::text[] IS NULL OR h.country_name = ANY (%(country)s::text[])
                 OR h.country_code = ANY (%(country)s::text[]))
            AND (%(region)s::text[] IS NULL OR h.region = ANY (%(region)s::text[]))
            AND (NOT %(restrict)s OR EXISTS (SELECT 1 FROM sel s WHERE s.project_id = h.project_id)))
        SELECT b.*,
               (SELECT count(DISTINCT s.label_set) FROM sel s WHERE s.project_id = b.project_id) AS measures,
               (SELECT count(*) FROM sel s WHERE s.project_id = b.project_id) AS commitments,
               (SELECT count(*) FROM sel s WHERE s.project_id = b.project_id AND s.commitment_key <> 'paragraph')
                 AS keyed_commitments,
               (SELECT count(*) FROM sel s WHERE s.project_id = b.project_id AND s.commitment_key = 'paragraph')
                 AS paragraph_groups,
               (SELECT count(*) FROM sel s WHERE s.project_id = b.project_id AND s.instrument = %(investment)s)
                 AS investment,
               (SELECT count(*) FROM sel s WHERE s.project_id = b.project_id AND s.instrument = %(policy)s)
                 AS policy,
               (SELECT count(DISTINCT a) FROM sel s, unnest(s.asset_arr) a WHERE s.project_id = b.project_id)
                 AS assets,
               (SELECT count(DISTINCT pk) FROM sel s, unnest(s.package_arr) pk WHERE s.project_id = b.project_id)
                 AS packages_linked,
               (SELECT min(s.next_package_date) FROM sel s WHERE s.project_id = b.project_id)
                 AS next_package_date,
               (SELECT array_agg(DISTINCT s.label_set) FROM sel s WHERE s.project_id = b.project_id)
                 AS measures_present,
               fm.ids AS family_measures
        FROM fm LEFT JOIN b ON true
        ORDER BY b.project_name, b.project_id"""), p))
    # one row with no project when there is none: it still carries the family's measures
    ids = list(df["family_measures"].iloc[0]) if len(df) and df["family_measures"].iloc[0] is not None else []
    df = df[df["project_id"].notna()].reset_index(drop=True)
    df.attrs["family_measures"] = ids
    return df


def download(q, level, family=None, *, cohort=None, **filters):
    """A frame to hand to a person as a sheet: fixed, plainly named columns for each level
    (filters choose rows, never columns). level is one of 'project_flags', 'project', 'commitment',
    'sentence', 'package'; family and the filters are those of commitment_detail() (for 'package', of
    packages_detail()). Columns: DOWNLOAD_COLUMNS[level] (project_flags: the project columns
    project_id, project_name, country_name, country_code, region, approval_fiscal_year, then one
    1/0 column per measure of the family, named by the measure's id, 1 where the project has at
    least one commitment of that measure within the filters). The meaning of every column and the
    standing statements are in download_notes()."""
    if level not in DOWNLOAD_LEVELS:
        raise ValueError(f"level must be one of {', '.join(DOWNLOAD_LEVELS)}")
    if level != "package":
        bad = [k for k in _PACKAGE_ONLY if k in filters]
        if bad:
            raise TypeError(f"filter {', '.join(bad)} is of packages: use it with level 'package'")
    if level in ("project_flags", "project"):
        df = _project_frame(q, family, filters, cohort)
        if level == "project":
            return df[[c for c, _ in _PROJECT_COLUMNS]].reset_index(drop=True)
        out = df[[c for c, _ in _PROJECT_FACTS]].copy()
        for m in df.attrs["family_measures"]:
            out[m] = df["measures_present"].map(lambda have, m=m: int(isinstance(have, list) and m in have))
        return out.reset_index(drop=True)
    if level == "commitment":
        src = lists.commitment_detail(q, family, cohort=cohort, **filters)
    elif level == "sentence":
        src = lists.commitment_sentences_detail(q, None, family, cohort=cohort, **filters)
    else:
        src = lists.packages_detail(q, family, cohort=cohort, **filters)
    spec = _DOWNLOAD_SPEC[level]
    out = src[[s for _, s, _ in spec]].copy()
    out.columns = [c for c, _, _ in spec]
    return out.reset_index(drop=True)


DOWNLOAD_COLUMNS = {
    "project_flags": [c for c, _ in _PROJECT_FACTS],       # then one column per measure
    "project": [c for c, _ in _PROJECT_COLUMNS],
    **{k: [c for c, _, _ in v] for k, v in _DOWNLOAD_SPEC.items()},
}


def download_notes(q, level, family=None, filters=None):
    """The rows of a notes sheet to go with download(): one frame of section, item, text.
    Sections: 'Level' (what a row is), 'Column' (each column and what it means), 'Measure'
    (each measure of the family and its definition), 'Data date' (when the data was loaded and
    last fetched), 'Filter' (the family and filters applied, or 'none'), 'Statement' (the three
    standing statements of docs/methodology.md). filters is the dict of filters given to
    download()."""
    if level not in DOWNLOAD_LEVELS:
        raise ValueError(f"level must be one of {', '.join(DOWNLOAD_LEVELS)}")
    filters = {k: v for k, v in (filters or {}).items() if v not in (None, [], "")}
    db_rows = q(lists.sql("""
        SELECT 'Measure' AS section, label_set AS item,
               label_name || ' (' || coalesce(nullif(family, ''), 'no family') || '): ' || definition AS text
        FROM (SELECT DISTINCT ON (label_set) label_set, label_name, family, definition
              FROM wbg.labels WHERE label_set <> 'assets' AND is_active ORDER BY label_set, label_id) m
        WHERE %(family)s::text IS NULL OR %(family)s::text = ANY (string_to_array(m.family, '|'))
        UNION ALL
        SELECT 'Data date', 'loaded', to_char(loaded_at, 'YYYY-MM-DD') FROM wbg.data_as_of
        UNION ALL
        SELECT 'Data date', 'appraisal documents last fetched', appraisal_fetched_date::text FROM wbg.data_as_of
        UNION ALL
        SELECT 'Data date', 'procurement records last fetched', procurement_fetched_date::text FROM wbg.data_as_of
        UNION ALL
        SELECT 'Data date', 'projects last fetched', projects_fetched_date::text FROM wbg.data_as_of
        ORDER BY 1, 2"""), {"family": family})
    rows = [("Level", level, {"project_flags": "One row per project; a column per measure, 1 when the project has a commitment of that measure.",
                              "project": "One row per project with its facts and counts.",
                              "commitment": "One row per commitment: a project's kept sentences for a measure, grouped by asset type (investment), by measure type (policy, or an investment with no asset), else by paragraph.",
                              "sentence": "One row per sentence of a commitment.",
                              "package": "One row per procurement package linked to a commitment."}[level])]
    if level == "project_flags":
        rows += [("Column", c, m) for c, m in _PROJECT_FACTS]
        rows += [("Column", r["item"], "1 if the project has at least one commitment for measure: " + r["text"] + ". Else 0.")
                 for _, r in db_rows[db_rows["section"] == "Measure"].iterrows()]
    elif level == "project":
        rows += [("Column", c, m) for c, m in _PROJECT_COLUMNS]
    else:
        rows += [("Column", c, m) for c, _, m in _DOWNLOAD_SPEC[level]]
    rows += [(r["section"], r["item"], r["text"]) for _, r in db_rows.iterrows()]
    applied = ([("family", family)] if family else []) + sorted(filters.items())
    rows += [("Filter", k, SEPARATOR.join(v) if isinstance(v, (list, tuple)) else str(v)) for k, v in applied] \
        or [("Filter", "none", "Every row of the dashboard's scope.")]
    rows += [("Statement", str(i + 1), s) for i, s in enumerate(STATEMENTS)]
    return pd.DataFrame(rows, columns=["section", "item", "text"])
