# Appraisal documents

Part of the method (`docs/methodology.md` is the index). Measured results and trials: `docs/method/history.md`.

## 2. Appraisal documents

### 2.1 Fetch (`src/wbg_portfolio/fetch/documents.py`)

1. For each included project, list its Project Appraisal Documents (PADs) and Project Papers.
2. Label `kind` from type and title: `pad`; `additional_financing` (a Project Paper whose title says so); `restructuring`; otherwise `project_paper_other`.
3. Download the PDF (section 1 gives the checks). A document with no PDF, or no whole PDF, is noted in the report and left out.
4. `data/raw/documents.csv` has one row per document: id, all projects it serves (joined with "|"), type, kind, title, disclosure date, language, `fetched_at`, PDF address, size, SHA-256. A project not listed on this run keeps its earlier rows, so a partial run never shrinks the corpus.

### 2.2 Read the PDF (`src/wbg_portfolio/prepare/pdf_layout.py`)

Each PDF is read by layout with pdfplumber. Every threshold is relative to the document's own body type size and line spacing, so no rule depends on one template; the thresholds are named constants in `prepare/pdf_layout.py` and `prepare/text_rules.py`.

The result is cached (`data/appraisal/cache/`) against the PDF's SHA-256 and the **parser version** (`layout_cache.parser_version`, `src/wbg_portfolio/prepare/layout_cache.py`): `layout_cache.PARSER`, a hash of those named constants, and the pdfplumber and pdfminer versions. A changed constant or library re-reads every PDF once; other code edits do not. The version is recorded on every paragraph row.

**Page by page**

1. Drop characters set at an angle (the margin disclosure stamp) and characters drawn wholly off the page.
2. Read lines with position, size, bold and italic; drop a line made only of characters under 6 points.
3. Keep every line as given: the raw text, `data/raw/pdf_text/{doc_id}.txt` (form feed between pages).
4. In each line: remove footnote markers (a digit, comma or asterisk under 80 per cent of the line's size and raised above the baseline; CO2 stays, as does the number a footnote opens with); turn symbol-font bullets into "•"; fold characters (2.4); remove hidden template codes (capitals joined by underscores); collapse spaces.
5. Find ruled tables, ignoring a frame covering 80 per cent or more of the page.

**Across the document**

6. Body size is the size most characters use; full-line width is measured per page.
7. A running header or footer recurs at the same height (4-point bins) with the same letters (spaces and digits ignored) on at least 30 per cent of pages and at least 3; it is removed. Also removed: page numbers ("Page 3 of 40"), classification banners, dated footers, template-code lines, and contents lines (dot leaders and a page number, or a heading followed by a bare page number).
8. **Footnotes** are the unbroken run of lines at a page's foot set under 93 per cent of body size and no larger than the run's smallest numbered line plus 0.5 point, so an annex set a point smaller than body keeps its text. Where the run reaches the upper half of the page, footnotes start after the last gap wider than twice the run's line step that a numbered line follows. A run with no numbered line is a footnote carried from the page before only if it is at most 8 lines with body text above; otherwise it is body. Each page's footnote numbers are recorded.
9. A number run onto a word ("hoped44") is removed when this or the next page's footnotes define it. A number after a capital (IDA19, FY01) or after a word with a capital past its first letter (IPv6, GovNet2) is kept.

**Labelling a line**

10. *Table row*: its middle is within a ruled table's height and at least 90 per cent of its width within the table's; a bullet hung left of the ruling does not exclude it.
11. *Footnote*: in the footnote run.
12. *Heading*: bold, italic or 0.5 point above body size; at most 14 words; not ending in . ; , or :; under 80 per cent of a full line. A unit opening "Component", "Sub-component", "Figure", "Table", "Box", "Map" or "Chart" plus a number or capital, at most 30 words and not ending in . or ;, is also a heading. Headings serve as the caption of a table that follows within a page.
13. *Body*: the rest.

**Grouping lines into paragraphs**

14. A body line continues the paragraph above when it follows at normal spacing on the same page (up to 1.45 times the median, `LINE_GAP`); or the paragraph had not finished its sentence and the page turned; or it had not and the line opens in lower case and either a table, heading or footnote came between or it sits within three line spacings (`LOOSE_GAP`).
15. A bullet glyph always opens a block. A paragraph number ("23.") or enumerator ("(ii)", "a)", "3)") does so only when the text before ended at a stopping point (. : ; ! ? or closing bracket or quote, or "and"/"or"); a wrapped "sub-part (ii) above" stays whole, and so does the next enumerator of a list begun inline.
    A list item joins the paragraph above on a line of its own (its lead-in gives it meaning), across a page turn and footnotes but not past a heading, caption or table; its bullet is removed. A paragraph is its lead-in and all items.
16. A hyphen at a line end is dropped when the document uses the whole word elsewhere, otherwise kept ("climate-resilient"). A footnote line not opening with a number continues the footnote above; the opening number is removed.

**Finishing a unit**

17. A unit opening with a list item and having no paragraph to join is marked `list_item`.
18. Every web address (including pieces a line break left after a space) becomes "[link]". A unit with no letter or digit is dropped.
19. Sections: "II. PROJECT DESCRIPTION" opens a top-level section; "ANNEX 2: ..." an annex (only after the first top-level section, so the contents page cannot); "B. Project Components" a sub-section. Some files set every title in the body font under an anonymous font name ("CIDFont+F3"), so bold cannot be read; there a capitalised "II. PROJECT DESCRIPTION" is still a title, and the lettered titles after it count as headings only in order (A, then B, then C; a numeral title starts the run again) when short and not ending in punctuation (`pdf_layout._section_title`). Without this the whole document had no sections and its project description was read as front matter. Each unit records its section path ("II.B") and title.
20. Block: `heading`; `frontmatter` (before the first top-level section); `narrative`; `annex` (body in an annex); `footnote`; `table` (a table row, or a body unit that reads as a flattened table: at least 6 tokens, and 35 per cent or more figures or 20 per cent or more digit characters, and under 45 per cent words over three letters; before the first top-level section it is front matter).
21. Each unit records its pages and its stretch of raw text (`raw_start`, `raw_end`).

### 2.3 Tables (`pdf_layout._clean_table`)

1. Wrapped cells are joined (hyphen-broken words mended as in prose); template text and all-empty columns are removed.
2. The header is the first row of two or more labels that a later row answers with a figure. Single-cell rows above are titles; the last is the caption. A table without a title takes the last heading on its page or the one before, unless body prose of more than six words followed that heading (then it opened a section, not the table).
3. A row of small numbers under the header is a sub-header ("Intermediate Targets" over "1 2" gives "Intermediate Targets 1", "... 2"). A header repeated mid-table starts a new segment captioned by the title before it.
4. A table ruled only around its edge gives one row per printed line, label fragments and figures regrouped.
5. A table continuing without its header borrows the previous page's when the column count matches and it starts within the first three kept lines.
6. Each row is one unit: "Caption — Header: value · Header: value", or cells joined with " | " when no header.

Tables are kept for reading; they are not given to the model or quality-reviewed.

### 2.4 Character folding (`src/wbg_portfolio/prepare/text_rules.py`), both corpora

- Non-breaking, thin and zero-width spaces become a space or nothing; soft hyphens and other invisible format characters are removed.
- Curly quotes become straight; en dashes, minus signs and Unicode hyphens become "-".
- Ligatures (ﬁ, ﬂ, ﬀ, ﬃ, ﬄ) are spelt out.
- Bullet glyphs, including Symbol and Wingdings private-use bullets, become "•"; Symbol's private-use brackets, space and full stop become "[", "]", " ", ".".
- Check marks stay (in a safeguards table they are data). Full Unicode compatibility folding (NFKC) is not applied: it changes the meaning of some symbols.

### 2.5 Paragraphs and sentences (`src/wbg_portfolio/prepare/paragraphs.py`, `sentences.py`)

1. A document is cleaned only if its PDF read and holds at least `paragraphs.pdf_min_chars` characters; a scan without a text layer or an unreadable PDF is listed and not cleaned. A failed read (unreadable file, memory exhausted, or not finished within `prepare.pdf_seconds_per_page` seconds a page, at least `prepare.pdf_min_seconds`: each PDF is read in a child process, `long_steps.limited`) is named in the log, not cached, and retried: the stage runs again on the next run. Each read is cached as soon as it finishes, so a stop keeps the PDFs already read. A document in another language is not read when an English document of the same kind is on file for one of the same projects (`paragraphs.translations`): it would say everything a second time as different sentences; it stays in `documents` with no paragraphs, and one with no English version is read as it is. The stage prints how many documents were not read and why, and names every appraisal document that was read with no narrative paragraph (its section headings were not recognised, so nothing in it is searched or asked).
2. **Project of each part.** The documents interface files a combined document under every operation it appraises. Such a document (a regional programme, then one annex per country each opening with that country's data sheet, then programme-wide annexes) is split into parts (`data/appraisal/document_parts.csv`): before the first country annex, the operation the first data sheet names; each annex holding a later data sheet, the operation that sheet names (by Operation ID), up to the next annex heading with a different number; after the last such annex, and between country annexes with no data sheet, every listed project (`programme_wide`). Inside a programme-wide stretch, a heading line of at most 60 characters that names one country annex's country (the annex title, or its last words: "Malawi" for "ANNEX 5: Republic of Malawi") opens a section owned by that annex's operation (`country_heading`), up to the next such heading or the next annex; a country named inside a sentence does not. Without this, a climate annex written country by country (the IDEA programme's Annex 6, document 34338772) gave Malawi's section to the DRC, Angola and regional operations too. A Project Appraisal Document listed under one project whose first data sheet names another operation is that operation's, whole (`datasheet_other_operation`; `clean.txt` lists each): the documents interface files Mozambique's P516379 appraisal document (40114862) under Madagascar's P507944. A paper of any other kind stays where it is listed, since an additional financing filed under its parent names its own id. One appraisal document for several countries' operations that prints a table of them ("Operation ID: P511651 · Country: Guinea · …") and then an annex per country titled with the country alone, with no data sheet in it, is split at those annexes (`country_annex`), each to its country's operation whatever the listing says; the rest is shared by every operation in the table and every listed project. The SIRA programme's document (40106868: Guinea P511651, Cabo Verde P508355, Côte d'Ivoire P509925) is listed under P509925 only and opens with Guinea's data sheet. A paragraph takes the project(s) of the part it starts in, and components are read part by part. A document under one project, or whose data sheets name none of its listed projects (a parent and its additional financing), is one part.
3. A unit under `paragraphs.min_words` words is dropped, unless a heading or section or annex title, and recorded with its reason in `data/appraisal/rejected.csv`.
4. Each kept unit is a row of `data/appraisal/paragraphs.csv`: positional id (`{doc_id}:p00042`), projects, section path and title, block, character offsets into the cleaned text file (the text is not in the table), word count, text SHA-256, pages, parser version, `for_model`, `list_item`, `table_id`, `raw_start`/`raw_end`, component tags (2.6).
5. `for_model` is true for `narrative`, `annex` and `footnote` paragraphs, except a footnote that is only a reference and a link (under `paragraphs.citation_max_words` words of two or more letters besides "[link]"); false for front matter, tables and headings. Embedding and the decision model read only these.
6. **Sentences** (`data/appraisal/sentences.csv`, offsets within the paragraph) are made for narrative and annex paragraphs. A boundary is . ? or ! followed by a space and a capital, digit or opening bracket, except after an abbreviation (e.g., i.e., etc., No., para., U.S., Mr., Fig., months, about forty others) or single-letter initial, inside the leading paragraph number ("38."), or where the sentence so far has fewer than `sentences.min_words` words (a list item is exempt: it needs only a word character after its marker).
   - Each list item is its own sentence: each line of a paragraph is split alone, and an inline list is cut after the colon or semicolon before each enumerator. An enumerator (`sentences.ITEM_MARKER`, shared with the search units' lead-ins) is a lowercase letter or roman numeral i to xx in brackets, then ")" or ".", or a one- or two-digit number in brackets or followed by ")", then a space; "38.", a capital ("J. Smith"), "U.S." and "3.2" never are. Bare forms count only at the start of a line or sentence or after a colon or semicolon. In a comma-only list the cut falls before each enumerator next in sequence after one the line began with (a, i or 1); a marker in brackets ("(see (a) above)") or out of sequence is not a boundary.
   - A form answer alone ("N/A", "None", "Not applicable") is not a sentence.
   - Footnotes are not split; each is one search unit. Two footnotes printed on one line are cut where the next number in sequence plus a capital follows a sentence end, closing bracket or quote, year or web address (`pdf_layout._footnote_pieces`). Footnotes set in body type and read as body are cut the same way and stay body paragraphs.
   - Known limit: figure or box text beside a narrow column of prose at the same height is read into the prose line; cutting at wide gaps would also cut unruled tables.
7. **Re-parse check.** Each paragraph is compared with the previous run's. Changed text under an unchanged parser version means the read is not reproducible: the run stops and writes nothing (cleaned text, raw text and tables are written only after every check passes, so they always belong to one read). A change under a new parser version is expected and counted in the report. A paragraph id repeated across documents also stops the run.

### 2.6 Components (`src/wbg_portfolio/prepare/components.py`)

**Collected per project into `data/appraisal/components.csv`**

1. Pages holding a component table are found in the cleaned text by the headings "Component Name" or "Current Component".
2. Tables on that page and the next are read from the PDF as one grid. A restructuring paper's table of changes comes first (current and proposed names, proposed cost, current cost as `cost_before_usd_m`, action); otherwise the data sheet's table. Costs are US$ millions; a figure of `component.dollars_from` or more is read as dollars and converted. A cost in a body heading is read the same way (`components.heading_cost`); a heading that gives another currency (EUR, € or SDR) leaves the cost blank, and "billion" is 1,000 millions. A row with no cost continues the name above, unless it opens with "Component N" or the next number. Rows whose name has no word are dropped (a table row whose cleaned name is empty keeps its printed name, a heading's is dropped); the list ends at a financing line ("IDA", "Front-end Fee", "Total").
   A row printing no number takes the one the project's headings and numbered tables give the same name (this document first, then others; equal names, or one the start of the other when the shorter has at least `component.same_name_min_chars` characters), and falls back to row order only when no name matches (`components.number_by_name`).
3. Body headings "Component N: ..." (or "Component N Title" with no punctuation) and "Sub-component N.M: ..." add components and sub-components with any printed cost; so does the first line of a paragraph holding a list under such a title. A bare "N.M Title" counts only once "Component N" has been seen in the same part ("1.2 Sectoral and Institutional Context" is a section).
4. Names are cleaned: number and cost removed, a following sentence cut, neighbouring-column figures removed, a doubled name collapsed, a heading opening in lower case discarded. "Unallocated" and contingency lines are kept unnumbered; the Contingent Emergency Response Component (CERC) keeps its number.
5. A row per component or sub-component per document that states it: projects, document, kind, disclosure date, source (`datasheet`, `restructuring`, `heading`), level, number, name, `name_key`, cost, cost before, action, page. Reads are cached against the PDF, the pages searched, the code of `components.py`, `component_tables.py`, `component_tags.py` and `text_rules.py`, the `component.dollars_from` setting and the pdfplumber version (`components.READER_VERSION`), each as soon as it is read; each read has the same time limit as a PDF read in `clean`. One not read in time is named in the log and in `reports/components.txt` and tried again on the next run, so that run's `components.csv` lacks it.

**Tagging paragraphs by position**

6. A paragraph takes the component of the last "Component N" heading above it and the sub-component of the last "Sub-component N.M"; a long paragraph opening "Sub-component 2.2: ..." (or "31. Sub-component 2.2: ...", "Component 3: ...") opens that one. A sub-component heading N.M under another component opens component N (its heading was missed). A bare "N.M Title" opens a sub-component only under component N.
   Each tag carries the heading's printed title (`component_name`, `subcomponent_name`), cut at the first full stop and cleaned as in step 4. Run-in titles are often absent from the data sheet, so search units and the classifier's state take the name from `name_key` in `components.csv`, failing that from this title.
7. The tag closes at the first section other than the one its heading was found in ("II.C Project Beneficiaries" carries none after the last component in "II.B"). A short footnote or table row naming a component ("Component 2: see Annex 3") refers to it and does not open it; only a heading or short narrative or annex line does.
8. `component_mentions` lists every component a paragraph names ("Components 1 and 3"), whole numbers only: "Component 3, 911 Central..." names 3; a glued footnote marker ("Component 324") names none.
9. Lettered components are read wherever numbered ones are: "Component A: ...", "Subcomponent A.2", "Component B.1", "Component A1" (kept as "A.1") and a bare "A.1 Title" under component A. The letter is the component number (the column is text), so the key, the data-sheet reader and the procurement plan match ("Component A", "A.1") work as for numbers. Roman numerals of two or more letters (II, III, IV) are numbers too; a lone I, V or X is kept as printed, and only sorting asks whether the document is roman (it holds a numeral like II) or lettered (`join_keys.number_key`). A word such as "Component ICT" or "CERC" is not a number. A contingent emergency response heading is read like any other. One was missed in a real document because it is set in bold and ends in a full stop ("Component 5: Contingent Emergency Response Component, CERC (US$0)."), which a heading may not, so it ran into the paragraph above; a bold "Component N: ..." or "Sub-component N.M: ..." line of at most 30 words is now a heading even with the full stop (`pdf_layout._stopped_title`). A run-in title such as "21. Component 1. Public finance (US$3 million). ..." is cut at its first full stop after the number, not at the stop inside "Component 1", so its name is no longer empty (this left `component_name` null for the numbered components of several documents). A lettered component counts in a document only when that document's lettered headings run A, B (or I, II) without a gap, so a lone "Component E-Government Services" or "Component X Activities" is not a component; a letter never runs into a hyphenated word ("E-Government"). In a procurement plan cell a leading initial ("J. Smith Consulting", "A. Supply of laptops") is a component only when the project's appraisal documents have that lettered component, and never when one capitalised word is all that follows ("J. Smith"). Numbered components are unchanged.

### 2.7 Assumptions

What the code assumes today, and where.

- **Dates.** `prepare/projects.py` reads approval and closing dates with `iso_date(..., "mdy")`: an ISO date is read as it is, and a numeric date such as "10/31/2028 12:00:00 AM" is read month first.
- **Commitment.** `totalcommamt` is in US dollars (`fetch/cohort_list.py`); `commitment_usd_m` is in US$ millions as the interface gives it.
- **Component costs.** In `prepare/component_tables.py` (`to_millions`) a cost of `component.dollars_from` or more is read as dollars and divided by one million; below it, as millions. The table header does not change this: a figure under the cut is millions, whatever the header says.
- **Thousands separator.** A dot before exactly three digits is a thousands mark in amounts (`prepare/plan_pdf.parse_amount`, procurement.md 3.5); this section's tables hold no such figures.
- **How short is too short.** A paragraph with fewer than `paragraphs.min_words` words is dropped, headings and section titles aside; a sentence with fewer than `sentences.min_words` words is not a sentence; a footnote holding a link and fewer than `paragraphs.citation_max_words` words is a bibliography entry.
- **Unit codes.** A managing-unit code is a bracketed code, or a leading code holding a digit, or an entry that is a code alone (`prepare/projects.unit_codes`).
- **Languages.** Component headings are read in English, French, Spanish and Indonesian forms (Component, Composante, Componente, Komponen; `component_tags.py`); sentence abbreviations are English (`sentences.ABBREV`). A document whose language is blank is read as it is, and is not taken for a translation, so it stays beside an English twin (`paragraphs.translations`).
- **Heading costs.** A cost in a heading is US dollars; EUR, € or SDR leaves it blank. "Billion" is 1,000 millions. Comma is a thousands mark and dot the decimal mark in cost cells and headings; a space inside a figure's digits is a wrap (`component_tables._num`).
- **Title length.** A component title is a heading or run-in title of at most `component_tags.SHORT_WORDS` (30) words; a longer paragraph opens a component only when it runs in under a title.
- **Identifiers.** An operation id is P and six digits. A blank `page_from` is page 0. `documents.csv` has one row per `doc_id`, with its projects joined by "|"; a repeated paragraph id stops the run.
- **Fiscal year.** The fiscal year runs from 1 July to 30 June.
- **Plan cells.** In a procurement plan cell "," is a thousands mark only.
- **List markers.** In sentence splitting a list marker is a roman numeral up to xx (`sentences.ROMAN_SEQ`: the longest list the documents print); the PDF reader's inline-list rule (`pdf_layout._next_markers`) knows numerals up to xii only, so a "(xiii)" after "(xii)" opens its own paragraph there. `pdf_layout.py` is frozen, so the two differ. Section titles in `text_rules.ROMAN` take any length.
- **Annex headings in a split document.** The project splitter (`document_projects.py`) sees an annex heading only as upper-case "ANNEX" plus digits, and "DATASHEET" and "Operation ID" as English words; the paragraph reader (`text_rules.ANNEX`) also accepts "Annex" and "Appendix" and roman numerals, so a regional document with such headings is not cut by country.
- **Disclosure date.** A document's `disclosure_date` is an ISO date (cut to 10 characters in `fetch/documents.py`) and `prepare/projects.py` compares it as text to find the newest owner.
- **Data-sheet cost column.** In a data-sheet row the cost is the last numeric cell of the row (`component_tables.read_datasheet`, `read_restructuring`).
- **Restructuring action column.** Without an "Action" column in a restructuring table, the action is the middle column (`component_tables.read_restructuring`).
- **Doubled names.** A name whose last words repeat is a cell read twice, so the repeat is cut ("X Management Management"); only a repeat at the end is cut (`component_tags.py`).
- **Component cache.** An unreadable `components_cache.json` is reported in the run's output and every component table is read again.
- **Two constants shared with the PDF reader.** `ANNEX_HEADING_MAX_CHARS` is set in both `pdf_layout.py` and `text_rules.py` with the same value; each file is frozen because its constants key the PDF cache, so one is not removed.
- **Two cache identities.** The layout cache is keyed on `layout_cache.parser_version` (constants of `pdf_layout.py` and `text_rules.py`); the component table cache on `components.READER_VERSION` (the bytes of the table and heading code). They cover different code, so each changes only what it reads.
- **Names kept as stored.** `rejected.csv` column `unit_id` holds a paragraph id; it keeps its name because the file is stored on the box.
