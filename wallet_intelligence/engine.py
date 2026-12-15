"""Read-only OKX wallet pilot. Exploratory only; no execution or legacy gate changes."""
import argparse
import base64
import hashlib
import hmac
import json
import math
import os
import re
import time
import statistics
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener
from ml_scanner import okx_diagnostic

HOST = 'https://web3.okx.com'
PREFIX = '/api/v6/dex/market/'
ENDPOINTS = {'leaderboard/supported/chain', 'leaderboard/list', 'portfolio/dex-history', 'historical-candles'}
MAX_CALLS = 300
MINUTE = 60000
DAY = 86400000


class Blocked(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def signature(secret, stamp, path):
    return base64.b64encode(hmac.new(secret.encode(), (stamp + 'GET' + path).encode(), hashlib.sha256).digest()).decode()


class Client:
    def __init__(self, key, secret, phrase, budget=MAX_CALLS):
        if not all((key, secret, phrase)):
            raise Blocked('MISSING_CREDENTIALS')
        self.key, self.secret, self.phrase = key, secret, phrase
        self.budget = min(MAX_CALLS, max(0, budget))
        self.calls = 0
        self.last = 0.0
        self.stop = None
        self.diagnostic = None
        self.opener = build_opener(NoRedirect())

    def get(self, endpoint, **params):
        if endpoint not in ENDPOINTS:
            raise Blocked('ENDPOINT_NOT_ALLOWED')
        if self.stop or self.calls >= self.budget:
            raise Blocked(self.stop or 'BUDGET_EXHAUSTED')
        path = PREFIX + endpoint + ('?' + urlencode(params) if params else '')
        time.sleep(max(0, 1.0 - (time.monotonic() - self.last)))
        stamp = datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        req = Request(HOST + path, method='GET', headers={'OK-ACCESS-KEY': self.key, 'OK-ACCESS-SIGN': signature(self.secret, stamp, path), 'OK-ACCESS-PASSPHRASE': self.phrase, 'OK-ACCESS-TIMESTAMP': stamp})
        self.calls += 1
        self.last = time.monotonic()
        headers, status, body = None, None, b''
        redactions = (self.key, self.secret, self.phrase, req.get_header('Ok-access-sign'))
        try:
            with self.opener.open(req, timeout=10) as response:
                headers, status = response.headers, response.status
                body = response.read(8_000_001)
                if len(body) > 8_000_000:
                    raise Blocked('RESPONSE_TOO_LARGE')
                data = json.loads(body)
            if not isinstance(data, dict) or str(data.get('code')) != '0' or 'data' not in data:
                self.stop = 'API_NON_SUCCESS'
                raise Blocked(self.stop)
            return data['data']
        except HTTPError as exc:
            self.stop = 'HTTP_' + str(exc.code)
            self.diagnostic = okx_diagnostic.from_http_error(endpoint, exc, redactions)
        except (URLError, TimeoutError, OSError, ValueError, Blocked, RecursionError):
            self.stop = self.stop or 'API_OR_NETWORK_ERROR'
            self.diagnostic = okx_diagnostic.evidence(endpoint, status, headers, body, redactions)
        raise Blocked(self.stop)


def address(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{32,44}', value))


def number(value):
    x = float(value)
    if not math.isfinite(x):
        raise ValueError('nonfinite')
    return x


def discover(client):
    picked = {}
    for kind in ('3', None):
        params = dict(chainIndex='501', timeFrame='4', sortBy='1')
        if kind:
            params['walletType'] = kind
        rows = client.get('leaderboard/list', **params)
        if not isinstance(rows, list):
            raise Blocked('LEADERBOARD_SCHEMA')
        n = 0
        for row in rows:
            w = row.get('walletAddress') if isinstance(row, dict) else None
            if address(w) and w not in picked and n < 10:
                picked[w] = 'smart_tagged' if kind else 'unfiltered_top_pnl'
                n += 1
    return picked


def history(client, wallet, start, end):
    rows, cursors, identities = [], set(), set()
    cursor = None
    for _ in range(10):
        p = dict(chainIndex='501', walletAddress=wallet, begin=str(start), end=str(end), limit='100')
        if cursor:
            p['cursor'] = cursor
        data = client.get('portfolio/dex-history', **p)
        if not isinstance(data, dict) or not isinstance(data.get('transactionList'), list) or 'cursor' not in data:
            return rows, 'SCHEMA_UNKNOWN'
        page = data['transactionList']
        for row in page:
            if not isinstance(row, dict):
                return rows, 'SCHEMA_UNKNOWN'
            k = json.dumps(row, sort_keys=True)
            if k in identities:
                return rows, 'DUPLICATE_AMBIGUOUS'
            identities.add(k)
            rows.append(row)
        if len(rows) >= 1000:
            return rows, 'CAPPED'
        cursor = str(data['cursor'] or '')
        if cursor in ('', '0'):
            return rows, 'PAGINATION_ENDED'
        if cursor in cursors or not page:
            return rows, 'CURSOR_STALLED'
        cursors.add(cursor)
    return rows, 'CAPPED'


def episodes(rows, start, end):
    """Observed flat-to-flat positions; no claim opening inventory/fees known."""
    groups, out, unknown = {}, [], 0
    for r in rows:
        try:
            mint, typ, ts = r['tokenContractAddress'], str(r['type']), int(r['time'])
            if not address(mint) or str(r['chainIndex']) != '501' or not start <= ts <= end:
                raise ValueError()
            groups.setdefault(mint, []).append((ts, typ, r))
        except (ValueError, TypeError, KeyError):
            return [], len(rows) or 1
    for mint, events in groups.items():
        events.sort(key=lambda x: x[0])
        if any(x[1] not in ('1', '2') for x in events) or len({x[0] for x in events}) != len(events):
            unknown += 1
            continue
        pos = buy = sell = 0.0
        opened = None
        local = []
        try:
            for ts, typ, row in events:
                amt, usd = number(row['amount']), number(row['valueUsd'])
                if min(amt, usd) <= 0:
                    raise ValueError()
                if typ == '1':
                    if opened is None:
                        opened = ts
                    pos += amt
                    buy += usd
                else:
                    if opened is None or amt > pos + max(1e-9, pos * 1e-8):
                        raise ValueError()
                    pos -= amt
                    sell += usd
                    if abs(pos) <= max(1e-9, amt * 1e-8):
                        local.append(dict(mint=mint, entry=opened, exit=ts, gross_return=sell / buy - 1))
                        pos = buy = sell = 0.0
                        opened = None
            if opened is not None:
                unknown += 1
            out.extend(local)
        except (ValueError, TypeError, KeyError, ZeroDivisionError):
            unknown += 1
    return out, unknown


def features(candles, entry):
    end = entry // MINUTE * MINUTE
    wanted = list(range(end - 15 * MINUTE, end, MINUTE))
    bars = {}
    try:
        for r in candles:
            ts = int(r[0])
            if ts not in wanted:
                continue
            if str(r[7]) != '1' or ts in bars:
                return None
            o, h, l, c, v = map(number, (r[1], r[2], r[3], r[4], r[6]))
            if min(o, h, l, c) <= 0 or v < 0 or not l <= min(o, c) <= max(o, c) <= h:
                return None
            bars[ts] = (o, h, l, c, v)
        a = [bars[t] for t in wanted]
        prev = sum(x[4] for x in a[-10:-5])
        if prev <= 0:
            return None
        return [1 - a[-1][3] / max(x[1] for x in a), a[-1][3] / a[0][0] - 1, a[-1][3] / a[-5][0] - 1, math.log1p(sum(x[4] for x in a[-5:])), sum(x[4] for x in a[-5:]) / prev]
    except (ValueError, TypeError, KeyError, IndexError):
        return None


def wallet_features(batch, entry):
    prior = [r for r in batch if r['exit'] < entry]
    n = len(prior)
    return [math.log1p(n), sum(r['gross_return'] > .05 for r in prior) / n if n else 0., statistics.median(r['gross_return'] for r in prior) if n else 0., math.log1p(statistics.median((r['exit'] - r['entry']) / MINUTE for r in prior)) if n else 0.]


def fit(rows, *, cut=None):
    """Exploratory chronological train/holdout, purge overlapping exits; no tuning."""
    rows = sorted(rows, key=lambda r: r['entry'])
    if len(rows) < 60:
        return {'status': 'INSUFFICIENT_ROWS', 'rows': len(rows)}
    if cut is None:
        cut = rows[int(len(rows) * .7)]['entry']
    train = [r for r in rows if r['exit'] < cut and r['entry'] < cut]
    hold = [r for r in rows if r['entry'] >= cut]
    if len(train) < 30 or len(hold) < 15 or len({r['gross_return'] > .05 for r in train}) < 2:
        return {'status': 'INSUFFICIENT_SPLIT', 'train': len(train), 'holdout': len(hold)}
    dim = len(train[0]['x'])
    means = [sum(r['x'][i] for r in train) / len(train) for i in range(dim)]
    scales = [max(1e-8, math.sqrt(sum((r['x'][i] - means[i]) ** 2 for r in train) / len(train))) for i in range(dim)]
    def vector(r):
        return [1.] + [max(-10., min(10., (x - m) / s)) for x, m, s in zip(r['x'], means, scales)]
    w = [0.] * (dim + 1)
    def predict(x):
        return 1 / (1 + math.exp(-max(-40., min(40., sum(a*b for a, b in zip(w, x))))))
    for _ in range(200):
        grad = [0.] * len(w)
        for r in train:
            x = vector(r)
            error = predict(x) - int(r['gross_return'] > .05)
            grad = [g + error * v for g, v in zip(grad, x)]
        w = [v - .1 * (g / len(train) + (.01 * v if i else 0)) for i, (v, g) in enumerate(zip(w, grad))]
    selected = [r for r in hold if predict(vector(r)) >= .5]
    def metrics(rs, cost):
        a = [r['gross_return'] - cost for r in rs]
        losses = -sum(x for x in a if x < 0)
        return dict(n=len(a), win_rate=sum(x > 0 for x in a)/len(a) if a else None, expectancy=sum(a)/len(a) if a else None, pf=sum(x for x in a if x > 0)/losses if losses else None)
    return dict(status='EXPLORATORY_ONLY', train=len(train), holdout=len(hold), purged=len(rows)-len(train)-len(hold), selected=len(selected), baseline={str(c):metrics(hold,c) for c in (.02,.05,.10)}, model={str(c):metrics(selected,c) for c in (.02,.05,.10)})


def run(client, mode, now):
    report = dict(mode=mode, as_of_ms=now, status='NOT_VALIDATED', live=False, paper_signals=0, smart_proxy='SMART_PROXY_UNAVAILABLE', calls=0, wallets=0, history_status={}, unknown_positions=0, observed_closed=0, feature_rows=0)
    raw = {'histories': {}, 'candles': [], 'features': []}
    try:
        chains = client.get('leaderboard/supported/chain')
        report['probe_nonempty'] = bool(chains)
        if not isinstance(chains, list) or not any(isinstance(x, dict) and str(x.get('chainIndex')) == '501' for x in chains):
            raise Blocked('SOLANA_SUPPORT_UNVERIFIED')
        if mode == 'pilot':
            wallets = discover(client)
            report['wallets'] = len(wallets)
            report['cohorts'] = {k: list(wallets.values()).count(k) for k in set(wallets.values())}
            candidates = []
            for w in wallets:
                rows, status = history(client, w, now - 30 * DAY, now)
                raw['histories'][w] = {'cohort':wallets[w], 'status':status, 'rows':rows}
                report['history_status'][status] = report['history_status'].get(status, 0) + 1
                if status != 'PAGINATION_ENDED':
                    continue
                closed, unknown = episodes(rows, now - 30 * DAY, now)
                report['unknown_positions'] += unknown
                candidates.append(closed)
            report['observed_closed'] = sum(map(len, candidates))
            closed_all = [r for batch in candidates for r in batch]
            report['observed_behavior'] = {
                'median_holding_minutes': statistics.median((r['exit']-r['entry'])/MINUTE for r in closed_all) if closed_all else None,
                'median_gross_return': statistics.median(r['gross_return'] for r in closed_all) if closed_all else None,
            }
            # Round-robin wallets; evenly spread through each wallet history, no return-based selection.
            for batch in candidates:
                batch.sort(key=lambda r:r['entry'])
            for i in range(5):
                for batch in candidates:
                    if i >= len(batch):
                        continue
                    r = batch[i * len(batch) // min(5, len(batch))]
                    data = client.get('historical-candles', chainIndex='501', tokenContractAddress=r['mint'], bar='1m', after=str(r['entry']//MINUTE*MINUTE), limit='20')
                    raw['candles'].append({'mint':r['mint'], 'entry':r['entry'], 'bars':data})
                    x = features(data, r['entry'])
                    if x is not None:
                        raw['features'].append(dict(r, x=x + wallet_features(batch, r['entry'])))
    except Blocked as exc:
        report['blocker'] = str(exc)
    report['calls'] = client.calls
    report['okx_diagnostic'] = getattr(client, 'diagnostic', None)
    report['feature_rows'] = len(raw['features'])
    report['research'] = fit(raw['features'])
    return report, raw


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--mode', choices=['probe','pilot'], default='probe')
    args = p.parse_args()
    out = Path('wallet_intelligence_out')
    out.mkdir(exist_ok=True)
    try:
        client = Client(*(os.environ.get(n, '') for n in ('OKX_API_KEY','OKX_SECRET_KEY','OKX_PASSPHRASE')))
        report, raw = run(client, args.mode, int(time.time()*1000))
    except Blocked as exc:
        report, raw = {'status':'NOT_VALIDATED','blocker':str(exc),'paper_signals':0,'live':False}, {}
    (out/'report.json').write_text(json.dumps(report, indent=2, allow_nan=False))
    if os.environ.get('REPOSITORY_PRIVATE') == 'true':
        (out/'private_research.json').write_text(json.dumps(raw, allow_nan=False))
    print(json.dumps(report, indent=2, allow_nan=False))
    if 'blocker' in report:
        raise SystemExit(2)


if __name__ == '__main__':
    main()
