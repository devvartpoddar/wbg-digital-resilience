-- Packages still ahead (wbg.upcoming_packages: Planned or Tendered with a
-- next date, wbg.is_still_ahead), with the component the plan names and the
-- sentences the asset map puts under that component in the project's own
-- documents. This is the join that says which task teams to talk to, and
-- when: a plan's date is what the plan records, not evidence of delay.
SELECT p.project_id, p.project_name, p.country_name, p.package_id, p.description_clean,
       p.package_status, p.next_date, p.estimated_amount_usd, p.component_number, p.component_name,
       p.in_latest_plan,
       a.asset_id, a.probability, a.paragraph_id
FROM wbg.upcoming_packages p
LEFT JOIN wbg.asset_map a
       ON p.project_id = ANY (a.project_ids)
      AND a.component_number = p.component_number
ORDER BY p.next_date, p.project_id, p.package_id, a.probability DESC;
