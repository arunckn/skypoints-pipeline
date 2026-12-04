-- Remove members from ${table} when their winning record now says another country.
-- Together with the MERGE in 33 this is what makes a country move leave exactly one live row.
DELETE FROM core.${table} t
WHERE EXISTS (SELECT 1 FROM tmp_apply a
              WHERE a.member_id = t.member_id AND a.country_code <> '${country_code}');
