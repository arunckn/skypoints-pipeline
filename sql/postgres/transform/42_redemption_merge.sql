-- Upsert valid redemptions into core (PostgreSQL, ON CONFLICT). The latest report of a txn_id wins, so
-- PENDING -> COMPLETED updates in place; an older feed_date never overwrites a newer one.
CREATE TEMPORARY TABLE tmp_redemption_apply AS
SELECT * FROM (
    SELECT s.*,
           ROW_NUMBER() OVER (PARTITION BY s.txn_id
                              ORDER BY s.feed_date DESC, s.line_no DESC, s.item_idx DESC) AS rn
    FROM stg.redemption s
    WHERE s.load_id = '${load_id}' AND s.is_valid
) x
WHERE rn = 1;

INSERT INTO core.redemption (
    txn_id, member_id, txn_date, partner, miles_redeemed, status, feed_date, first_seen_feed_date, load_id)
SELECT txn_id, member_id, txn_date, partner, miles_redeemed, status, feed_date, feed_date, load_id
FROM tmp_redemption_apply
ON CONFLICT (txn_id) DO UPDATE SET
    member_id = EXCLUDED.member_id, txn_date = EXCLUDED.txn_date, partner = EXCLUDED.partner,
    miles_redeemed = EXCLUDED.miles_redeemed, status = EXCLUDED.status, feed_date = EXCLUDED.feed_date,
    load_id = EXCLUDED.load_id, updated_at = CURRENT_TIMESTAMP
WHERE EXCLUDED.feed_date >= core.redemption.feed_date;

DROP TABLE IF EXISTS tmp_redemption_apply;
