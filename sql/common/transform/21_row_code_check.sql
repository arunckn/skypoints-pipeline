-- One summary row per row-level error/warning code that fired in this load (${table_name}).
INSERT INTO dq.check_result (load_id, check_name, severity, status, failed_count, total_count, detail)
SELECT '${load_id}', '${code}', '${severity}', 'FAIL', COUNT(*),
       (SELECT COUNT(*) FROM ${table_name} WHERE load_id = '${load_id}'),
       'rows flagged ${code}'
FROM ${table_name}
WHERE load_id = '${load_id}' AND ${flag_column} LIKE '%${code}%'
HAVING COUNT(*) > 0;
