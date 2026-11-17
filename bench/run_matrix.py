#!/usr/bin/env python3
"""Run a benchmark matrix unattended, one round per rate so results never mix across rates.

  python3 -B bench/run_matrix.py --name s2a --rates 100,200,400,800 --pools 16 --stock 1000000 \
      --env BENCH_MODE=hot -- k6 run bench/k6/claim-rate.js

For each pool size the app is started and stopped here. Each round then does: reset, warmup (not
sampled), reset, settle, collect.py around the command, verify. The command reads BENCH_RATE,
BENCH_DURATION_S and BENCH_PHASE (warmup or measure) from its environment.

Repeats are whole passes over the rates, so slow drift such as heat does not land on one rate.
Finished rounds are skipped, so an interrupted matrix continues when run again. A failed correctness
check stops the matrix: its numbers would not mean anything.
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

from benchenv import (APP_PORT, APP_URL, BENCH, MANAGEMENT_PORT, MANAGEMENT_URL, RESULTS, ROOT, TOKENS,
                      find_round)

# k6 exits 99 when its thresholds fail, which is expected past the knee. Anything else is a broken run.
ACCEPTED_EXIT_CODES = {0, 99}
PYTHON = [sys.executable, '-B']


def int_list(text):
    return [int(value) for value in text.split(',')]


def stop_runner(*_):
    raise KeyboardInterrupt


def port_open(port):
    with socket.socket() as probe:
        probe.settimeout(0.4)
        return probe.connect_ex(('127.0.0.1', port)) == 0


def benchctl(*args):
    result = subprocess.run([*PYTHON, str(BENCH / 'benchctl.py'), *args], text=True, capture_output=True)
    if result.returncode:
        raise SystemExit(f'benchctl {args[0]} failed:\n{result.stdout}{result.stderr}')


def start_app(pool, args):
    day = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    (RESULTS / day).mkdir(parents=True, exist_ok=True)
    log_path = RESULTS / day / f'{args.name}-pool{pool}.log'  # *.log is gitignored
    environment = {**os.environ, 'POOL_SIZE': str(pool)}
    environment.pop('JFR', None)
    if args.jfr:
        # JFR has its own overhead, so it stays off unless a matrix is meant for profiling.
        environment['JFR'] = str(RESULTS / day / f'{args.name}-pool{pool}.jfr')
    with open(log_path, 'a') as log:
        # run-app.sh execs java, so this child is the JVM itself and can be stopped by its own pid.
        app = subprocess.Popen(['sh', str(BENCH / 'run-app.sh')], cwd=ROOT, env=environment,
                               stdout=log, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if app.poll() is not None:
            raise SystemExit(f'The app exited during startup; see {log_path}')
        try:
            with urlopen(f'{MANAGEMENT_URL}/actuator/health', timeout=1) as response:
                if response.status == 200:
                    return app
        except (URLError, OSError):
            pass
        time.sleep(0.5)
    stop_app(app)
    raise SystemExit(f'The app was not healthy after 60 s; see {log_path}')


def stop_app(app):
    if app.poll() is None:
        app.terminate()
        try:
            app.wait(timeout=30)
        except subprocess.TimeoutExpired:
            app.kill()
            app.wait()


def check_tokens(tokens):
    """A cleared Redis or expired sessions would otherwise show up only as a round full of 401s."""
    for token in (tokens[0], tokens[-1]):
        request = Request(f'{APP_URL}/api/auth/me', headers={'Authorization': f'Bearer {token}'})
        try:
            with urlopen(request, timeout=5):
                pass
        except (URLError, OSError) as error:
            raise SystemExit(f'A saved token was rejected ({error}). Sessions may have expired: run '
                             'benchctl.py clear-sessions, then prepare_tokens.py again.')


def run_load(command, environment):
    code = subprocess.run(command, cwd=ROOT, env=environment).returncode
    if code not in ACCEPTED_EXIT_CODES:
        raise SystemExit(f'The load command exited with {code}; stopping the matrix.')


def run_round(args, command, pool, rate, repeat):
    label = f'{args.name}-pool{pool}-rate{rate}-r{repeat}'
    environment = {**os.environ, **args.extra_env, 'BENCH_RATE': str(rate),
                   'BENCH_DURATION_S': str(args.duration), 'BENCH_PHASE': 'measure'}
    print(f'\n=== {label} ===', flush=True)
    if args.warmup > 0:
        benchctl('reset', '--stock', str(args.warmup_stock))
        with tempfile.TemporaryDirectory() as scratch:
            # BENCH_OUT points at a throwaway directory so the same script can run unchanged.
            run_load(command, {**environment, 'BENCH_RATE': str(args.warmup_rate),
                               'BENCH_DURATION_S': str(args.warmup), 'BENCH_PHASE': 'warmup',
                               'BENCH_OUT': scratch})
    benchctl('reset', '--stock', str(args.stock))
    time.sleep(args.settle)
    run_load([*PYTHON, str(BENCH / 'collect.py'), '--label', label, '--', *command], environment)

    out = find_round(label)
    (out / 'round.json').write_text(json.dumps({
        'name': args.name, 'label': label, 'pool': pool, 'rate': rate, 'repeat': repeat,
        'durationSeconds': args.duration, 'stock': args.stock, 'env': args.extra_env,
        'warmup': {'seconds': args.warmup, 'rate': args.warmup_rate}, 'settleSeconds': args.settle,
    }, ensure_ascii=False, indent=2) + '\n')
    summary = out / 'k6-summary.json'
    if not summary.exists():
        raise SystemExit(f'{summary} is missing: the load script must write it to BENCH_OUT (see bench/README.md).')
    verify = [*PYTHON, str(BENCH / 'benchctl.py'), 'verify', '--k6-summary', str(summary),
              '--out', str(out / 'verify.json')]
    if args.expect_claims is not None:
        verify += ['--expect-claims', str(args.expect_claims)]
    if subprocess.run(verify, stdout=subprocess.DEVNULL).returncode:
        raise SystemExit(f'Correctness check failed for {label}; see {out / "verify.json"}. Matrix stopped.')


def main():
    argv = sys.argv[1:]
    split = argv.index('--') if '--' in argv else len(argv)
    own, command = argv[:split], argv[split + 1:]
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--name', required=True, help='scenario name, e.g. s2a; report.py selects by it')
    parser.add_argument('--rates', type=int_list, required=True, help='requests per second, comma separated')
    parser.add_argument('--pools', type=int_list, default=[16], help='connection pool sizes, comma separated')
    parser.add_argument('--repeats', type=int, default=1)
    parser.add_argument('--duration', type=int, default=30, help='measured seconds per round')
    parser.add_argument('--stock', type=int, required=True, help='stock of every benchmark voucher in a round')
    parser.add_argument('--expect-claims', type=int, help='exact stored claims required, e.g. the stock in S1')
    parser.add_argument('--warmup', type=int, default=30, help='unsampled warmup seconds; 0 disables it')
    parser.add_argument('--warmup-rate', type=int, default=100)
    parser.add_argument('--warmup-stock', type=int, default=1_000_000)
    parser.add_argument('--settle', type=int, default=30, help='seconds after reset, for InnoDB purge')
    parser.add_argument('--env', action='append', default=[], metavar='KEY=VALUE', help='passed to the load command')
    parser.add_argument('--jfr', action='store_true', help='record JFR per app run; not for headline numbers')
    args = parser.parse_args(own)
    if not re.fullmatch(r'[A-Za-z0-9._]+', args.name):
        raise SystemExit('--name may contain letters, digits, dot and underscore only')
    if not command:
        raise SystemExit('Give the load command after --, e.g. -- k6 run bench/k6/claim-rate.js')
    if args.repeats < 1 or args.duration < 1:
        raise SystemExit('--repeats and --duration must be at least 1')
    if not all(rate > 0 for rate in args.rates) or not all(pool > 0 for pool in args.pools):
        raise SystemExit('--rates and --pools must be positive')
    args.extra_env = dict(item.split('=', 1) for item in args.env)

    if not TOKENS.exists():
        raise SystemExit(f'{TOKENS} is missing: run prepare_tokens.py first.')
    tokens = json.loads(TOKENS.read_text())
    base_needed = max(max(args.rates) * args.duration, args.warmup_rate * args.warmup)
    # constant-arrival-rate may emit 1-2 extra iterations on the duration boundary.
    headroom = min(100, max(10, base_needed // 100))
    needed = base_needed + headroom
    if needed > len(tokens):
        raise SystemExit(f'One round needs up to {needed} accounts (including {headroom} boundary headroom) '
                         f'but only {len(tokens)} tokens exist.')

    pending = {}
    for pool in args.pools:
        for repeat in range(1, args.repeats + 1):
            for rate in args.rates:
                label = f'{args.name}-pool{pool}-rate{rate}-r{repeat}'
                existing = find_round(label)
                if existing is None:
                    pending.setdefault(pool, []).append((rate, repeat))
                    continue
                report = existing / 'verify.json'
                if not report.exists() or not json.loads(report.read_text()).get('ok'):
                    raise SystemExit(f'{existing} is incomplete or failed verification.\n'
                                     'Look at it, delete that directory, then run the matrix again.')
    rounds = sum(len(items) for items in pending.values())
    if not rounds:
        print('Every round of this matrix is already finished.')
        return
    if port_open(APP_PORT) or port_open(MANAGEMENT_PORT):
        raise SystemExit(f'Port {APP_PORT} or {MANAGEMENT_PORT} is in use. Stop the app there first: this '
                         'script starts its own, because the pool size is fixed at startup.')
    seconds = rounds * (args.warmup + args.settle + args.duration + 5)
    print(f'{rounds} rounds to run, about {seconds // 60 + 1} minutes.', flush=True)

    signal.signal(signal.SIGTERM, stop_runner)
    try:
        for pool, items in pending.items():
            app = start_app(pool, args)
            try:
                check_tokens(tokens)
                for rate, repeat in items:
                    run_round(args, command, pool, rate, repeat)
            finally:
                stop_app(app)
    except KeyboardInterrupt:
        raise SystemExit('Interrupted. Delete the unfinished round directory before running again.')
    print(f'\nDone. Summarize with: python3 -B bench/report.py --name {args.name}')


if __name__ == '__main__':
    main()
