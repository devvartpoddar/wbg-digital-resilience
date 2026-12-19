-- The asset map: each sentence's asset as the pipeline decides it (wbg.unit_assets).
DROP VIEW IF EXISTS wbg.asset_map;
CREATE VIEW wbg.asset_map AS
SELECT ua.unit_id, ua.paragraph_id, su.document_id, ua.project_ids, pa.component_number,
       pa.component_name, ua.asset_id, l.label_name AS asset_name, ua.subtype_id, st.subtype_name, ua.probability,
       ua.asset_level, ua.second_look_asset_id, pa.section_title, pa.block, su.text AS sentence_text
FROM wbg.unit_assets ua
JOIN wbg.search_units su ON su.unit_id = ua.unit_id
LEFT JOIN wbg.labels l ON l.label_set = 'assets' AND l.label_id = ua.asset_id
LEFT JOIN wbg.asset_subtypes st ON st.asset_id = ua.asset_id AND st.subtype_id = ua.subtype_id
LEFT JOIN wbg.paragraphs pa ON pa.paragraph_id = ua.paragraph_id
WHERE ua.asset_level <> 'none';
COMMENT ON VIEW wbg.asset_map IS
  'One row per sentence and asset the pipeline gives it: its own assets at the control panel''s asset.floor (asset_level unit), else the assets whose decayed sum over its paragraph''s earlier sentences reaches asset.paragraph_floor (asset_level paragraph); for a committed, digital sentence with no asset of its own, the up to two the chat model named (asset_level second_look, no probability); every such asset with asset.multiple. second_look_asset_id is what the chat model named for the sentence, also where the first pass has an asset, so the two can be compared. subtype_id is the type of the asset the chat model chose (assets_subtypes.csv), empty when not asked; subtype_name is its name (wbg.asset_subtypes). The model''s reading, not a person''s; documented is not done.';
