-- Objects that nothing reads any more, dropped at every publish so a store that still holds one loses
-- it; a fresh store never had them. A drop stays only while some store might still hold the object.

-- is_upcoming(), the plan's own word for "still to come": it counted a package overdue for years as
-- upcoming. The stage (wbg.package_stage) and wbg.is_still_ahead replace it.
DROP FUNCTION IF EXISTS wbg.is_upcoming(text) CASCADE;

-- Views no reader, query or test used: the notice and award views over their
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

-- wbg.similar(text, integer) became the search function of 07_similar.sql; wbg.documents_distinct became wbg.project_documents.
DROP FUNCTION IF EXISTS wbg.similar(text, integer);
DROP VIEW IF EXISTS wbg.documents_distinct CASCADE;
