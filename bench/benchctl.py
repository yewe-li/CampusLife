#!/usr/bin/env python3
"""Prepare, reset and check the dedicated benchmark database.

  setup            create campuslife_bench and grant it to DB_USER (admin account)
  seed --users N   add benchmark accounts and vouchers 1001, 2001-2050 (after the app migrated once)
  reset --stock N  delete benchmark claims and set every benchmark voucher to N stock
  verify           check stock + claims == initial stock and one claim per user per voucher
  status           counts and Redis memory
  clear-sessions   delete benchmark sessions from Redis DB 2
"""
import argparse
import json
from pathlib import Path
import sys

from benchenv import (BENCH, BENCH_DB, MAX_USERS, REDIS_PREFIX, bench_vouchers, env, mysql, redis,
                      safe_identifier)

TABLES = ('users', 'vouchers', 'voucher_stock', 'voucher_orders')


def setup(_):
    user = safe_identifier(env('DB_USER', 'campuslife'), 'DB_USER')
    mysql(f'CREATE DATABASE IF NOT EXISTS {BENCH_DB} CHARACTER SET utf8mb4;', database=None)
    hosts = [row[0] for row in mysql(f"SELECT host FROM mysql.user WHERE user = '{user}';", database=None)]
    if not hosts:
        raise SystemExit(f'MySQL account {user!r} does not exist; create it as in docs/setup.md first.')
    for host in hosts:
        if "'" in host:
            raise SystemExit(f'Unexpected host value for {user!r}')
        mysql(f"GRANT ALL PRIVILEGES ON {BENCH_DB}.* TO '{user}'@'{host}';", database=None)
    print(f'{BENCH_DB} ready; granted to {user}@{",".join(hosts)}.')
    print('Next: sh bench/run-app.sh (Flyway creates the tables), then benchctl.py seed.')


def seed(args):
    if not 1 <= args.users <= MAX_USERS:
        raise SystemExit(f'--users must be between 1 and {MAX_USERS}')
    names = ','.join(f"'{t}'" for t in TABLES)
    found = mysql(f"SELECT COUNT(*) FROM information_schema.tables "
                  f"WHERE table_schema = '{BENCH_DB}' AND table_name IN ({names});")
    if int(found[0][0]) != len(TABLES):
        raise SystemExit('Tables are missing: start sh bench/run-app.sh once so Flyway migrates the schema.')
    sql = f'SET @bench_users = {args.users};\n' + (BENCH / 'sql/seed.sql').read_text()
    mysql(sql)
    users = mysql('SELECT COUNT(*) FROM users WHERE id > 100000;')[0][0]
    print(f'Benchmark accounts: {users}; vouchers 1001 and 2001-2050 present (stock is set by reset).')


def reset(args):
    if args.stock < 0:
        raise SystemExit('--stock must be zero or positive')
    sql = f'SET @bench_stock = {args.stock};\n' + (BENCH / 'sql/reset.sql').read_text()
    mysql(sql)
    print(f'Benchmark claims deleted; vouchers 1001 and 2001-2050 now have stock {args.stock}.')
    print('Wait about 30 s before the next round so InnoDB can purge the deleted rows.')


def count_k6_success(path, metric):
    data = json.loads(Path(path).read_text())
    entry = data.get('metrics', {}).get(metric)
    if entry is None:
        raise SystemExit(f'Metric {metric!r} not found in {path}')
    # --summary-export puts count at the top level; handleSummary data nests it under values.
    return int(entry['count'] if 'count' in entry else entry['values']['count'])


def verify(args):
    rows = mysql(f'''
        SELECT vs.voucher_id, vs.initial_stock, vs.stock, COUNT(vo.id)
        FROM voucher_stock vs LEFT JOIN voucher_orders vo ON vo.voucher_id = vs.voucher_id
        WHERE {bench_vouchers('vs.voucher_id')}
        GROUP BY vs.voucher_id, vs.initial_stock, vs.stock ORDER BY vs.voucher_id;''')
    duplicates = int(mysql(f'''
        SELECT COUNT(*) FROM (SELECT user_id, voucher_id FROM voucher_orders
        WHERE {bench_vouchers()} GROUP BY user_id, voucher_id HAVING COUNT(*) > 1) d;''')[0][0])
    failures, vouchers = [], []
    for voucher_id, initial, stock, claims in ([int(v) for v in row] for row in rows):
        vouchers.append({'voucherId': voucher_id, 'initialStock': initial, 'stock': stock, 'claims': claims})
        if initial - stock != claims:
            failures.append(f'voucher {voucher_id}: initial {initial} - stock {stock} != claims {claims}')
    total = sum(v['claims'] for v in vouchers)
    if duplicates:
        failures.append(f'{duplicates} user/voucher pairs have more than one claim')
    if args.expect_claims is not None and total != args.expect_claims:
        failures.append(f'expected {args.expect_claims} claims, database has {total}')
    report = {'totalClaims': total, 'duplicatePairs': duplicates,
              'vouchers': [v for v in vouchers if v['claims'] or v['stock'] != v['initialStock']]}
    if args.k6_summary:
        k6_success = count_k6_success(args.k6_summary, args.k6_metric)
        report['k6Success'] = k6_success
        if k6_success > total:
            failures.append(f'k6 counted {k6_success} successes but only {total} claims were stored')
        elif k6_success < total:
            # Not a data error: the server committed but the client never saw the response.
            report['committedWithoutClientSuccess'] = total - k6_success
    report['ok'] = not failures
    report['failures'] = failures
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + '\n')
    if failures:
        sys.exit(1)


def status(_):
    users = mysql('SELECT COUNT(*), MAX(phone) FROM users WHERE id > 100000;')[0]
    stock = mysql(f'SELECT COUNT(*), COALESCE(SUM(stock), 0), COALESCE(SUM(initial_stock), 0) '
                  f'FROM voucher_stock WHERE {bench_vouchers()};')[0]
    claims = mysql(f'SELECT COUNT(*) FROM voucher_orders WHERE {bench_vouchers()};')[0][0]
    memory = dict(line.split(':', 1) for line in redis('INFO', 'memory').splitlines() if ':' in line)
    print(json.dumps({
        'benchmarkAccounts': int(users[0]), 'lastPhone': users[1],
        'benchmarkVouchers': int(stock[0]), 'stockLeft': int(stock[1]), 'initialStock': int(stock[2]),
        'claims': int(claims), 'redisDb2Keys': int(redis('DBSIZE').strip()),
        'redisUsedMemory': memory.get('used_memory_human', '').strip(),
        'redisMaxMemory': memory.get('maxmemory_human', '').strip(),
    }, ensure_ascii=False, indent=2))


def clear_sessions(_):
    keys = [k for k in redis('--scan', '--pattern', REDIS_PREFIX + '*').splitlines() if k]
    for start in range(0, len(keys), 500):
        redis(stdin='UNLINK ' + ' '.join(keys[start:start + 500]) + '\n')
    print(f'Deleted {len(keys)} keys with prefix {REDIS_PREFIX} from Redis DB 2.')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('setup').set_defaults(run=setup)
    p = commands.add_parser('seed')
    p.add_argument('--users', type=int, default=150_000)
    p.set_defaults(run=seed)
    p = commands.add_parser('reset')
    p.add_argument('--stock', type=int, required=True)
    p.set_defaults(run=reset)
    p = commands.add_parser('verify')
    p.add_argument('--expect-claims', type=int)
    p.add_argument('--k6-summary', help='k6 summary JSON to compare with stored claims')
    p.add_argument('--k6-metric', default='claim_success', help='k6 counter of successful claims')
    p.add_argument('--out', help='also write the report to this file')
    p.set_defaults(run=verify)
    commands.add_parser('status').set_defaults(run=status)
    commands.add_parser('clear-sessions').set_defaults(run=clear_sessions)
    args = parser.parse_args()
    args.run(args)


if __name__ == '__main__':
    main()
