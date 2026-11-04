-- Return benchmark vouchers to a fresh state between rounds. Demo vouchers 1-3 are untouched.
-- benchctl.py prepends: SET @bench_stock = <N>;

-- Abort unless connected to the dedicated benchmark schema (see seed.sql).
DO (SELECT 1 UNION ALL SELECT 2 FROM DUAL WHERE DATABASE() <> 'campuslife_bench');

DELETE FROM voucher_orders WHERE voucher_id = 1001 OR voucher_id BETWEEN 2001 AND 2050;

UPDATE voucher_stock SET stock = @bench_stock, initial_stock = @bench_stock
WHERE voucher_id = 1001 OR voucher_id BETWEEN 2001 AND 2050;
