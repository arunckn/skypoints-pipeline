-- Redemption batch-level checks.

-- Duplicate txn_id inside the batch (same transaction reported twice, e.g. PENDING then COMPLETED).
INSERT INTO dq.check_result (load_id, check_name, severity, status, failed_count, total_count, detail)
SELECT '${load_id}', 'KEY_UNIQUENESS_TXN_ID', 'WARN',
       CASE WHEN x.dupes = 0 THEN 'PASS' ELSE 'FAIL' END, x.dupes, x.total,
       'extra rows for a repeated txn_id in this batch; the latest one wins'
FROM (SELECT (SELECT COUNT(*) FROM stg.redemption WHERE load_id = '${load_id}' AND txn_id IS NOT NULL) AS total,
             (SELECT COALESCE(SUM(c - 1), 0) FROM (SELECT COUNT(*) AS c FROM stg.redemption
                  WHERE load_id = '${load_id}' AND txn_id IS NOT NULL
                  GROUP BY txn_id HAVING COUNT(*) > 1) g) AS dupes) x;

-- Orphans: redemption for a member that is not (yet) in any country table. Loaded anyway, because the
-- profile feed can arrive later; core.v_redemption_member exposes them as orphan_member = TRUE.
INSERT INTO dq.check_result (load_id, check_name, severity, status, failed_count, total_count, detail)
SELECT '${load_id}', 'ORPHAN_MEMBER', 'WARN',
       CASE WHEN x.orphans = 0 THEN 'PASS' ELSE 'FAIL' END, x.orphans, x.total,
       'valid redemptions whose member_id is not in core.member_directory'
FROM (SELECT COUNT(*) AS total,
             COALESCE(SUM(CASE WHEN d.member_id IS NULL THEN 1 ELSE 0 END), 0) AS orphans
      FROM stg.redemption s
      LEFT JOIN core.member_directory d ON d.member_id = s.member_id
      WHERE s.load_id = '${load_id}' AND s.is_valid) x;

-- Reconciliation: every document that carries redemptions must produce rows (document count vs distinct documents flattened).
INSERT INTO dq.check_result (load_id, check_name, severity, status, failed_count, total_count, detail)
SELECT '${load_id}', 'DOCUMENTS_WITHOUT_REDEMPTIONS', 'INFO',
       CASE WHEN x.empty_docs = 0 THEN 'PASS' ELSE 'FAIL' END, x.empty_docs, x.docs,
       'documents with no redemptions[] elements (contribute no rows)'
FROM (SELECT (SELECT COUNT(*) FROM raw.redemption_feed WHERE load_id = '${load_id}') AS docs,
             (SELECT COUNT(*) FROM raw.redemption_feed r WHERE r.load_id = '${load_id}'
                  AND NOT EXISTS (SELECT 1 FROM stg.redemption s
                                  WHERE s.load_id = r.load_id AND s.line_no = r.line_no)) AS empty_docs) x;
