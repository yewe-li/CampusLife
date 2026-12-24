#!/usr/bin/env python3
"""Turn finished rounds of run_matrix.py into Markdown tables.

  python3 -B bench/report.py --name s2a --name s2b --out bench/results/s2-summary.md

Repeats of one scenario, pool size and rate are combined by median. Anything other than a recognized
business result counts as an error, so a misnamed k6 counter shows up as errors instead of being lost.
This only arranges numbers: what they mean is for the report to argue.
"""
import argparse
import csv
import json
from pathlib import Path
from statistics import median

from benchenv import RESULTS, ROOT


def metric(summary, name, key):
    entry = summary.get('metrics', {}).get(name)
    if entry is None:
        return None
    # --summary-export puts values at the top level; handleSummary data nests them under values.
    return entry.get('values', entry).get(key)


def read_samples(path):
    with open(path, newline='') as handle:
        rows = list(csv.DictReader(handle))

    def column(name):
        return [float(row[name]) for row in rows if row.get(name)]
    return column


def load_round(directory, warnings):
    info = json.loads((directory / 'round.json').read_text())
    missing = [f for f in ('k6-summary.json', 'verify.json', 'mysql.json', 'meta.json', 'samples.csv')
               if not (directory / f).exists()]
    if missing:
        warnings.append(f'{info["label"]} 已跳过，缺少 {", ".join(missing)}')
        return None
    summary = json.loads((directory / 'k6-summary.json').read_text())
    deltas = json.loads((directory / 'mysql.json').read_text())['deltas']
    column = read_samples(directory / 'samples.csv')

    def peak(name):
        values = column(name)
        return max(values) if values else None

    def mean(name):
        values = column(name)
        return sum(values) / len(values) if values else None

    timeouts = column('hikari_timeouts_total')
    requests = metric(summary, 'http_reqs', 'count') or 0
    success = metric(summary, 'claim_success', 'count') or 0
    sold_out = metric(summary, 'claim_sold_out', 'count') or 0
    already = metric(summary, 'claim_already_claimed', 'count') or 0
    errors = max(0, requests - success - sold_out - already)
    dropped = metric(summary, 'dropped_iterations', 'count') or 0
    attempted = requests + dropped
    return {
        'info': info,
        'meta': json.loads((directory / 'meta.json').read_text()),
        'verifyOk': json.loads((directory / 'verify.json').read_text()).get('ok', False),
        'values': {
            'requests': requests, 'achieved': metric(summary, 'http_reqs', 'rate'),
            'success': success, 'soldOut': sold_out, 'already': already, 'errors': errors, 'dropped': dropped,
            'errorRate': (errors + dropped) / attempted if attempted else None,
            'p50': metric(summary, 'http_req_duration', 'med'),
            'p95': metric(summary, 'http_req_duration', 'p(95)'),
            'p99': metric(summary, 'http_req_duration', 'p(99)'),
            'successP99': metric(summary, 'claim_latency_success', 'p(99)'),
            'soldOutP99': metric(summary, 'claim_latency_sold_out', 'p(99)'),
            'lockWaits': deltas['Innodb_row_lock_waits'],
            'lockWaitMs': deltas.get('avg_row_lock_wait_ms'),
            'peakPending': peak('hikari_pending'),
            'poolTimeouts': timeouts[-1] - timeouts[0] if timeouts else None,
            'peakBusy': peak('tomcat_busy'),
            'cpuApp': mean('cpu_app'), 'cpuMysql': mean('cpu_mysqld'), 'cpuLoad': mean('cpu_command'),
        },
    }


def combine(rounds, args):
    values = {}
    for key in rounds[0]['values']:
        present = [r['values'][key] for r in rounds if r['values'][key] is not None]
        values[key] = median(present) if present else None
    p99s = [r['values']['p99'] for r in rounds if r['values']['p99'] is not None]
    verified = all(r['verifyOk'] for r in rounds)
    known = values['p99'] is not None and values['errorRate'] is not None
    meets = verified and known and values['p99'] <= args.slo_p99_ms and values['errorRate'] <= args.slo_error_rate
    return {'rate': rounds[0]['info']['rate'], 'count': len(rounds), 'values': values, 'verified': verified,
            'known': known, 'meets': meets, 'p99Range': (min(p99s), max(p99s)) if len(p99s) > 1 else None}


def number(value, digits=0):
    return '-' if value is None else f'{value:,.{digits}f}'


def verdict(row):
    if not row['verified']:
        return '数据核对失败'
    if not row['known']:
        return '未知'
    return '达标' if row['meets'] else '未达标'


def sustained(rows):
    """Highest rate reached before the first miss, so a lucky higher rate cannot overstate capacity."""
    best = None
    for row in rows:
        if not row['meets']:
            return f'{best} rps' if best else f'低于 {row["rate"]} rps'
        best = row['rate']
    return f'≥ {best} rps（未到拐点）'


def table(rows):
    optional = [(key, title) for key, title in (('successP99', '成功 P99'), ('soldOutP99', '售罄 P99'))
                if any(r['values'][key] is not None for r in rows)]
    headers = ['目标 rps', '实际 rps', '轮数', '请求', '成功', '售罄', '重复领取', '错误', '丢弃', 'P50', 'P95', 'P99',
               *[title for _, title in optional], 'P99 范围', '行锁等待', '平均等待', 'pending 采样峰值', '池超时', '峰值忙线程',
               'CPU 应用', 'CPU MySQL', 'CPU 压测', '结果']
    lines = ['| ' + ' | '.join(headers) + ' |', '|' + ' --- |' * len(headers)]
    for row in rows:
        v = row['values']
        spread = f'{row["p99Range"][0]:.1f}–{row["p99Range"][1]:.1f}' if row['p99Range'] else '-'
        cells = [row['rate'], number(v['achieved'], 1), row['count'], number(v['requests']), number(v['success']),
                 number(v['soldOut']), number(v['already']), number(v['errors']), number(v['dropped']),
                 number(v['p50'], 1), number(v['p95'], 1), number(v['p99'], 1),
                 *[number(v[key], 1) for key, _ in optional], spread, number(v['lockWaits'], 1),
                 number(v['lockWaitMs'], 2), number(v['peakPending']), number(v['poolTimeouts']),
                 number(v['peakBusy']), number(v['cpuApp']), number(v['cpuMysql']), number(v['cpuLoad']), verdict(row)]
        lines.append('| ' + ' | '.join(str(cell) for cell in cells) + ' |')
    return lines


def environment_warnings(rounds, warnings):
    commits = {r['meta']['git']['commit'] for r in rounds}
    if len(commits) > 1:
        warnings.append(f'这些轮次来自 {len(commits)} 个不同的提交，彼此不一定可比')
    jars = {r['meta'].get('jarSha256') for r in rounds}
    if None in jars:
        warnings.append('部分轮次没有启动时的 JAR 摘要，无法确认构建产物一致')
    if len(jars - {None}) > 1:
        warnings.append('这些轮次使用了不同的 JAR，请核对版本后再比较')
    dirty = [r['info']['label'] for r in rounds if r['meta']['git']['dirty']]
    if dirty:
        warnings.append(f'{len(dirty)} 轮运行时有未提交的改动，提交号不能完全代表当时的代码')
    battery = [r['info']['label'] for r in rounds if 'Battery Power' in (r['meta'].get('power') or '')]
    if battery:
        warnings.append(f'{len(battery)} 轮在电池供电下运行，结果不可比，应插电重跑')
    if any(r['values']['p99'] is None for r in rounds):
        warnings.append('部分轮次没有 P99：k6 脚本要设置 summaryTrendStats，包含 p(99)')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--name', action='append', required=True, help='scenario name; repeat to compare')
    parser.add_argument('--slo-p99-ms', type=float, default=200.0)
    parser.add_argument('--slo-error-rate', type=float, default=0.001)
    parser.add_argument('--out', help='write Markdown here as well as to stdout')
    args = parser.parse_args()

    warnings, loaded = [], []
    for path in sorted(RESULTS.glob('*/*/round.json')):
        if json.loads(path.read_text())['name'] in args.name:
            result = load_round(path.parent, warnings)
            if result:
                loaded.append(result)
    missing = [name for name in args.name if not any(r['info']['name'] == name for r in loaded)]
    if missing:
        raise SystemExit(f'No finished rounds for: {", ".join(missing)}')

    groups = {}
    for result in loaded:
        info = result['info']
        groups.setdefault((args.name.index(info['name']), info['name'], info['pool']), {}) \
              .setdefault(info['rate'], []).append(result)
    sections = {key: [combine(by_rate[rate], args) for rate in sorted(by_rate)]
                for key, by_rate in sorted(groups.items())}

    lines = [f'达标线：P99 ≤ {args.slo_p99_ms:g} ms，错误和丢弃合计占比 ≤ {args.slo_error_rate:.2%}，且数据核对通过。'
             '多轮取中位数；延迟单位为 ms，CPU 为采样均值（100 = 一个核）。', '',
             '| 场景 | 连接池 | 最大达标速率 |', '| --- | --- | --- |']
    for (_, name, pool), rows in sections.items():
        lines.append(f'| {name} | {pool} | {sustained(rows)} |')
    for (_, name, pool), rows in sections.items():
        lines += ['', f'## {name}，连接池 {pool}', '', *table(rows)]
    environment_warnings(loaded, warnings)
    if warnings:
        lines += ['', '## 注意', '', *[f'- {warning}' for warning in warnings]]
    text = '\n'.join(lines) + '\n'
    print(text, end='')
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        print(f'\nWritten to {out.resolve().relative_to(ROOT) if out.resolve().is_relative_to(ROOT) else out}')


if __name__ == '__main__':
    main()
