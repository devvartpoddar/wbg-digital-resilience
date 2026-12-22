-- "Projects to consider": other projects whose documents say something
-- close to a commitment, by the stored embeddings (no model call).
--   SELECT * FROM wbg.similar_projects({{commitment_id}}, 6)
-- The commitment's strongest sentences (similar.seed_units) each fetch their nearest units
-- (similar.nearest_units; wbg.similar_units); the units' projects, less the commitment's own,
-- are ranked by the closest of them.
DROP FUNCTION IF EXISTS wbg.similar_projects(text, integer);
CREATE FUNCTION wbg.similar_projects(commitment_id text, k integer DEFAULT {{panel:similar.projects_shown}})
RETURNS TABLE (project_id text, project_name text, country_name text, closeness double precision,
               close_sentences bigint, commits_to_measure boolean, has_same_commitment boolean)
LANGUAGE sql STABLE AS $$
  WITH c AS (
    SELECT * FROM wbg.commitments x WHERE x.commitment_id = similar_projects.commitment_id
  ),
  seeds AS (
    SELECT DISTINCT ON (u.unit_id) u.unit_id, u.posterior_probability
    FROM wbg.commitment_units u WHERE u.commitment_id = similar_projects.commitment_id
    ORDER BY u.unit_id, u.posterior_probability DESC
  ),
  seed_units AS (SELECT unit_id FROM seeds ORDER BY posterior_probability DESC, unit_id LIMIT {{panel:similar.seed_units}}),
  near AS (
    SELECT s.unit_id AS near_unit, s.distance, unnest(s.project_ids) AS project_id
    FROM seed_units t CROSS JOIN LATERAL wbg.similar_units(t.unit_id, {{panel:similar.nearest_units}}) s
  )
  SELECT n.project_id, i.project_name, i.country_name,
         1 - min(n.distance) AS closeness, count(DISTINCT n.near_unit) AS close_sentences,
         EXISTS (SELECT 1 FROM wbg.commitments o, c
                 WHERE o.project_id = n.project_id AND o.label_set = c.label_set)
           AS commits_to_measure,
         EXISTS (SELECT 1 FROM wbg.commitments o, c
                 WHERE o.project_id = n.project_id AND o.label_set = c.label_set
                   AND o.commitment_key = c.commitment_key AND c.commitment_key <> 'paragraph'
                   AND o.asset_id IS NOT DISTINCT FROM c.asset_id AND o.subtype_id IS NOT DISTINCT FROM c.subtype_id
                   AND o.type_id IS NOT DISTINCT FROM c.type_id)   -- a key's unused parts are NULL
           AS has_same_commitment
  FROM near n
  JOIN wbg.project_info i ON i.project_id = n.project_id
  WHERE n.project_id <> (SELECT c.project_id FROM c)
  GROUP BY n.project_id, i.project_name, i.country_name
  ORDER BY closeness DESC, n.project_id
  LIMIT k
$$;
COMMENT ON FUNCTION wbg.similar_projects IS
  'The k other projects whose documents hold sentences nearest a commitment''s strongest sentences (similar.seed_units of them, similar.nearest_units nearest each, stored embeddings; no model call): closeness is 1 minus the smallest cosine distance, close_sentences how many of the near sentences are theirs, commits_to_measure whether the project has any commitment to the same measure, has_same_commitment whether it has one with the same key (the same asset type, or the same measure type; never for a paragraph group). Near wording is not the same commitment: read the sentences.';
