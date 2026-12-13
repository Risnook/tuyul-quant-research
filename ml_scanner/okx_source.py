"""Bounded read-only OKX evidence. All prices/trades here are token-wide diagnostics."""
import base64
import hashlib
import hmac
import json
import math
import os
import re
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener
from ml_scanner import okx_diagnostic

HOST = 'https://web3.okx.com'
PREFIX = '/api/v6/dex/market/'
ALLOWED = frozenset(('token/hot-token', 'leaderboard/list', 'historical-candles', 'trades'))
SOL = 'So11111111111111111111111111111111111111112'
BUDGET = 12
PAGE = 500

class Unavailable(Exception):
    pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def address(x):
    return isinstance(x, str) and bool(re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{32,44}', x))

def num(x):
    v = float(x)
    if not math.isfinite(v):
        raise ValueError('nonfinite')
    return v

def sign(secret, stamp, path):
    return base64.b64encode(hmac.digest(secret.encode(), (stamp + 'GET' + path).encode(), hashlib.sha256)).decode()

class Client:
    def __init__(self, deadline, credentials=None):
        self.deadline = deadline
        self.calls = 0
        self.last = -1e9
        self.blocked = None
        self.diagnostic = None
        self.credentials = credentials if credentials is not None else tuple(os.environ.get(k, '') for k in ('OKX_API_KEY', 'OKX_SECRET_KEY', 'OKX_PASSPHRASE'))
        if not all(self.credentials):
            self.blocked = 'MISSING_CREDENTIALS'
        self.opener = build_opener(NoRedirect())

    def get(self, endpoint, **params):
        if endpoint not in ALLOWED:
            raise Unavailable('ENDPOINT_NOT_ALLOWED')
        if self.blocked:
            raise Unavailable(self.blocked)
        if self.calls >= BUDGET:
            raise Unavailable('REQUEST_BUDGET_EXHAUSTED')
        delay = max(0., 1.0 - (time.monotonic() - self.last))
        if time.monotonic() + delay + 10 >= self.deadline:
            raise Unavailable('DEADLINE')
        time.sleep(delay)
        path = PREFIX + endpoint + '?' + urlencode(params)
        stamp = datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        key, secret, phrase = self.credentials
        req = Request(HOST + path, method='GET', headers={'OK-ACCESS-KEY':key, 'OK-ACCESS-SIGN':sign(secret, stamp, path), 'OK-ACCESS-PASSPHRASE':phrase, 'OK-ACCESS-TIMESTAMP':stamp})
        self.calls += 1
        self.last = time.monotonic()
        headers, status, body = None, None, b''
        redactions = (*self.credentials, req.get_header('Ok-access-sign'))
        try:
            with self.opener.open(req, timeout=10) as response:
                headers, status = response.headers, response.status
                body = response.read(8_000_001)
            if len(body) > 8_000_000:
                raise ValueError('size')
            data = json.loads(body)
            if not isinstance(data, dict) or str(data.get('code')) != '0' or not isinstance(data.get('data'), list):
                self.blocked = 'API_NON_SUCCESS_OR_SCHEMA'
                self.diagnostic = okx_diagnostic.evidence(endpoint, status, headers, body, redactions)
                raise Unavailable(self.blocked)
            return data['data']
        except HTTPError as exc:
            self.blocked = 'HTTP_' + str(exc.code)
            self.diagnostic = okx_diagnostic.from_http_error(endpoint, exc, redactions)
        except (URLError, TimeoutError, OSError, ValueError, RecursionError):
            self.blocked = 'NETWORK_OR_SCHEMA'
            self.diagnostic = okx_diagnostic.evidence(endpoint, status, headers, body, redactions)
        raise Unavailable(self.blocked)


def discovery(client, errors):
    groups = {}
    for frame in ('1', '2'):
        try:
            rows = client.get('token/hot-token', chainIndex='501', rankingType='4', rankBy='5', rankingTimeFrame=frame, riskFilter='false', limit='100')
            groups['OKX_HOT_VOLUME_' + frame] = list(dict.fromkeys(r['tokenContractAddress'] for r in rows if isinstance(r, dict) and str(r.get('chainIndex')) == '501' and address(r.get('tokenContractAddress')) and r['tokenContractAddress'] != SOL))
        except Unavailable as exc:
            errors.append('OKX discovery: ' + str(exc))
            break
    return groups


def leaderboard(client):
    rows = client.get('leaderboard/list', chainIndex='501', timeFrame='4', sortBy='1', walletType='3')
    return {r['walletAddress'] for r in rows if isinstance(r, dict) and address(r.get('walletAddress'))}


def candle_proxy(data, end):
    wanted = set(range((end-900)*1000, end*1000, 60000))
    bars = {}
    try:
        for r in data:
            ts = int(r[0])
            if ts not in wanted:
                continue
            if ts in bars or str(r[7]) != '1':
                return None
            o,h,l,c = map(num,r[1:5])
            if min(o,h,l,c) <= 0 or not l <= min(o,c) <= max(o,c) <= h:
                return None
            bars[ts] = (h,c)
        if set(bars) != wanted:
            return None
        return 1 - bars[max(wanted)][1] / max(v[0] for v in bars.values())
    except (ValueError, TypeError, IndexError, KeyError):
        return None


def trade_pages(client, mint, end, max_pages=2):
    """Paginate documented earlier-ID cursor; never assert pool/window completeness."""
    records, seen, cursors = [], {}, set()
    after = None
    oldest = None
    for _ in range(min(2, max_pages)):
        params = dict(chainIndex='501', tokenContractAddress=mint, limit=str(PAGE))
        if after is not None:
            params['after'] = after
        try:
            page = client.get('trades', **params)
        except Unavailable as exc:
            return records, 'PARTIAL_' + str(exc)
        if not page:
            return records, 'EMPTY_PAGE'
        if len(page) > PAGE:
            return records, 'SCHEMA_UNKNOWN'
        try:
            times = [int(r['time']) for r in page]
            if any(a < b for a,b in zip(times,times[1:])) or (oldest is not None and times[0] > oldest):
                return records, 'UNORDERED_PAGE'
            for r in page:
                ident = r['id']
                if not isinstance(ident, str) or not ident or str(r['chainIndex']) != '501' or r['tokenContractAddress'] != mint:
                    return records, 'IDENTITY_MISMATCH'
                if ident in seen:
                    if seen[ident] != r:
                        return records, 'CONFLICTING_DUPLICATE'
                    continue
                seen[ident] = r
                records.append(r)
            oldest = times[-1]
            after = page[-1]['id']
            if oldest < (end-900)*1000:
                return records, 'START_BOUNDARY_OBSERVED'
            if after in cursors:
                return records, 'CURSOR_STALLED'
            cursors.add(after)
            if len(page) < PAGE:
                return records, 'SHORT_PAGE_NO_BOUNDARY'
        except (KeyError, ValueError, TypeError, IndexError):
            return records, 'SCHEMA_UNKNOWN'
    return records, 'PAGE_LIMIT'


def flow_sample(records, mint, end, leaders=None):
    buys = sells = prev_sells = 0.
    wallets, tagged = set(), set()
    accepted = rejected = current = 0
    for r in records:
        try:
            t = int(r['time'])
            if not (end-900)*1000 <= t < end*1000:
                continue
            side = r['type']
            legs = r['changedTokenInfo']
            if side not in ('buy','sell') or str(r.get('isFiltered')) != '0' or len(legs) != 2:
                raise ValueError()
            amounts = {x['tokenContractAddress']: num(x['amount']) for x in legs}
            if set(amounts) != {mint,SOL} or min(amounts.values()) <= 0:
                raise ValueError()
            wallet = r['userAddress']
            if not address(wallet):
                raise ValueError()
            accepted += 1
            if t >= (end-300)*1000:
                current += 1
                wallets.add(wallet)
                if leaders is not None and wallet in leaders and side == 'buy':
                    tagged.add(wallet)
                if side == 'buy': buys += amounts[SOL]
                else: sells += amounts[SOL]
            elif t >= (end-600)*1000 and side == 'sell':
                prev_sells += amounts[SOL]
        except (KeyError, ValueError, TypeError, IndexError):
            rejected += 1
    return dict(scope='MINT_WIDE_SAMPLE_NOT_POOL', records=len(records), accepted_15m=accepted, rejected_15m=rejected, buy_sol5m_sample=buys if current else None, sell_sol5m_sample=sells if current else None, net_sol5m_sample=buys-sells if current else None, sell_ratio_sample=sells/prev_sells if current and prev_sells>0 else None, wallets5m_sample=len(wallets) if current else None, current_leaderboard_buyers5m_sample=len(tagged) if current and leaders is not None else None, smart_proxy='SMART_PROXY_UNAVAILABLE')


def diagnose(client, row, end, leaders=None):
    """Return a namespaced report only, never write legacy features/gates."""
    mint = row['ca']
    result = dict(scope='DIAGNOSTIC_ONLY', window_end_utc=datetime.fromtimestamp(end,timezone.utc).isoformat(), smart_proxy='SMART_PROXY_UNAVAILABLE', pool_equivalence='UNVERIFIED')
    try:
        data = client.get('historical-candles', chainIndex='501', tokenContractAddress=mint, bar='1m', after=str(end*1000), limit='20')
        result['candle_dd15_token_price_proxy'] = candle_proxy(data,end)
        result['candle_scope'] = 'TOKEN_PRICE_NOT_POOL_SOL'
        records, status = trade_pages(client,mint,end)
        result['pagination_status'] = status
        result['flow'] = flow_sample(records,mint,end,leaders)
    except Unavailable as exc:
        result['blocker'] = str(exc)
    return result
