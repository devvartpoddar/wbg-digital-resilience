-- For each project and asset: how many sentences the pipeline gives the
-- asset (wbg.project_assets, the project page's own count: distinct
-- sentences, at the control panel's asset.floor, the sentence's own or from
-- earlier sentences of its paragraph). The model's reading, unmeasured until a
-- graded sample has been evaluated: "where to look", not counts of financed assets.
SELECT project_id, asset_id, asset_name AS asset, sentences_naming_it, sentences_from_paragraph,
       sentences_from_second_look, paragraphs
FROM wbg.project_assets
ORDER BY project_id, sentences_naming_it DESC;
