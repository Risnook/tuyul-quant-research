"""Free-tier read-only clients. No redirects, retries, billing or transaction submission."""
import json
import math
import os
import re
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, HTTPRedirectHandler, build_opener
from urllib.parse import urlencode

MADE_HOST = "https://madeonsol.com/api/v1"
HELIUS_HOST = "https://mainnet.helius-rpc.com/"
MADE_LIMIT = 65
HELIUS_LIMIT = 120
BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
SOL = "So11111111111111111111111111111111111111112"
class Blocked(Exception): pass
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def valid58(value,size):
    if not isinstance(value,str) or not 1<=len(value)<=88: return False
    try:
        n=0
        for c in value: n=n*58+BASE58.index(c)
        return len(value)-len(value.lstrip("1"))+(n.bit_length()+7)//8==size
    except ValueError: return False

def address(s): return valid58(s,32)
def signature(s): return valid58(s,64)
def number(v):
    x=float(v)
    if not math.isfinite(x): raise ValueError("nonfinite")
    return x

def timestamp(s):
    t=datetime.fromisoformat(s.replace("Z","+00:00"))
    if t.tzinfo is None: raise ValueError("timezone")
    return int(t.timestamp()*1000)

class Client:
    def __init__(self,kind,budget,deadline,key=None):
        if kind not in ("madeonsol","helius"): raise ValueError("provider")
        self.kind=kind
        self.key=key if key is not None else os.environ.get({"madeonsol":"MADEONSOL_API_KEY","helius":"HELIUS_API_KEY"}[kind],"")
        self.budget=min(max(0,budget),MADE_LIMIT if kind=="madeonsol" else HELIUS_LIMIT)
        self.deadline=deadline
        self.calls=0
        self.last=-1e9
        self.diagnostic=None
        self.blocked=None if self.key else "MISSING_CREDENTIALS"
        self.opener=build_opener(NoRedirect())

    def request(self,method,params=None):
        if self.kind=="madeonsol":
            if method not in ("/kol/feed","/kol/leaderboard","/alpha/leaderboard"):
                raise Blocked("ENDPOINT_NOT_ALLOWED")
            url=MADE_HOST+method+("?" + urlencode(params) if params else "")
            req=Request(url,headers={"Authorization":"Bearer "+self.key,"Accept":"application/json"})
        else:
            if method not in ("getSlot","getSignaturesForAddress","getTransaction","getAccountInfo","getTransactionsForAddress"):
                raise Blocked("ENDPOINT_NOT_ALLOWED")
            if method=="getTransactionsForAddress":
                if not isinstance(params,list) or len(params)!=2 or not address(params[0]) or not isinstance(params[1],dict):
                    raise Blocked("HISTORY_QUERY_INVALID")
                opts=params[1]
                if type(opts.get("limit")) is not int or not 1<=opts["limit"]<=7 or opts.get("transactionDetails")!="full":
                    raise Blocked("HISTORY_QUERY_BUDGET")
            url=HELIUS_HOST+"?"+urlencode({"api-key":self.key})
            body=json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params or []}).encode()
            req=Request(url,data=body,headers={"Content-Type":"application/json"})
        if self.blocked: raise Blocked(self.blocked)
        if self.calls>=self.budget: raise Blocked("BUDGET_EXHAUSTED")
        delay=max(0,(1.1 if self.kind=="madeonsol" else .25)-(time.monotonic()-self.last))
        if time.monotonic()+delay+10>=self.deadline: raise Blocked("DEADLINE")
        time.sleep(delay)
        self.calls+=1
        self.last=time.monotonic()
        try:
            with self.opener.open(req,timeout=10) as resp:
                raw=resp.read(8_000_001)
            if len(raw)>8_000_000:
                self.diagnostic={"kind":"RESPONSE_TOO_LARGE"}
                raise ValueError("response")
            try:data=json.loads(raw)
            except (ValueError,RecursionError):
                self.diagnostic={"kind":"INVALID_JSON"}
                raise
            if isinstance(data,dict) and data.get("error"):
                error=data["error"]
                code=error.get("code") if isinstance(error,dict) else None
                self.diagnostic={"kind":"RPC_ERROR" if self.kind=="helius" else "API_ERROR","code":code if type(code) is int and abs(code)<=99999999 else None}
                raise ValueError("api")
            if not isinstance(data,dict) or data.get("success") is False:
                self.diagnostic={"kind":"RESPONSE_SCHEMA"}
                raise ValueError("api")
            if self.kind=="helius":
                if "result" not in data or data.get("id")!=1:
                    self.diagnostic={"kind":"RPC_SCHEMA"}
                    raise ValueError("rpc")
                return data["result"]
            return data
        except HTTPError as e:
            self.blocked="HTTP_"+str(e.code)
            self.diagnostic={"kind":"HTTP_ERROR","status":e.code}
            e.close()
        except (URLError, OSError, TimeoutError, ValueError, RecursionError) as e:
            self.blocked="API_OR_NETWORK_ERROR"
            if self.diagnostic is None:
                self.diagnostic={"kind":"TIMEOUT" if isinstance(e,TimeoutError) else "NETWORK_OR_IO" if isinstance(e,(URLError,OSError)) else "RESPONSE_INVALID"}
        raise Blocked(self.blocked)

    def report(self):
        return {"calls":self.calls,"budget":self.budget,"blocked":self.blocked,"diagnostic":self.diagnostic}

def rows(data,key):
    r=data.get(key) if isinstance(data,dict) else None
    if not isinstance(r,list) or any(not isinstance(x,dict) for x in r): raise Blocked("SCHEMA_UNKNOWN")
    return r

def feed(client,**params):
    return client.request("/kol/feed",{"limit":100,**params})

def trade(row):
    try:
        wallet,mint,sig=row["wallet_address"],row["token_mint"],row["tx_signature"]
        side=row["action"]
        if not address(wallet) or not address(mint) or mint==SOL or not signature(sig) or side not in ("buy","sell"):
            return None
        sol,amount=number(row["sol_amount"]),number(row["token_amount"])
        if min(sol,amount)<=0: return None
        return {"wallet":wallet,"mint":mint,"sig":sig,"side":side,"sol":sol,"amount":amount,"ts":timestamp(row["traded_at"])}
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError): return None

def seeds(client):
    return list(dict.fromkeys(t["mint"] for r in rows(feed(client,action="buy"),"trades") if (t:=trade(r)) is not None))

def leaders(client):
    result={}
    for endpoint,params,label in (("/kol/leaderboard",{"period":"30d","limit":20,"sort":"pnl"},"KOL"),("/alpha/leaderboard",{"period":"30d","sort":"pnl","exclude_bots":"true"},"ALPHA")):
        data=client.request(endpoint,params)
        n=0
        for r in rows(data,"leaderboard"):
            w=r.get("wallet")
            if address(w) and w not in result and n<10:
                result[w]=label
                n+=1
    return result

def wallet_feed(client,wallet,start,end,max_pages=3):
    """KOL indexed feed only; a crossed start is not proof of complete wallet history."""
    out,seen,cursors=[],{},set()
    before=None
    for _ in range(max_pages):
        data=feed(client,kol=wallet,**({"before":before} if before else {}))
        page=rows(data,"trades")
        if len(page)>100:return out,"SCHEMA_UNKNOWN"
        if not page:return out,"EMPTY_PAGE_UNVERIFIED"
        ts=[]
        for r in page:
            t=trade(r)
            if not t or t["wallet"]!=wallet or t["ts"]>end:return out,"IDENTITY_OR_TIME_UNKNOWN"
            ts.append(t["ts"])
            key=t["sig"]
            if key in seen:
                if seen[key]!=t:return out,"AMBIGUOUS_MULTI_TRADE"
                continue
            seen[key]=t
            if t["ts"]>=start:out.append(t)
        if any(a<b for a,b in zip(ts,ts[1:])):return out,"UNORDERED"
        if min(ts)<start:return out,"START_BOUNDARY_OBSERVED"
        cursor=data.get("next_before")
        if not isinstance(cursor,str) or not cursor or cursor in cursors:return out,"CURSOR_MISSING_OR_STALLED"
        try:
            if timestamp(cursor)>min(ts) or (before and timestamp(cursor)>=timestamp(before)):return out,"CURSOR_NOT_OLDER"
        except (ValueError,AttributeError,OverflowError):return out,"CURSOR_INVALID"
        cursors.add(cursor);before=cursor
    return out,"PAGE_LIMIT_PARTIAL"

def tx_sample(client,sig,wallet,mint,pool=None):
    """Verify inclusion/success/owner token delta only; NOT swap or pool flow proof."""
    if not signature(sig) or not address(wallet) or not address(mint): return "INVALID_ID"
    tx=client.request("getTransaction",[sig,{"encoding":"jsonParsed","maxSupportedTransactionVersion":0,"commitment":"finalized"}])
    if not isinstance(tx,dict):return "TX_UNAVAILABLE"
    try:
        if tx["meta"]["err"] is not None or sig not in tx["transaction"]["signatures"]:return "TX_FAILED_OR_MISMATCH"
        keys=tx["transaction"]["message"]["accountKeys"]
        keys=[k["pubkey"] if isinstance(k,dict) else k for k in keys]
        if wallet not in keys or (pool and pool not in keys):return "ACCOUNT_NOT_OBSERVED"
        def total(side):
            matching=[b for b in tx["meta"][side] if b.get("owner")==wallet and b.get("mint")==mint]
            if not matching:return None
            return sum(number(b["uiTokenAmount"]["uiAmountString"]) for b in matching)
        a,b=total("preTokenBalances"),total("postTokenBalances")
        if a is None or b is None or a==b:return "TOKEN_DELTA_UNVERIFIED"
        return "BUY_DELTA_OBSERVED" if b>a else "SELL_DELTA_OBSERVED"
    except (KeyError,TypeError,ValueError,IndexError):return "TX_SCHEMA_UNKNOWN"

def pool_sample(client,pool):
    if not address(pool):return {"scope":"DIAGNOSTIC_ONLY","status":"INVALID_POOL"}
    data=client.request("getSignaturesForAddress",[pool,{"limit":100,"commitment":"finalized"}])
    if not isinstance(data,list):raise Blocked("SCHEMA_UNKNOWN")
    valid=[r for r in data if isinstance(r,dict) and signature(r.get("signature")) and type(r.get("blockTime")) is int]
    times=[r["blockTime"] for r in valid]
    return {"scope":"POOL_ADDRESS_ACTIVITY_NOT_SWAP_FLOW","records":len(data),"timestamped_unique":len({r["signature"] for r in valid}),"oldest_unix":min(times) if times else None,"latest_unix":max(times) if times else None,"capped":len(data)>=100,"smart_proxy":"SMART_PROXY_UNAVAILABLE"}

def probe(made,helius):
    result={}
    try:
        result["madeonsol"]={"status":"PASS" if rows(made.request("/kol/leaderboard",{"period":"30d","limit":1}),"leaderboard") else "EMPTY","calls":made.calls}
    except Blocked as e:result["madeonsol"]={"status":"BLOCKED","reason":str(e),"calls":made.calls}
    try:
        slot=helius.request("getSlot",[{"commitment":"finalized"}])
        result["helius"]={"status":"PASS" if type(slot) is int and slot>0 else "SCHEMA_UNKNOWN","calls":helius.calls}
    except Blocked as e:result["helius"]={"status":"BLOCKED","reason":str(e),"calls":helius.calls}
    return result
