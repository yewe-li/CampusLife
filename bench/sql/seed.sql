-- Benchmark accounts and vouchers. Idempotent: rerun with a larger @bench_users to add accounts.
-- benchctl.py prepends: SET @bench_users = <N>;

-- Abort unless connected to the dedicated benchmark schema: for any other database the scalar
-- subquery returns two rows and MySQL stops the script with error 1242.
DO (SELECT 1 UNION ALL SELECT 2 FROM DUAL WHERE DATABASE() <> 'campuslife_bench');

SET SESSION cte_max_recursion_depth = 1000000;

-- Account n (1-based) has id 100000 + n and phone 170 followed by n as eight digits.
-- tokens.json entry k (0-based) belongs to account n = k + 1.
INSERT IGNORE INTO users(id, phone, nickname, role)
WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM seq WHERE n < @bench_users)
SELECT 100000 + n, CONCAT('170', LPAD(n, 8, '0')), CONCAT('压测用户', n), 'USER' FROM seq;

-- 1001 is the single hot voucher; 2001-2050 spread the same load over 50 stock rows.
-- All belong to online shop 1 from the demo seed, with the same window as the demo vouchers.
INSERT IGNORE INTO vouchers(id, shop_id, title, discount_amount, min_spend, claim_start, claim_end, use_end, status)
VALUES (1001, 1, '压测热点券', 500, 2000, '2026-01-01', '2036-01-01', '2036-02-01', 1);

INSERT IGNORE INTO vouchers(id, shop_id, title, discount_amount, min_spend, claim_start, claim_end, use_end, status)
WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM seq WHERE n < 50)
SELECT 2000 + n, 1, CONCAT('压测分散券', n), 500, 2000, '2026-01-01', '2036-01-01', '2036-02-01', 1 FROM seq;

-- Stock starts empty; reset.sql sets the per-scenario amount.
INSERT IGNORE INTO voucher_stock(voucher_id, stock, initial_stock)
SELECT id, 0, 0 FROM vouchers WHERE id = 1001 OR id BETWEEN 2001 AND 2050;
