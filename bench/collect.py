#!/usr/bin/env python3
"""Record one benchmark round into bench/results/<UTC date>/<label>/.

  python3 -B bench/collect.py --label s2a-pool16-r1 -- k6 run bench/k6/claim-rate.js

Before the command: MySQL counters and a cleared statement digest table. While it runs: one sample
per interval of pool, Tomcat, CPU and lock metrics. Afterwards: counter deltas, the slowest
statements and run metadata. The command sees BENCH_OUT, the result directory, so a k6
handleSummary can write k6-summary.json next to the other files. Without a command after --,
sampling runs until Ctrl-C.
"""
import argparse
import csv
from datetime import datetime, timezone
import json
import os
import re
import signal
import subprocess
import sys
import time
from urllib.request import urlopen

from benchenv import (APP_PORT, BENCH_DB, MANAGEMENT_URL, RESULTS, git_revision, mysql, redis)

STATUS_COUNTERS = ['Innodb_row_lock_waits', 'Innodb_row_lock_time', 'Com_commit', 'Com_rollback',
                   'Com_select', 'Com_insert', 'Com_update', 'Com_delete', 'Questions',
                   'Innodb_os_log_fsyncs', 'Innodb_data_fsyncs', 'Innodb_buffer_pool_reads',
                   'Innodb_buffer_pool_read_requests', 'Slow_queries']
STATUS_GAUGES = ['Innodb_row_lock_time_max', 'Innodb_row_lock_current_waits',
                 'Threads_running', 'Threads_connected']
VARIABLES = ['version', 'innodb_buffer_pool_size', 'innodb_flush_log_at_trx_commit', 'sync_binlog',
             'log_bin', 'transaction_isolation', 'max_connections', 'innodb_deadlock_detect',
             'innodb_lock_wait_timeout']
# Prometheus name -> CSV column. Values of one name are summed over label sets (one pool, one connector).
PROMETHEUS = {
    'hikaricp_connections_active': 'hikari_active',
    'hikaricp_connections_pending': 'hikari_pending',
    'hikaricp_connections_idle': 'hikari_idle',
    'hikaricp_connections_max': 'hikari_max',
    'hikaricp_connections_timeout_total': 'hikari_timeouts_total',
    'hikaricp_connections_acquire_seconds_max': 'hikari_acquire_max_s',
    'tomcat_threads_busy_threads': 'tomcat_busy',
    'tomcat_threads_config_max_threads': 'tomcat_max',
    'jvm_threads_live_threads': 'jvm_threads',
    'process_cpu_usage': 'app_process_cpu',
    'jvm_gc_pause_seconds_sum': 'gc_pause_total_s',
}
METRIC_LINE = re.compile(r'^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{[^}]*\})?\s+(\S+)')
PROCESSES = ['app', 'mysqld', 'redis', 'command']


def now():
    return datetime.now(timezone.utc)


def mysql_status(names):
    quoted = ','.join(f"'{n}'" for n in names)
    rows = mysql(f'SHOW GLOBAL STATUS WHERE Variable_name IN ({quoted});', database=None)
    return {name: int(value) for name, value in rows}


def listening_pid(port):
    result = subprocess.run(['lsof', '-t', f'-iTCP:{port}', '-sTCP:LISTEN'], text=True, capture_output=True)
    pids = result.stdout.split()
    return int(pids[0]) if pids else None


def command_output(*args):
    try:
        result = subprocess.run(args, text=True, capture_output=True, timeout=10)
        return (result.stdout or result.stderr).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def prometheus():
    values = {}
    with urlopen(f'{MANAGEMENT_URL}/actuator/prometheus', timeout=2) as response:
        for line in response.read().decode().splitlines():
            match = METRIC_LINE.match(line)
            if match and match.group(1) in PROMETHEUS:
                column = PROMETHEUS[match.group(1)]
                value = float(match.group(2))
                if value == value:  # skip NaN
                    values[column] = values.get(column, 0.0) + value
    return values


def process_cpu(pids):
    known = {name: pid for name, pid in pids.items() if pid}
    if not known:
        return {}
    result = subprocess.run(['ps', '-o', 'pid=,%cpu=,rss=', '-p', ','.join(map(str, known.values()))],
                            text=True, capture_output=True)
    by_pid = {}
    for line in result.stdout.splitlines():
        pid, cpu, rss = line.split()
        by_pid[int(pid)] = (float(cpu), int(rss) // 1024)
    sample = {}
    for name, pid in known.items():
        if pid in by_pid:
            sample[f'cpu_{name}'], sample[f'rss_mb_{name}'] = by_pid[pid]
    return sample


def take_sample(started, pids):
    sample = {'time': now().isoformat(timespec='milliseconds'),
              'elapsed_s': round(time.monotonic() - started, 2)}
    try:
        sample.update(prometheus())
    except OSError:
        pass  # the management port may stall under overload; keep the other columns
    try:
        status = mysql_status(['Threads_running', 'Innodb_row_lock_current_waits', 'Innodb_row_lock_waits'])
        sample.update(mysql_threads_running=status['Threads_running'],
                      mysql_row_lock_current_waits=status['Innodb_row_lock_current_waits'],
                      mysql_row_lock_waits_total=status['Innodb_row_lock_waits'])
    except SystemExit:
        pass
    sample.update(process_cpu(pids))
    if 'hikari_acquire_max_s' in sample:
        sample['hikari_acquire_max_ms'] = round(sample.pop('hikari_acquire_max_s') * 1000, 2)
    return sample


def launch_metadata(process):
    # Extra JVM and Spring arguments can contain credentials. Save only known public settings.
    flags = (process or '').split()
    digest = next((arg.split('=', 1)[1] for arg in flags
                   if re.fullmatch(r'-Dcampuslife[.]bench[.]jarSha256=[0-9a-f]{64}', arg)), None)
    return {
        'jarSha256': digest,
        'appSettings': [arg for arg in flags if re.fullmatch(
            r'-Xm[sx]\d+[kKmMgG]?|--spring[.]datasource[.]hikari[.]maximum-pool-size=\d+', arg)],
    }


def metadata(args, command, app_pid):
    variables = dict(mysql('SHOW GLOBAL VARIABLES WHERE Variable_name IN ('
                           + ','.join(f"'{v}'" for v in VARIABLES) + ');', database=None))
    redis_info = dict(line.split(':', 1) for line in (redis('INFO', 'server') + redis('INFO', 'memory')).splitlines()
                      if ':' in line)
    return {
        'label': args.label,
        'command': command,
        'git': git_revision(),
        **launch_metadata(command_output('ps', '-ww', '-o', 'command=', '-p', str(app_pid))),
        'hardware': {key: command_output('sysctl', '-n', key)
                     for key in ('hw.model', 'machdep.cpu.brand_string', 'hw.ncpu', 'hw.memsize')},
        'os': command_output('sw_vers'),
        'power': command_output('pmset', '-g', 'batt'),
        'lowPowerMode': command_output('sh', '-c', 'pmset -g | grep -i lowpowermode'),
        'mysqlVariables': variables,
        'redis': {key: redis_info.get(key, '').strip()
                  for key in ('redis_version', 'maxmemory_human', 'maxmemory_policy', 'used_memory_human')},
        'k6Version': command_output('k6', 'version'),
        'sampleIntervalSeconds': args.interval,
    }


def slowest_statements():
    rows = mysql(f'''
        SELECT DIGEST_TEXT, COUNT_STAR, ROUND(SUM_TIMER_WAIT / 1e9, 3), ROUND(AVG_TIMER_WAIT / 1e9, 3),
               ROUND(MAX_TIMER_WAIT / 1e9, 3), ROUND(SUM_LOCK_TIME / 1e9, 3), SUM_ROWS_AFFECTED, SUM_ROWS_EXAMINED
        FROM performance_schema.events_statements_summary_by_digest
        WHERE SCHEMA_NAME = '{BENCH_DB}' ORDER BY SUM_TIMER_WAIT DESC LIMIT 15;''', database=None)
    keys = ['statement', 'count', 'totalMs', 'avgMs', 'maxMs', 'lockMs', 'rowsAffected', 'rowsExamined']
    return [dict(zip(keys, [row[0]] + [float(v) for v in row[1:]])) for row in rows]


def stop_sampling(*_):
    raise KeyboardInterrupt


def main():
    argv = sys.argv[1:]
    command = argv[argv.index('--') + 1:] if '--' in argv else []
    own = argv[:argv.index('--')] if '--' in argv else argv
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--label', required=True, help='e.g. s2a-pool16-r1')
    parser.add_argument('--interval', type=float, default=1.0)
    args = parser.parse_args(own)
    if not re.fullmatch(r'[A-Za-z0-9._-]+', args.label):
        raise SystemExit('--label may contain letters, digits, dot, dash and underscore only')

    app_pid = listening_pid(APP_PORT)
    if not app_pid:
        raise SystemExit(f'Nothing listens on {APP_PORT}: start sh bench/run-app.sh first.')
    started_at = now()
    out = RESULTS / started_at.strftime('%Y-%m-%d') / args.label
    if out.exists():
        raise SystemExit(f'{out} already exists; use a new --label for each round.')

    meta = metadata(args, command, app_pid)
    before = mysql_status(STATUS_COUNTERS + STATUS_GAUGES)
    mysql('TRUNCATE TABLE performance_schema.events_statements_summary_by_digest;', database=None)
    out.mkdir(parents=True)  # only once the baseline is taken, so a failed start leaves no empty round
    pids = {'app': app_pid, 'mysqld': listening_pid(3306), 'redis': listening_pid(6379), 'command': None}

    child = None
    if command:
        child = subprocess.Popen(command, env={**os.environ, 'BENCH_OUT': str(out)})
        pids['command'] = child.pid
    print(f'Sampling every {args.interval:g}s into {out} ' + ('' if child else '(Ctrl-C to stop)'), flush=True)

    # Treat kill (SIGTERM) like Ctrl-C so a sampler started in the background can be stopped cleanly.
    signal.signal(signal.SIGTERM, stop_sampling)
    samples, started = [], time.monotonic()
    try:
        while child is None or child.poll() is None:
            tick = time.monotonic()
            samples.append(take_sample(started, pids))
            time.sleep(max(0.0, args.interval - (time.monotonic() - tick)))
    except KeyboardInterrupt:
        pass  # the same Ctrl-C reaches the child, which stops on its own
    exit_code = child.wait() if child else 0

    after = mysql_status(STATUS_COUNTERS + STATUS_GAUGES)
    meta.update(startedAt=started_at.isoformat(timespec='seconds'), endedAt=now().isoformat(timespec='seconds'),
                durationSeconds=round(time.monotonic() - started, 1), commandExitCode=exit_code)
    deltas = {name: after[name] - before[name] for name in STATUS_COUNTERS}
    if deltas['Innodb_row_lock_waits']:
        deltas['avg_row_lock_wait_ms'] = round(deltas['Innodb_row_lock_time'] / deltas['Innodb_row_lock_waits'], 2)
    mysql_report = {'deltas': deltas, 'gaugesAfter': {n: after[n] for n in STATUS_GAUGES},
                    'slowestStatements': slowest_statements()}

    (out / 'meta.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n')
    (out / 'mysql.json').write_text(json.dumps(mysql_report, ensure_ascii=False, indent=2) + '\n')
    columns = list(dict.fromkeys(key for sample in samples for key in sample))
    with open(out / 'samples.csv', 'w', newline='') as handle:
        writer = csv.DictWriter(handle, columns)
        writer.writeheader()
        writer.writerows(samples)

    def peak(column):
        values = [s[column] for s in samples if column in s]
        return max(values) if values else None
    print(json.dumps({
        'result': str(out.relative_to(RESULTS.parent.parent)),
        'samples': len(samples),
        'rowLockWaits': deltas['Innodb_row_lock_waits'],
        'avgRowLockWaitMs': deltas.get('avg_row_lock_wait_ms'),
        'commits': deltas['Com_commit'],
        'peakHikariPending': peak('hikari_pending'),
        'peakTomcatBusy': peak('tomcat_busy'),
        'peakRowLockCurrentWaits': peak('mysql_row_lock_current_waits'),
        'topStatement': (mysql_report['slowestStatements'] or [{}])[0].get('statement'),
    }, ensure_ascii=False, indent=2))
    sys.exit(exit_code)


if __name__ == '__main__':
    main()
