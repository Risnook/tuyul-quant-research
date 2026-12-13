"""Multi-source experimental watchlist. No trading, signing or scheduled scans."""
import argparse
import datetime as dt
from collections import Counter
from ml_scanner.canonical_pool import pool as canonical_pool
import base64
import hashlib
import json
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from ml_scanner import scanner as core
from ml_scanner import entry_timing as timing
from ml_scanner import okx_source
from ml_scanner import free_sources as free

DEX="https://api.dexscreener.com"
GECKO=core.ROOT
RPC="https://api.mainnet.solana.com"
PUMPDATA="https://pumpdata.fun"
PUMP="pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
CPMM="CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C"
SPL="TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
ALPH="123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
Invalid=core.Invalid
RateStop=core.RateStop

def b58(b):
    n=int.from_bytes(b,"big")
    s=""
    while n:
        n,r=divmod(n,58)
        s=ALPH[r]+s
    return "1"*(len(b)-len(b.lstrip(b"\0")))+s

def discriminator(name):
    return hashlib.sha256(("account:"+name).encode()).digest()[:8]

class Client:
    def __init__(self,root,interval,budget,deadline):
        self.root=root
        self.interval=interval
        self.budget=budget
        self.deadline=deadline
        self.last=None
        self.calls=0
        self.hits=0
        self.blocked=None
        self.cache={}
    def call(self,path="",params=None,body=None,ttl=0):
        url=self.root+path+("?" + urlencode(params) if params else "")
        payload=json.dumps(body,sort_keys=True).encode() if body is not None else None
        key=(url,payload)
        now=time.monotonic()
        if self.blocked:
            raise RateStop(self.blocked)
        if ttl and key in self.cache:
            saved,data=self.cache[key]
            if now-saved<=ttl:
                self.hits+=1
                return data
        if self.calls>=self.budget:
            raise RateStop("request budget exhausted")
        delay=max(0,self.interval-(now-self.last)) if self.last is not None else 0
        if now+delay+15>=self.deadline:
            raise RateStop("wall-clock budget exhausted")
        time.sleep(delay)
        self.last=time.monotonic()
        self.calls+=1
        headers={"Accept":"application/json","User-Agent":"TUYUL-ML-research/1.7"}
        if payload is not None:
            headers["Content-Type"]="application/json"
        try:
            with urlopen(Request(url,data=payload,headers=headers),timeout=12) as response:
                data=json.load(response)
        except HTTPError as e:
            if e.code in (401,402,403,429):
                self.blocked="HTTP "+str(e.code)+"; provider stopped; Retry-After="+str((e.headers or {}).get("Retry-After","unknown"))
                raise RateStop(self.blocked) from e
            raise Invalid("HTTP "+str(e.code)) from e
        if isinstance(data,dict) and data.get("error"):
            err=data["error"]
            if isinstance(err,dict) and err.get("code") in (429,403,-32005):
                self.blocked="provider RPC limit/unavailable: "+str(err)
                raise RateStop(self.blocked)
            raise Invalid("provider error: "+str(err))
        if ttl:
            self.cache[key]=(time.monotonic(),data)
        return data
    def rpc(self,method,params=None,ttl=0):
        return self.call(body={"jsonrpc":"2.0","id":1,"method":method,"params":params or []},ttl=ttl)["result"]

def dex_pair(x):
    if x.get("chainId")!="solana":
        raise Invalid("not Solana")
    base=x["baseToken"]["address"]
    quote=x["quoteToken"]["address"]
    pool=x["pairAddress"]
    if quote!=core.SOL or base==core.SOL or not core.address(base) or not core.address(pool):
        raise Invalid("unsupported orientation")
    liq=x.get("liquidity") or {}
    tx=x.get("txns") or {}
    return {"pool":pool,"ca":base,"name":str(x["baseToken"].get("symbol",base)),
            "dex":x.get("dexId",""),"chart":"https://dexscreener.com/solana/"+pool,
            "liquidity_usd":liq.get("usd"),"market_cap_usd":x.get("marketCap"),"fdv_usd":x.get("fdv"),
            "discovery_volume5m_usd":(x.get("volume") or {}).get("m5"),
            "discovery_quote_reserve_proxy":liq.get("quote"),
            "discovery_buy5m":(tx.get("m5") or {}).get("buys"),
            "discovery_sell5m":(tx.get("m5") or {}).get("sells"),
            "discovery_change5m":(x.get("priceChange") or {}).get("m5"),
            "discovery_change1h":(x.get("priceChange") or {}).get("h1"),
            "discovery_change6h":(x.get("priceChange") or {}).get("h6"),
            "discovery_change24h":(x.get("priceChange") or {}).get("h24"),
            "pair_created_ms":x.get("pairCreatedAt"),
            "discovery_retrieved_utc":core.utc(time.time())}

def pool_vault(account,mint):
    """Verify on-chain program, discriminator, pair identity and vault offset."""
    owner=account["owner"]
    data=base64.b64decode(account["data"][0],validate=True)
    if owner==PUMP and len(data)>=203 and data[:8]==discriminator("Pool"):
        m0,m1,v0,v1=43,75,139,171
    elif owner==CPMM and len(data)>=232 and data[:8]==discriminator("PoolState"):
        m0,m1,v0,v1=168,200,72,104
    else:
        raise Invalid("unsupported pool program/layout")
    a,b=b58(data[m0:m0+32]),b58(data[m1:m1+32])
    if {a,b}!={mint,core.SOL}:
        raise Invalid("RPC pool mint mismatch")
    off=v0 if a==core.SOL else v1
    vault=b58(data[off:off+32])
    if not core.address(vault) or vault=="1"*32:
        raise Invalid("invalid vault")
    return vault,owner

def vault_amount(account):
    if account["owner"]!=SPL:
        raise Invalid("not SPL token vault")
    p=account["data"]["parsed"]["info"]
    a=p["tokenAmount"]
    if p["mint"]!=core.SOL or a["decimals"]!=9 or p.get("state")!="initialized":
        raise Invalid("not initialized WSOL vault")
    raw=a["amount"]
    if not isinstance(raw,str) or not raw.isdigit():
        raise Invalid("invalid vault amount")
    return int(raw)/1e9

def reserve_rpc(rpc,p):
    a=rpc.rpc("getAccountInfo",[p["pool"],{"encoding":"base64","commitment":"confirmed"}],ttl=30)
    if not a["value"]:
        raise Invalid("pool account absent")
    vault,program=pool_vault(a["value"],p["ca"])
    b=rpc.rpc("getAccountInfo",[vault,{"encoding":"jsonParsed","commitment":"confirmed","minContextSlot":a["context"]["slot"]}],ttl=10)
    if not b["value"] or b["context"]["slot"]<a["context"]["slot"]:
        raise Invalid("vault absent or stale slot")
    return {"reserve_sol":vault_amount(b["value"]),"reserve_vault":vault,
            "reserve_program":program,"reserve_slot":b["context"]["slot"],
            "reserve_source":"RPC_WSOL_VAULT_BALANCE","reserve_retrieved_utc":core.utc(time.time()),
            "reserve_observed_utc":None,"reserve_semantics":"gross WSOL vault; fees not subtracted"}

def chunks(a,n):
    for i in range(0,len(a),n):
        yield a[i:i+n]

def graduation_seeds(body,day,now):
    if body.get("day",day)!=day or not isinstance(body.get("graduations"),list):
        raise Invalid("invalid graduation day/schema")
    items=body["graduations"]
    if "columns" in body:
        items=[dict(zip(body["columns"],v,strict=True)) for v in items]
    if body.get("complete") is not True or body.get("more") or body.get("count",len(items))!=len(items):
        raise Invalid("incomplete graduation feed")
    result=[]
    for x in items:
        if not core.address(x.get("mint")):continue
        try:
            t=x.get("ts",x.get("graduated_at"))
            t=core.timestamp(t) if isinstance(t,str) and not t.isdigit() else int(t)
            if t>now or dt.datetime.fromtimestamp(t,dt.timezone.utc).date().isoformat()!=day:continue
            result.append((t,x["mint"]))
        except (ValueError,TypeError,OverflowError,OSError):continue
    return [m for _,m in sorted(result,reverse=True)]

def extra_discovery(pump,errors):
    seeds=[]
    now=time.time()
    today=dt.datetime.fromtimestamp(now,dt.timezone.utc).date()
    # Historical date samples, not an age cutoff or complete market archive.
    for i in (0,1,2,7,30,90,365):
        day=(today-dt.timedelta(days=i)).isoformat()
        try:
            data=pump.call("/graduations/"+day+".json",ttl=60)
            seeds.append(graduation_seeds(data,day,now))
        except Exception as e:
            errors.append("PumpData graduations "+day+": "+str(e))
            if pump.blocked:break
    return interleave_seeds(seeds,sum(map(len,seeds)))

def pump_bars(body,p,end):
    # A mint-wide series is permitted only for canonical PumpSwap pool; require
    # post-migration coverage via verified canonical identity, and explicit SOL series.
    if canonical_pool(p["ca"])!=p["pool"]:
        raise Invalid("not canonical PumpSwap pool")
    if (body.get("mint")!=p["ca"] or body.get("quote")!="SOL" or body.get("res")!="1m"
            or body.get("more") is not False or not isinstance(body.get("candles"),list)):
        raise Invalid("PumpData candle identity or coverage")
    rows=[]
    last=-1
    for x in body["candles"]:
        if len(x)!=7 or type(x[0]) is not int or x[0]%60000 or x[0]<=last:
            raise Invalid("invalid PumpData sequence")
        last=x[0]
        if end-900<=x[0]//1000<end:
            if None in x[1:6]:raise Invalid("PumpData empty candle")
            rows.append([x[0]//1000,*x[1:6]])
    return rows

def read_bars(gecko,pump,p,end,row,observed=None):
    path="/pools/"+p["pool"]+"/ohlcv/minute"
    params={"aggregate":1,"limit":60,"currency":"token","token":"base","before_timestamp":end,"include_empty_intervals":"false"}
    try:
        c=gecko.call(path,params=params,ttl=30)
        bars=c["data"]["attributes"]["ohlcv_list"]
        if observed is not None:observed["bars"]=bars
        dd=core.candle_features(bars,end,time.time())
        row["candle_source"]="GECKO"
        return bars,dd
    except RateStop:
        raise
    except Exception as e:
        row["gecko_candle_issue"]=str(e)
        # Do not silently substitute mint-wide candles for a different pool.
        if p.get("reserve_program")!=PUMP or canonical_pool(p["ca"])!=p["pool"]:
            raise Invalid("Gecko candle incomplete; canonical PumpData fallback unsupported") from e
        # Require pair creation before the entire feature window. Discovery time is only a proxy.
        created=p.get("pair_created_ms")
        if not isinstance(created,(int,float)) or created/1000>end-900:
            raise Invalid("fallback cannot establish post-pool window") from e
        # Diagnostic only: mint-wide series may mix venues, so no ML pass from this source.
        body=pump.call("/candles/"+p["ca"]+".json",params={"res":"1m","from":end-900,"to":end-1,"limit":30},ttl=30)
        bars=pump_bars(body,p,end)
        row["fallback_pullback15m"]=core.candle_features(bars,end,time.time())
        row["candle_source"]="PUMPDATA_MINT_PROXY"
        raise Invalid("mint-wide candle proxy not pool-equivalent; WAIT")

def interleave_seeds(groups,cap):
    """Round-robin source lists; duplicate mints do not consume capacity."""
    iters=[iter(dict.fromkeys(g)) for g in groups]
    seen=set()
    result=[]
    while iters and len(result)<cap:
        remaining=[]
        for it in iters:
            for mint in it:
                if mint not in seen:
                    seen.add(mint)
                    result.append(mint)
                    remaining.append(it)
                    break
            if len(result)>=cap:break
        iters=remaining
    return result

def pair_age_bucket(p,now):
    """Pair creation age proxy; not token age or first trade."""
    try:stamp=core.num(p.get("pair_created_ms"))/1000
    except Invalid:return "UNKNOWN"
    if stamp<=0 or stamp>now:return "UNKNOWN"
    days=(now-stamp)/86400
    return "LT_1D" if days<1 else "1_7D" if days<7 else "7_30D" if days<30 else "GE_30D"

def activity_state(p):
    """Rolling discovery proxy, not closed-window ML evidence."""
    def value(key):
        try:
            v=core.num(p.get(key))
            return v if v>=0 else None
        except Invalid:return None
    v,b,s=(value(k) for k in ("discovery_volume5m_usd","discovery_buy5m","discovery_sell5m"))
    if v==0 or (b is not None and s is not None and b+s==0):return "INACTIVE_PROXY"
    if v is None or b is None or s is None:return "UNKNOWN"
    return "ACTIVE_PROXY"

def diversified_ranked(rows,n):
    """Active age buckets first; unknown activity is fallback, not PASS."""
    output=[]
    for state in ("ACTIVE_PROXY","UNKNOWN"):
        groups={}
        for p in rows:
            if p["activity_state"]==state:
                groups.setdefault(p["pair_age_bucket"],[]).append(p)
        while groups and len(output)<n:
            keys=sorted(groups,key=lambda k:(rank(groups[k][0]),k),reverse=True)
            for k in keys:
                output.append(groups[k].pop(0))
                if not groups[k]:del groups[k]
                if len(output)>=n:break
        if len(output)>=n:break
    return output

def gecko_discovery(gecko,errors):
    """Bounded public active-pool seeds; validate orientation via DEX later."""
    groups={}
    for path,params,label in (
        ("/trending_pools",{"duration":"1h","page":1},"GECKO_TRENDING_1H"),
        ("/trending_pools",{"duration":"24h","page":1},"GECKO_TRENDING_24H"),
        ("/pools",{"sort":"h24_volume_usd_desc","page":1},"GECKO_TOP_VOLUME"),
        ("/pools",{"sort":"h24_tx_count_desc","page":1},"GECKO_TOP_TX"),
    ):
        if gecko.blocked:break
        try:
            rows=gecko.call(path,params=params,ttl=60)["data"]
            if not isinstance(rows,list):raise Invalid("invalid pool list")
            group=[]
            for x in rows:
                try:
                    rel=x["relationships"]
                    base=rel["base_token"]["data"]["id"]
                    quote=rel["quote_token"]["data"]["id"]
                    if not base.startswith("solana_") or quote!="solana_"+core.SOL:continue
                    mint=base[len("solana_"):]
                    if core.address(mint) and mint!=core.SOL:group.append(mint)
                except (KeyError,TypeError,AttributeError):continue
            groups[label]=list(dict.fromkeys(group))
        except Exception as e:
            errors.append(label+": "+str(e))
            if gecko.blocked:break
    return groups

def discover(dex,cap,supplied,extra_mints,errors,manual_mints=None,source_groups=None,coverage=None):
    seeds=list(dict.fromkeys(extra_mints))
    manual_mints=list(dict.fromkeys(manual_mints or []))[:cap]
    groups={"PUMPDATA_GRADUATION_SAMPLES":seeds}
    groups.update(source_groups or {})
    pairs=[]
    if supplied:
        for group in chunks(supplied,30):
            try:
                r=dex.call("/latest/dex/pairs/solana/"+",".join(group),ttl=20)
                pairs.extend(x for x in (r.get("pairs") or []) if x.get("pairAddress") in group)
            except Exception as e:
                errors.append("DEX manual: "+str(e))
                if dex.blocked:break
    else:
        for path in ("/token-profiles/latest/v1","/token-boosts/latest/v1","/token-boosts/top/v1"):
            try:
                r=dex.call(path,ttl=60)
                if not isinstance(r,list):raise Invalid("seed response not list")
                groups["DEX_"+path]=[x.get("tokenAddress") for x in r if x.get("chainId")=="solana" and core.address(x.get("tokenAddress"))]
            except Exception as e:
                errors.append("DEX seeds: "+str(e))
                if dex.blocked:break
        # Fetch bounded search before applying the seed cap, not only if underfilled.
        for q in ("SOL","pump","meme"):
            if dex.blocked:break
            try:
                r=dex.call("/latest/dex/search",params={"q":q},ttl=30)
                group=[]
                for item in r.get("pairs") or []:
                    try:group.append(dex_pair(item)["ca"])
                    except (Invalid,KeyError,TypeError):continue
                groups["DEX_SEARCH_"+q]=group
            except Exception as e:
                errors.append("DEX search: "+str(e))
                if dex.blocked:break
        chosen=set(manual_mints)
        seeds=manual_mints+interleave_seeds([[m for m in g if m not in chosen] for g in groups.values()],cap-len(manual_mints))
        if manual_mints:groups["MANUAL_MINTS"]=manual_mints
        for group in chunks(seeds,30):
            try:
                r=dex.call("/tokens/v1/solana/"+",".join(group),ttl=20)
                if not isinstance(r,list):raise Invalid("batch response not list")
                pairs.extend(x for x in r if (x.get("baseToken") or {}).get("address") in group)
            except Exception as e:
                errors.append("DEX batch: "+str(e))
                if dex.blocked:break
    pools={}
    raw=0
    for x in pairs:
        if x.get("chainId")!="solana":continue
        raw+=1
        try:
            p=dex_pair(x)
            pools[p["pool"]]=p
        except (Invalid,KeyError,TypeError):
            continue
    if coverage is not None:
        selected_seeds=set(seeds)
        discovered={p["ca"] for p in pools.values()}
        coverage.update({label:{"available_unique":len(set(g)),
            "selected_unique":len(set(g)&selected_seeds),
            "discovered_unique":len(set(g)&discovered)} for label,g in groups.items()})
        if supplied:coverage["MANUAL_POOLS"]={"requested":len(set(supplied)),"discovered":len(pools)}
    return pools,raw,len(seeds)

def legacy_rank(p):
    # Soft ranking, not learned criteria: USD snapshots and quote proxy are not hard gates.
    def f(k):
        try:return core.num(p.get(k))
        except Invalid:return -1
    reserve=f("discovery_quote_reserve_proxy")
    vol=f("discovery_volume5m_usd")
    supported=str(p.get("dex","")).lower() in ("pumpswap","pumpfun","raydium")
    tx=f("discovery_buy5m")+f("discovery_sell5m")
    # Prefer active windows with lower risk of the 300-trade cap, not a hard gate.
    feasible=0<tx<100
    return (supported,reserve>core.RESERVE,vol>0,feasible,vol)

def reversal_rank(p):
    """Heuristic prioritization of rolling snapshots, NOT the ML gate or a probability."""
    def value(k, nonnegative=False):
        try:
            v=core.num(p.get(k))
            return None if nonnegative and v<0 else v
        except Invalid:
            return None
    def clamp(x):return min(1.,max(0.,x))
    m5=value("discovery_change5m")
    h1=value("discovery_change1h")
    vol=value("discovery_volume5m_usd",True)
    reserve=value("discovery_quote_reserve_proxy",True)
    buys=value("discovery_buy5m",True)
    sells=value("discovery_sell5m",True)
    tx=buys+sells if buys is not None and sells is not None else None
    share=buys/tx if tx else None
    # Compounding, not subtraction. Only a rolling endpoint return proxy, not peak drawdown.
    prior55=(100*((1+h1/100)/(1+m5/100)-1)
             if h1 is not None and m5 is not None and h1>-100 and m5>-100 else None)
    correction=0.
    if prior55 is not None and prior55<0:
        depth=-prior55
        correction=30*clamp(depth/15)*clamp((95-depth)/30)
    recovery=0.
    if m5 is not None:
        # Prefer modest recovery rather than chasing an already large pump.
        if m5>=0:recovery=20*clamp((m5+2)/5)*clamp((30-m5)/15)
        else:recovery=8*clamp((m5+8)/8)
    parts={"correction":correction,"recovery":recovery,
           "buyer_count_share":15*clamp((share-.45)/.25) if share is not None else 0.,
           "volume_usd":15*clamp(vol/15000) if vol is not None else 0.,
           "quote_reserve_proxy":10*clamp(reserve/core.RESERVE) if reserve is not None else 0.,
           "activity":5*clamp(tx/25) if tx is not None else 0.,
           "flow_coverage_proxy":5. if tx is not None and 0<tx<100 else 0.}
    missing=[k for k,v in (("m5",m5),("h1",h1),("volume5m",vol),("quote_reserve",reserve),("buys5m",buys),("sells5m",sells)) if v is None]
    return {"rank_score":round(sum(parts.values()),6),"rank_components":{k:round(v,6) for k,v in parts.items()},
            "rank_prior55m_return_pct":prior55,"rank_buy_count_share5m":share,
            "rank_tx5m":tx,"rank_missing":missing,"rank_type":"HEURISTIC_NOT_ML"}

def rank(p):
    score=reversal_rank(p)["rank_score"]
    return (score,legacy_rank(p))

def shortlist(pools,limit,manual=False):
    # One representative per mint. Keep all discovery scores for audit.
    ranked=[]
    seen=set()
    now=time.time()
    state_order={"ACTIVE_PROXY":2,"UNKNOWN":1,"INACTIVE_PROXY":0}
    for p in sorted(pools.values(),key=lambda x:(state_order[activity_state(x)],rank(x),x["pool"]),reverse=True):
        if p["ca"] in seen:continue
        seen.add(p["ca"])
        ranked.append(dict(p,**reversal_rank(p),activity_state=activity_state(p),pair_age_bucket=pair_age_bucket(p,now)))
    if manual:
        picked=[dict(p,rank_lane="MANUAL") for p in ranked[:limit]]
    else:
        # Hold 20% of slots for old ranking as a coverage/control lane.
        eligible=[p for p in ranked if p["activity_state"]!="INACTIVE_PROXY"]
        n=min(limit,len(eligible))
        control_n=n//5
        primary=diversified_ranked(eligible,n-control_n)
        used={p["ca"] for p in primary}
        control=sorted((p for p in eligible if p["ca"] not in used),key=lambda x:(state_order[x["activity_state"]],legacy_rank(x),x["pool"]),reverse=True)[:control_n]
        picked=[]
        for i,p in enumerate(primary):
            picked.append(dict(p,rank_lane="REVERSAL"))
            if (i+1)%4==0 and control:
                picked.append(dict(control.pop(0),rank_lane="LEGACY_CONTROL"))
        picked.extend(dict(p,rank_lane="LEGACY_CONTROL") for p in control)
    lanes={p["ca"]:p["rank_lane"] for p in picked}
    audit=[dict(p,rank_position=i+1,rank_lane=lanes.get(p["ca"],"NOT_SELECTED"),
                rank_status="SELECTED" if p["ca"] in lanes else "NOT_CHECKED",
                rank_reason="INACTIVE_PROXY" if p["activity_state"]=="INACTIVE_PROXY" and p["ca"] not in lanes else None) for i,p in enumerate(ranked)]
    return picked,audit

def clients(chart_limit,limit,minutes=12):
    end=time.monotonic()+minutes*60
    return (Client(DEX,1.2,42,end),Client(GECKO,16,chart_limit+limit+4,end),Client(RPC,1.5,2*chart_limit+4,end),Client(PUMPDATA,12,12,end))

def scan(limit,cap,chart_limit,supplied=None,extra_mints=None,okx_enabled=False,free_enabled=False):
    if okx_enabled:raise Invalid('OKX_DISABLED_V18')
    dex,gecko,rpc,pump=clients(chart_limit,limit)
    errors=[]
    okx=okx_source.Client(gecko.deadline) if okx_enabled else None
    leaders=None
    made=free.Client('madeonsol',3,gecko.deadline) if free_enabled else None
    helius=free.Client('helius',9,gecko.deadline) if free_enabled else None
    feed_sample=[]
    if free_enabled and (not made.blocked or not helius.blocked):
        gecko.deadline-=75
    if okx and okx.blocked:
        errors.append('OKX: '+okx.blocked)
    if okx and not okx.blocked:
        # Keep the original global deadline and legacy call caps; reserve time for bounded diagnostics.
        gecko.deadline-=75
    seed_list=extra_discovery(pump,errors) if not supplied else []
    source_groups=gecko_discovery(gecko,errors) if not supplied else {}
    if okx and not okx.blocked and not supplied:
        source_groups.update(okx_source.discovery(okx,errors))
    if made and not made.blocked:
        try:
            feed_sample=[t for r in free.rows(free.feed(made,action='buy'),'trades') if (t:=free.trade(r)) is not None and t['ts']<=int(time.time()*1000)]
            if not supplied:source_groups['MADEONSOL_KOL_FEED_DELAYED']=list(dict.fromkeys(t['mint'] for t in feed_sample))
        except free.Blocked as e:errors.append('MadeOnSol: '+str(e))
    source_coverage={}
    pools,raw,seeds=discover(dex,cap,supplied or [],seed_list,errors,manual_mints=extra_mints,source_groups=source_groups,coverage=source_coverage)
    selected,ranking_audit=shortlist(pools,chart_limit,manual=bool(supplied))
    rows=[]
    full=0
    chart=0
    # Reallocate the existing Gecko budget, not add requests. Keep up to six
    # calls and 180s of the existing deadline for at most three final refreshes.
    total_budget=gecko.budget
    refresh_count=min(3,len(selected),max(0,(total_budget-gecko.calls-1)//2))
    gecko.budget=total_budget-2*refresh_count
    scan_deadline=gecko.deadline-(180 if refresh_count else 0)
    for p in selected:
        row=dict(p,level="NOT_CHECKED",status="WAIT",reason="not checked",stage="NOT_CHECKED",
                 parent_gates="NOT_CHECKED",live_trading="OFF",timing_phase="NOT_CHECKED",
                 timing_status="WAIT",timing_reason="NOT_CHECKED")
        rows.append(row)
        if time.monotonic()+45>=scan_deadline:
            row["reason"]="reserved final refresh time"
            continue
        if gecko.calls>=gecko.budget:
            row["reason"]="reserved final refresh request budget"
            continue
        if full>=limit or gecko.blocked or rpc.blocked:
            row["reason"]="provider stopped or full check budget reached"
            continue
        observed={}
        try:
            # Reserve first to avoid candle/flow requests on unsupported or low-vault pools.
            row["stage"]="RESERVE"
            row.update(reserve_rpc(rpc,p))
            if row["reserve_sol"]<=core.RESERVE:
                row.update(level="FILTER_FAIL",status="FILTER_FAIL",reason="reserve")
                continue
            end=int((time.time()-75)//60)*60
            path="/pools/"+p["pool"]
            chart+=1
            row["stage"]="CHART"
            bars,dd=read_bars(gecko,pump,dict(p,**{"reserve_program":row["reserve_program"]}),end,row,observed)
            row.update(pullback15m=dd,window_end_utc=core.utc(end))
            row.update(timing.timing(bars,None,end,time.time(),p["ca"]))
            if dd<.15:
                row.update(level="FILTER_FAIL",status="FILTER_FAIL",reason="pullback")
                continue
            full+=1
            row["stage"]="FULL"
            t=gecko.call(path+"/trades",params={"trade_volume_in_usd_greater_than":0},ttl=5)["data"]
            now=time.time()
            row.update(timing.timing(bars,t,end,now,p["ca"]))
            if now-core.timestamp(row["reserve_retrieved_utc"])>120:
                raise Invalid("reserve retrieval too old for signal")
            row.update(core.features(bars,t,end,now,p["ca"],row["reserve_sol"]))
            row["retrieved_utc"]=core.utc(now)
            row["level"],row["reason"]=core.classify(row)
            row["status"]="WATCH_PROVISIONAL" if row["level"].startswith("V") else "FILTER_FAIL"
            timing.anchor_evidence(row,bars,end)
        except RateStop as e:
            row["reason"]=str(e)
            errors.append(str(e))
            if gecko.blocked or rpc.blocked or "wall-clock" in str(e):break
            continue
        except Exception as e:
            row["reason"]=str(e)
            if "bars" in observed and row["timing_phase"]=="NOT_CHECKED":
                row.update(timing.timing(observed["bars"],None,end,time.time(),p["ca"]))
    # Explicitly represent unattempted selections after a provider stop.
    for p in selected[len(rows):]:
        rows.append(dict(p,level="NOT_CHECKED",status="WAIT",stage="NOT_CHECKED",reason="provider stopped",parent_gates="NOT_CHECKED",live_trading="OFF"))
    # Timing is a distinct observation lane, including ML pullback failures.
    # The original ML result is never overwritten by final diagnostic refresh.
    gecko.budget=total_budget
    eligible=[x for x in rows if x.get("reason")!="reserve" and x.get("activity_state")!="INACTIVE_PROXY"]
    priority=sorted(eligible,key=timing.refresh_priority,reverse=True)
    refresh_attempts=0
    refresh_success=0
    for row in priority[:refresh_count]:
        if gecko.blocked or gecko.budget-gecko.calls<2 or time.monotonic()+45>=gecko.deadline:
            row["timing_refresh"]="NOT_CHECKED_BUDGET_OR_PROVIDER"
            continue
        refresh_attempts+=1
        # Clear old diagnostic fields before refreshing; do not mix snapshots.
        for key in list(row):
            if key.startswith("timing_"):del row[key]
        row.update(timing_refresh="ATTEMPTED",timing_phase="NOT_CHECKED",
                   timing_status="WAIT",timing_reason="REFRESH_PENDING")
        end=int((time.time()-75)//60)*60
        path="/pools/"+row["pool"]
        try:
            params={"aggregate":1,"limit":60,"currency":"token","token":"base",
                    "before_timestamp":end,"include_empty_intervals":"false"}
            candles=gecko.call(path+"/ohlcv/minute",params=params,ttl=0)["data"]["attributes"]["ohlcv_list"]
            timing.check_anchor(row,candles,end)
            # Save partial structure before the second request in case it fails.
            row.update(timing.timing(candles,None,end,time.time(),row["ca"]))
            trades=gecko.call(path+"/trades",params={"trade_volume_in_usd_greater_than":0},ttl=0)["data"]
            row.update(timing.timing(candles,trades,end,time.time(),row["ca"]))
            row["timing_refresh"]="FETCHED"
            refresh_success+=1
        except Exception as e:
            row["timing_refresh"]="INCOMPLETE"
            row["timing_reason"]=str(e)
            errors.append("entry timing "+row["pool"]+": "+str(e))
    # OKX mint-wide evidence is quarantined from the legacy hard gates and timing fields.
    diagnosed=set()
    if okx and not okx.blocked:
        pending=[r for r in priority if r.get('status')=='WAIT']
        if pending:
            try:
                leaders=okx_source.leaderboard(okx)
            except okx_source.Unavailable as e:
                errors.append('OKX leaderboard: '+str(e))
        for row in pending:
            if okx.blocked or len(diagnosed)>=3 or okx.calls>=okx_source.BUDGET or time.monotonic()+10>=okx.deadline:
                break
            if row['ca'] in diagnosed:
                continue
            diagnosed.add(row['ca'])
            end=int((time.time()-75)//60)*60
            row['okx_diagnostic']=okx_source.diagnose(okx,row,end,leaders)
    # Bounded diagnostics only: delayed KOL feed and pool-address activity cannot substitute for exact SOL flow.
    free_seen=set()
    if free_enabled:
        for row in priority:
            if len(free_seen)>=3:break
            if row.get('status')!='WAIT' or row['ca'] in free_seen:continue
            free_seen.add(row['ca'])
            sample=[t for t in feed_sample if t['mint']==row['ca']]
            d={'scope':'DIAGNOSTIC_ONLY','kol_feed_delay':'FREE_TIER_DELAYED','sample_count':len(sample),'sample_unique_buyers':len({t['wallet'] for t in sample}),'sample_latest_trade_ms':max((t['ts'] for t in sample),default=None),'smart_proxy':'SMART_PROXY_UNAVAILABLE'}
            if helius and not helius.blocked:
                try:
                    d['pool_activity']=free.pool_sample(helius,row['pool'])
                    if sample:
                        t=max(sample,key=lambda x:x['ts'])
                        d['transaction_sample']=free.tx_sample(helius,t['sig'],t['wallet'],t['mint'],row['pool'])
                except free.Blocked as e:d['blocker']=str(e)
            row['free_diagnostic']=d
    now=time.time()
    for row in rows:
        row.setdefault("timing_phase","NOT_CHECKED")
        row.setdefault("timing_reason","NOT_CHECKED")
        row.setdefault("timing_refresh","NOT_CHECKED")
        row.setdefault("entry_formula_status","WAIT_NO_VERIFIED_ANCHOR")
        timing.mark_freshness(row,now)
        # Retain historical phase in the audit, but never present stale phase as current.
        row["timing_current_phase"]=row["timing_phase"] if row["timing_freshness"]=="WITHIN_240S" else "NOT_CHECKED"
    watchlist=sorted(eligible,key=lambda r:(r["timing_freshness"]=="WITHIN_240S",
        timing.PHASE_ORDER.get(r["timing_current_phase"],0),timing.refresh_priority(r)),reverse=True)[:10]
    matches=[x for x in rows if x["status"]=="WATCH_PROVISIONAL"]
    for x in matches:
        x["snapshot_age_at_finish_sec"]=round(now-core.timestamp(x["window_end_utc"]),1)
        x["freshness_at_finish"]="WITHIN_240S" if x["snapshot_age_at_finish_sec"]<=240 else "STALE_RECHECK"
    matches.sort(key=lambda x:(x["freshness_at_finish"]=="WITHIN_240S",x["level"]=="V3_STRICT",x["volume_sol5m"]),reverse=True)
    report={"version":"1.8","source":[DEX,GECKO,RPC,PUMPDATA]+([free.MADE_HOST,free.HELIUS_HOST] if free_enabled else []),"finished_utc":core.utc(now),"mode":"READ_ONLY_LIVE_OFF",
            "raw_discovery":raw,"seed_mints":seeds,"unique_pools":len(pools),"unique_mints":len({p["ca"] for p in pools.values()}),
            "selected":len(selected),"ranked_mints":len(ranking_audit),"ranking_audit":ranking_audit,
            "discovery_source_coverage":source_coverage,
            "age_proxy_coverage":{"discovery":dict(Counter(p["pair_age_bucket"] for p in ranking_audit)),
                "selected":dict(Counter(p["pair_age_bucket"] for p in selected)),
                "chart_or_full":dict(Counter(p["pair_age_bucket"] for p in rows if p["stage"] in ("CHART","FULL"))),
                "full":dict(Counter(p["pair_age_bucket"] for p in rows if p["stage"]=="FULL"))},
            "activity_proxy_coverage":dict(Counter(p["activity_state"] for p in ranking_audit)),
            "entry_timing":{"phase_counts":dict(Counter(p["timing_current_phase"] for p in rows)),
                "refresh_attempts":refresh_attempts,"refresh_fetched":refresh_success,
                "reserved_gecko_calls":2*refresh_count,"gecko_total_budget":total_budget,
                "watchlist":[{k:v for k,v in p.items() if k.startswith("timing_") or k.startswith("anchor_") or k.startswith("okx_") or k.startswith("free_") or k in ("name","ca","pool","chart","level","status","reason","entry_formula_status","liquidity_usd","market_cap_usd","discovery_volume5m_usd")} for p in watchlist],
                "smart_proxy":"UNAVAILABLE","parent_gates":"NOT_CHECKED","paper_signals":0},
            "ranking_lanes":{lane:{"selected":sum(p["rank_lane"]==lane for p in selected),
                "chart_or_full":sum(x.get("rank_lane")==lane and x["stage"] in ("CHART","FULL") for x in rows),
                "full":sum(x.get("rank_lane")==lane and x["stage"]=="FULL" for x in rows),
                "matches":sum(x.get("rank_lane")==lane for x in matches)} for lane in ("REVERSAL","LEGACY_CONTROL","MANUAL")},
            "chart_attempts":chart,"full_attempts":full,"calls":sum(c.calls for c in (dex,gecko,rpc,pump))+(okx.calls if okx else 0)+(made.calls+helius.calls if free_enabled else 0),
            "free_sources":{"enabled":free_enabled,"diagnosed_mints":len(free_seen),"madeonsol":made.report() if made else None,"helius":helius.report() if helius else None,"scope":"DIAGNOSTIC_ONLY"},
            "okx":{"enabled":okx_enabled,"calls":okx.calls if okx else 0,"budget":okx_source.BUDGET,"diagnosed_mints":len(diagnosed),"scope":"DIAGNOSTIC_ONLY","smart_proxy":"UNAVAILABLE","leaderboard_sample_size":len(leaders) if leaders is not None else None,"blocker":okx.blocked if okx else None,"diagnostic":getattr(okx,"diagnostic",None)},
            "providers":{k:{"calls":c.calls,"cache_hits":c.hits,"blocked":c.blocked} for k,c in zip(("dex","gecko","rpc","pumpdata"),(dex,gecko,rpc,pump))} | ({"okx":{"calls":okx.calls,"cache_hits":0,"blocked":okx.blocked,"diagnostic":getattr(okx,"diagnostic",None)}} if okx else {}),
            "strict":sum(x["level"]=="V3_STRICT" for x in matches),"standard_only":sum(x["level"]=="V2_STANDARD" for x in matches),
            "fresh_matches":sum(x["freshness_at_finish"]=="WITHIN_240S" for x in matches),"stale_matches":sum(x["freshness_at_finish"]=="STALE_RECHECK" for x in matches),
            "wait":sum(x["status"]=="WAIT" for x in rows),"filter_fail":sum(x["status"]=="FILTER_FAIL" for x in rows),
            "wait_reasons":dict(Counter(x["reason"] for x in rows if x["status"]=="WAIT")),
            "errors":errors,"ready":"NOT_CHECKED","paper_entries":0,"validation":"EXPERIMENTAL_NOT_VALIDATED"}
    return report,rows,matches

def probe():
    dex,gecko,rpc,pump=clients(2,2,minutes=3)
    result={}
    errors=[]
    seed_list=extra_discovery(pump,errors)
    result["PUMPDATA_DISCOVERY"]={"status":"PASS" if seed_list else "BLOCKED_OR_EMPTY","unique_seeds":len(seed_list),"errors":list(errors)}
    pools,raw,seeds=discover(dex,500,[],seed_list,errors)
    result["DEX"]={"status":"PASS" if pools else "BLOCKED_OR_EMPTY","raw":raw,"pools":len(pools),"seeds":seeds,"errors":errors}
    try:
        v=rpc.rpc("getVersion")
        result["RPC"]={"status":"PASS","version":v}
    except Exception as e:result["RPC"]={"status":"BLOCKED","error":str(e)}
    p=next(iter(sorted(pools.values(),key=rank,reverse=True)),None)
    if p:
        for label,path,params,key in [
            ("GECKO_CANDLE","/pools/"+p["pool"]+"/ohlcv/minute",{"aggregate":1,"limit":15,"currency":"token","token":"base"},"candle"),
            ("GECKO_TRADES","/pools/"+p["pool"]+"/trades",{"trade_volume_in_usd_greater_than":0},"trades")]:
            try:
                r=gecko.call(path,params=params)
                data=r["data"]["attributes"]["ohlcv_list"] if key=="candle" else r["data"]
                result[label]={"status":"PASS" if isinstance(data,list) and data else "EMPTY","rows":len(data),"pool":p["pool"]}
            except Exception as e:result[label]={"status":"BLOCKED","error":str(e)}
        try:
            result["RPC_RESERVE"]={"status":"PASS",**reserve_rpc(rpc,p)}
        except Exception as e:result["RPC_RESERVE"]={"status":"BLOCKED_OR_UNSUPPORTED","error":str(e)}
    else:
        for label in ("GECKO_CANDLE","GECKO_TRADES","RPC_RESERVE"):
            result[label]={"status":"NOT_CHECKED","reason":"no supported discovery pool"}
    print("CONNECTIVITY_JSON="+json.dumps(result,allow_nan=False))
    return result

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--limit",type=int,default=6,choices=range(1,31))
    ap.add_argument("--discovery-limit",type=int,default=1000,choices=range(1,1001))
    ap.add_argument("--chart-limit",type=int,default=20,choices=range(1,101))
    ap.add_argument("--pools",default="")
    ap.add_argument("--mints",default="")
    ap.add_argument("--out",default="ml_scanner_out")
    ap.add_argument("--probe",action="store_true")
    ap.add_argument("--free-sources",action="store_true",help="Enable Helius and MadeOnSol after checking free quota")
    args=ap.parse_args()
    if args.probe:
        probe()
        return
    def addresses(s):
        a=list(dict.fromkeys(x.strip() for x in s.split(",") if x.strip()))
        if any(not core.address(x) for x in a):ap.error("invalid address")
        return a
    pools,mints=addresses(args.pools),addresses(args.mints)
    if len(pools)>args.chart_limit or len(mints)>args.discovery_limit:ap.error("input exceeds budget")
    core.save(*scan(args.limit,args.discovery_limit,args.chart_limit,pools,mints,free_enabled=args.free_sources),Path(args.out))

if __name__=="__main__":
    main()
