#!/usr/bin/env python3
"""Log in benchmark accounts 1..N through the real API and save their tokens in order.

tokens.json is a JSON array: entry k (0-based) is the token of account k + 1 (user id 100001 + k).
Logging in happens before a round so that login cost never appears in claim latency.
"""
import argparse
import http.client
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from benchenv import APP_URL, MAX_USERS, TOKENS, phone

local = threading.local()


class ApiError(Exception):
    pass


def post(base, path, body):
    # One keep-alive connection per thread: a new socket per request would exhaust macOS ports.
    for attempt in range(2):
        if getattr(local, 'conn', None) is None:
            local.conn = http.client.HTTPConnection(base.hostname, base.port, timeout=10)
        try:
            local.conn.request('POST', path, json.dumps(body), {'Content-Type': 'application/json'})
            response = local.conn.getresponse()
            payload = json.loads(response.read() or b'{}')
            if response.status != 200:
                raise ApiError(f'{path} -> HTTP {response.status} {payload.get("code")}')
            return payload['data']
        except (http.client.RemoteDisconnected, ConnectionError, http.client.CannotSendRequest):
            # Tomcat closes a keep-alive connection after 100 requests; retry once on a new one.
            local.conn.close()
            local.conn = None
            if attempt:
                raise


def login(base, n):
    code = post(base, '/api/auth/code', {'phone': phone(n)})['code']
    return post(base, '/api/auth/login', {'phone': phone(n), 'code': code})['token']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--users', type=int, default=150_000)
    parser.add_argument('--base-url', default=APP_URL)
    parser.add_argument('--workers', type=int, default=32)
    args = parser.parse_args()
    if not 1 <= args.users <= MAX_USERS:
        raise SystemExit(f'--users must be between 1 and {MAX_USERS}')
    base = urlsplit(args.base_url)

    try:
        first = login(base, 1)
    except (ApiError, OSError) as error:
        raise SystemExit(f'First login failed ({error}).\nIs bench/run-app.sh running on {args.base_url}, '
                         'and has benchctl.py seed been run? The dev app does not know benchmark accounts.')
    tokens = [None] * args.users
    tokens[0] = first

    def work(n):
        tokens[n - 1] = login(base, n)
        if n % 10_000 == 0:
            print(f'  {n} / {args.users}', flush=True)

    with ThreadPoolExecutor(args.workers) as pool:
        for _ in pool.map(work, range(2, args.users + 1)):
            pass

    TOKENS.parent.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(TOKENS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as out:
        json.dump(tokens, out)
    print(f'Saved {len(tokens)} tokens to {TOKENS.relative_to(TOKENS.parents[2])} (gitignored).')


if __name__ == '__main__':
    main()
