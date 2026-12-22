-- The few readings the dashboard views apply, in one place. Each value is a
-- control-panel setting (inputs/config/control_panel.csv), filled in at
-- publish: a change is one edit there and a publish. The model's answers depend on none.
DROP VIEW IF EXISTS wbg.dashboard_settings CASCADE;
CREATE VIEW wbg.dashboard_settings AS
SELECT
  -- A unit counts towards a commitment when it is kept (measure_findings.is_committed: the band rule
  -- and digital) in an operation the dashboards count: only Investment Project Financing operations.
  {{panel:dashboard.ipf_only}} AS ipf_only,
  -- The probability at which a package is strongly linked to a measure
  -- (link.strong_yes). A package linked only by a shared asset has none.
  {{panel:link.strong_yes}}::numeric AS package_link_min_probability,
  -- Another project prints a sentence near-identically when its committed
  -- sentences hold at least this share of the sentence's runs of text.shingle_words words.
  {{panel:dashboard.near_copy_share}}::numeric AS near_copy_share,
  -- The band rule (control panel band.*): a first-pass score of band_low or
  -- more is committed only when the mean of it and the paragraph-aware score
  -- reaches band_context and the chat model's grade reaches
  -- band_second_grade. Decided at publish (measure_findings.passes_measure_rule;
  -- is_committed is that and digital);
  -- shown here so a reader sees the rule behind the counts.
  {{panel:band.low}}::numeric AS band_low,
  {{panel:band.context}}::numeric AS band_context,
  {{panel:band.second_grade}}::numeric AS band_second_grade,
  -- The digital rule: a sentence is kept (is_committed) only when is_digital (digital_floor).
  {{panel:digital.floor}}::numeric AS digital_floor,
  -- Package links: asset when the package shares a top-level asset with the sentence and the chat
  -- model says the package has it (link.asset_yes).
  {{panel:link.asset_yes}}::numeric AS link_asset_yes,
  -- The floors the publish read the decisions at, kept here so a page quotes the copy the published
  -- data was made with, not the panel as it is now: the first-pass cut the evaluation reads
  -- (floor.default), the types' floor (floor.types) and the asset floor (asset.floor).
  {{panel:floor.default}}::numeric AS floor_default,
  {{panel:floor.types}}::numeric AS floor_types,
  {{panel:asset.floor}}::numeric AS asset_floor,
  -- The models the published data was made with, as the About page names them: the embedding model
  -- and its vector size (embed.model, embed.dimensions) and the chat model (second.model). The
  -- decision model is read from the findings themselves (measure_findings.model_served).
  {{panel:embed.model}}::text AS embedding_model,
  {{panel:embed.dimensions}}::integer AS embedding_dimensions,
  {{panel:second.model}}::text AS chat_model;
COMMENT ON VIEW wbg.dashboard_settings IS
  'The readings the dashboard views apply (one row), as the control panel held them at the last publish: whether only Investment Project Financing operations count, the probability at which a package is strongly linked (package_link_min_probability), the share of runs (text.shingle_words words each) that makes another project''s wording a near copy, the band rule''s thresholds, the digital floor, the probability at which the chat model''s yes makes a package have an asset (link_asset_yes), the floors the decisions were read at (floor_default, floor_types, asset_floor), and the embedding model, its vector size and the chat model the data was made with.';

-- The levels of a package link, best first (decide/links.py LINK_LEVELS, put in here at publish, so
-- the published level_rank and every view and reader that names a level read one list): 1 strong, 2 same
-- asset type and component, 3 same asset type, 4 same asset and component, 5 same asset only.
DROP FUNCTION IF EXISTS wbg.link_level(integer) CASCADE;
CREATE FUNCTION wbg.link_level(level_rank integer) RETURNS text
LANGUAGE sql IMMUTABLE AS $$ SELECT (ARRAY[{{link_levels}}]::text[])[level_rank] $$;
COMMENT ON FUNCTION wbg.link_level(integer) IS
  'The name of a package link''s level from its rank: 1 strong, 2 type_and_component, 3 type, 4 component, 5 asset (decide/links.py LINK_LEVELS).';

-- Country codes for a map: the projects interface gives regional
-- operations a region code (3E, 3W, 6R, 7C, 3T: a digit first) and the
-- Democratic Republic of Congo its old code ZR. A world map needs
-- ISO 3166 alpha-2, so a region code becomes NULL (is_regional) and ZR is CD.
DROP FUNCTION IF EXISTS wbg.iso_country_code(text) CASCADE;
CREATE FUNCTION wbg.iso_country_code(code text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN code IS NULL OR code ~ '^[0-9]' THEN NULL
              WHEN upper(code) = 'ZR' THEN 'CD'
              ELSE upper(code) END
$$;
COMMENT ON FUNCTION wbg.iso_country_code(text) IS
  'The ISO 3166 alpha-2 code for a projects-interface country code: NULL for a regional code (a digit first, such as 3E), CD for the old ZR.';

-- Document links as https: some stored addresses are http, which browsers may refuse inside a page
-- served over https.
DROP FUNCTION IF EXISTS wbg.https(text) CASCADE;
CREATE FUNCTION wbg.https(url text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$ SELECT regexp_replace(url, '^http://', 'https://') $$;
COMMENT ON FUNCTION wbg.https(text) IS 'A link with http:// made https://.';

-- Two component names are the same component when their keys are equal or
-- one is a prefix of the other and both are at least component.same_name_min_chars
-- characters (a restructuring paper shortens a heading; a short key would match too much).
-- The number is put in at publish: join_keys.same_component, the component reader's rule, is the one rule.
DROP FUNCTION IF EXISTS wbg.same_component(text, text) CASCADE;
CREATE FUNCTION wbg.same_component(a text, b text) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
  SELECT coalesce(a, '') <> '' AND (a = b OR (least(length(a), length(b)) >= {{panel:component.same_name_min_chars}}
         AND (a LIKE b || '%' OR b LIKE a || '%')))
$$;
COMMENT ON FUNCTION wbg.same_component(text, text) IS
  'Whether two component name keys name the same component: equal, or one a prefix of the other with both at least component.same_name_min_chars characters.';
