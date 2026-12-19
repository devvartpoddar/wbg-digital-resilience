-- Objects that nothing reads any more, dropped at every publish so a store that still holds one loses
-- it; a fresh store never had them. A drop stays only while some store might still hold the object:
-- the drops of the Metabase objects and of the activities stage (retired by 2026-11-21) left this file
-- once the 2026-12-01 publish, which ran them, had been recorded in docs/methodology.md.

-- is_upcoming(), the plan's own word for "still to come", retired 2026-12-19: it counted a package
-- overdue for years as upcoming. The stage (wbg.package_stage) and wbg.is_still_ahead replace it.
DROP FUNCTION IF EXISTS wbg.is_upcoming(text) CASCADE;

-- Views no reader, query or test used (retired 2026-12-19): the notice and award views over their
-- package, the paragraph, search and grade views with text, the package-asset view, the commitment's
-- marked paragraphs, and the link view that only a test read (the table commitment_package_links
-- carries the same columns).
DROP VIEW IF EXISTS wbg.notices_with_package;
DROP VIEW IF EXISTS wbg.awards_with_package;
DROP VIEW IF EXISTS wbg.latest_plan_packages;
DROP VIEW IF EXISTS wbg.paragraph_project_links;
DROP VIEW IF EXISTS wbg.paragraph_grades_with_text;
DROP VIEW IF EXISTS wbg.search_paragraphs_with_text;
DROP VIEW IF EXISTS wbg.package_assets_in_context;
DROP VIEW IF EXISTS wbg.commitment_evidence;
DROP VIEW IF EXISTS wbg.commitment_package_links_in_context;
