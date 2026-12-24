#!/usr/bin/env python3
"""Reconcile the archived November 2026 experiment without starting any services."""
import json
from statistics import median

from benchenv import RESULTS, HOT_VOUCHER, SPREAD_VOUCHERS
from report import load_round


def matrix():
    for repeat in (1, 2, 3):
        yield 's1', 16, 1000, repeat
    for name in ('s2a', 's2b'):
        for rate in (100, 200, 400, 800, 1200, 1600):
            yield name, 16, rate, 1
    for pool in (8, 32):
        for rate in (1200, 1600):
            for repeat in (1, 2):
                yield 's2a.pools', pool, rate, repeat


def check_round(folder, params):
    warnings = []
    row = load_round(folder, warnings)
    if not row:
        raise ValueError('; '.join(warnings))
    info, meta, values = row['info'], row['meta'], row['values']
    if (info['label'] != folder.name or meta['label'] != folder.name or
            tuple(info[k] for k in ('name', 'pool', 'rate', 'repeat')) != params):
        raise ValueError('轮次参数与目录不一致')
    sold_out = info['name'] == 's1'
    spread = info['name'] == 's2b'
    stock = 1000 if sold_out else 1_000_000
    if (info['stock'] != stock or info['durationSeconds'] != (5 if sold_out else 30)
            or info['env']['BENCH_MODE'] != ('spread' if spread else 'hot')):
        raise ValueError('库存、时长或流量分布与基线不符')
    result = json.loads((folder / 'verify.json').read_text())
    if not row['verifyOk'] or result['failures'] or result['duplicatePairs']:
        raise ValueError('原始对账失败或存在重复领取')
    vouchers = result['vouchers']
    ids = list(SPREAD_VOUCHERS) if spread else [HOT_VOUCHER]
    if sorted(v['voucherId'] for v in vouchers) != ids:
        raise ValueError('活动编号缺失或重复')
    for v in vouchers:
        if not (v['initialStock'] == stock and 0 <= v['stock'] <= stock
                and stock - v['stock'] == v['claims']):
            raise ValueError(f"活动 {v['voucherId']} 的库存与记录不符")
    total = sum(v['claims'] for v in vouchers)
    if not (total == result['totalClaims'] == result['k6Success'] == values['success'] > 0):
        raise ValueError('逐券合计、数据库订单数与 k6 成功数不一致')
    if (meta['commandExitCode'] or values['dropped'] or values['already']
            or values['requests'] != total + values['soldOut']
            or (sold_out and total != stock) or (not sold_out and values['soldOut'])):
        raise ValueError('请求计数或售罄结果异常')
    if any(values[k] is None for k in ('p95', 'p99', 'peakPending', 'poolTimeouts', 'lockWaits')):
        raise ValueError('缺失延迟、连接池或行锁数据')
    return row


def main():
    rows = []
    print('轮次  成功  售罄  P95(ms)  P99(ms)  行锁等待次数  pending采样峰值')
    for params in matrix():
        name, pool, rate, repeat = params
        label = f'{name}-pool{pool}-rate{rate}-r{repeat}'
        try:
            row = check_round(RESULTS / '2026-11-17' / label, params)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise SystemExit(f'{label}: {exc}') from exc
        rows.append(row)
        v = row['values']
        print(f"{label}  {v['success']}  {v['soldOut']}  {v['p95']:.3f}  {v['p99']:.3f}"
              f"  {v['lockWaits']}  {v['peakPending']:g}")
    print(f"逐券对账通过 {len(rows)} 轮。记录为 dirty 的轮次 {sum(r['meta']['git']['dirty'] is True for r in rows)}。")
    for pool in (8, 16, 32):
        waits = [r['values']['lockWaits'] for r in rows if r['info']['pool'] == pool
                 and r['info']['rate'] == 1600 and r['info']['name'] in ('s2a', 's2a.pools')]
        print(f'单券 1600 RPS，池 {pool}，等待次数 {waits}，中位数 {median(waits)}')


if __name__ == '__main__':
    main()
