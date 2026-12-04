-- Upsert valid redemptions into core. The latest report of a txn_id wins, so PENDING -> COMPLETED updates
-- in place; an older feed_date never overwrites a newer one.
CREATE TEMPORARY TABLE tmp_redemption_apply AS
SELECT * FROM (
    SELECT s.*,
           ROW_NUMBER() OVER (PARTITION BY s.txn_id
                              ORDER BY s.feed_date DESC, s.line_no DESC, s.item_idx DESC) AS rn
    FROM stg.redemption s
    WHERE s.load_id = '${load_id}' AND s.is_valid
) x
WHERE rn = 1;

MERGE INTO core.redemption t
USING tmp_redemption_apply s
   ON t.txn_id = s.txn_id
WHEN MATCHED AND s.feed_date >= t.feed_date THEN UPDATE SET
    member_id = s.member_id, txn_date = s.txn_date, partner = s.partner, miles_redeemed = s.miles_redeemed,
    status = s.status, feed_date = s.feed_date, load_id = s.load_id, updated_at = CURRENT_TIMESTAMP
WHEN NOT MATCHED THEN INSERT (
    txn_id, member_id, txn_date, partner, miles_redeemed, status, feed_date, first_seen_feed_date, load_id)
VALUES (
    s.txn_id, s.member_id, s.txn_date, s.partner, s.miles_redeemed, s.status, s.feed_date, s.feed_date, s.load_id);

DROP TABLE IF EXISTS tmp_redemption_apply;
