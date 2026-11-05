"""Shared settings for the benchmark helpers.

Everything here points at one dedicated MySQL schema, Redis DB and port pair, so a benchmark
round can never write to the dev (campuslife / DB 0) or test (campuslife_test / DB 1) data.
"""
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / 'bench'
BENCH_DB = 'campuslife_bench'
REDIS_DB = '2'
REDIS_PREFIX = 'campuslife:bench:'
APP_PORT = 18080
MANAGEMENT_PORT = 18081
APP_URL = f'http://127.0.0.1:{APP_PORT}'
MANAGEMENT_URL = f'http://127.0.0.1:{MANAGEMENT_PORT}'
TOKENS = BENCH / '.tokens' / 'tokens.json'
RESULTS = BENCH / 'results'

HOT_VOUCHER = 1001
SPREAD_VOUCHERS = range(2001, 2051)
MAX_USERS = 1_000_000


def bench_vouchers(column='voucher_id'):
    """SQL condition selecting the benchmark vouchers 1001 and 2001-2050."""
    return f'({column} = 1001 OR {column} BETWEEN 2001 AND 2050)'


def find_round(label):
    """Result directory of a round, whichever UTC date it ran on."""
    matches = sorted(RESULTS.glob(f'*/{label}'))
    return matches[0] if matches else None


def phone(n):
    """Phone of benchmark account n (1-based), matching bench/sql/seed.sql."""
    return f'170{n:08d}'


def env(name, default=None):
    """Read a setting from the environment, then from the project's .env file."""
    if name in os.environ:
        return os.environ[name]
    path = ROOT / '.env'
    if path.exists():
        for line in path.read_text().splitlines():
            key, sep, value = line.strip().partition('=')
            if sep and key == name:
                return value.strip().strip('"\'')
    return default


def mysql(sql, *, database=BENCH_DB):
    """Run SQL with the admin defaults file and return rows as lists of strings."""
    defaults = Path(env('BENCH_MYSQL_DEFAULTS_FILE',
                        str(Path.home() / '.config/campuslife-dev/mysql-admin.cnf')))
    if not defaults.is_file():
        raise SystemExit(f'MySQL admin defaults file not found: {defaults}\n'
                         'Set BENCH_MYSQL_DEFAULTS_FILE to a [client] file with an account '
                         'that can create databases and read performance_schema.')
    args = ['mysql', f'--defaults-file={defaults}', '--batch', '--skip-column-names']
    if database:
        args.append(f'--database={database}')
    result = subprocess.run(args, input=sql, text=True, capture_output=True, timeout=900)
    if result.returncode:
        raise SystemExit(f'MySQL command failed:\n{result.stderr.strip()}')
    return [line.split('\t') for line in result.stdout.splitlines()]


def redis(*args, stdin=None):
    """Run redis-cli against the benchmark Redis DB only."""
    command = ['redis-cli', '-h', env('REDIS_HOST', '127.0.0.1'), '-p', env('REDIS_PORT', '6379'),
               '-n', REDIS_DB, *args]
    child_env = os.environ.copy()
    password = env('REDIS_PASSWORD', '')
    if password:
        child_env['REDISCLI_AUTH'] = password
    result = subprocess.run(command, input=stdin, text=True, capture_output=True,
                            env=child_env, timeout=300)
    if result.returncode:
        raise SystemExit(f'redis-cli failed:\n{result.stderr.strip()}')
    return result.stdout


def git_revision():
    def git(*args):
        result = subprocess.run(['git', *args], cwd=ROOT, text=True, capture_output=True)
        return result.stdout.strip() if result.returncode == 0 else None
    status = git('status', '--porcelain')
    return {'commit': git('rev-parse', 'HEAD'), 'dirty': bool(status) if status is not None else None}


def safe_identifier(value, what):
    if not re.fullmatch(r'[A-Za-z0-9_]{1,32}', value or ''):
        raise SystemExit(f'Unexpected {what}: only letters, digits and underscore are supported')
    return value
