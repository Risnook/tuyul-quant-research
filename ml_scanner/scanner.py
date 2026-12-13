"""TUYUL ML SCREENER V1.1. Research watchlist only; no wallet/orders.
Free GeckoTerminal, SOL-quoted pools only. UTC closed-minute windows.
"""
import argparse
import csv
import datetime as dt
import json
import math
import os
import re
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = "https://api.geckoterminal.com/api/v2/networks/solana"
SOL = "So11111111111111111111111111111111111111112"
# Exact learned cutoffs, not rounded display values.
VOLUME = 90.744679
RESERVE = 75.699681
IMBALANCE = -0.0934008495
BUY_SHARE = 0.693372135

class Invalid(ValueError):
    pass

class RateStop(RuntimeError):
    pass

def num(x):
    try:
        n = float(x)
    except (TypeError, ValueError):
        raise Invalid("missing or invalid numeric field") from None
    if not math.isfinite(n):
        raise Invalid("nonfinite numeric field")
    return n

def utc(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()

def timestamp(s):
    try:
        v = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if v.tzinfo is None:
            raise ValueError()
        return v.timestamp()
    except (ValueError, TypeError, AttributeError):
        raise Invalid("invalid trade timestamp") from None

def address(s):
    return isinstance(s, str) and re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", s) is not None

def pool_info(resource):
    a = resource["attributes"]
    rel = resource["relationships"]
    def mint(k):
        s = rel[k]["data"]["id"]
        if not s.startswith("solana_"):
            raise Invalid("not Solana")
        return s[len("solana_"):]
    base, quote = mint("base_token"), mint("quote_token")
    p = a["address"]
    if quote != SOL or base == SOL or not address(base) or not address(p):
        raise Invalid("unsupported pool: requires base token / wrapped SOL")
    return {"pool": p, "ca": base, "name": str(a.get("name", base)),
            "dex": rel.get("dex", {}).get("data", {}).get("id", ""),
            "reserve_sol": a.get("quote_token_balance"),
            "liquidity_usd": a.get("reserve_in_usd"),
            "market_cap_usd": a.get("market_cap_usd"),
            "fdv_usd": a.get("fdv_usd"),
            "discovery_volume5m_usd": a.get("volume_usd", {}).get("m5"),
            "quote_price_usd": a.get("quote_token_price_usd"),
            "chart": "https://dexscreener.com/solana/" + p}

def candle_features(candles, end, now):
    # 15 contiguous closed 1m bars, without fabricated zero-volume bars.
    if end % 60 or not 0 <= now-end <= 240:
        raise Invalid("stale or unaligned window")
    start = end-900
    need = set(range(start, end, 60))
    bars = {}
    for row in candles:
        if len(row) != 6:
            raise Invalid("invalid OHLCV schema")
        t = num(row[0])
        if t not in need:
            continue
        if t in bars:
            raise Invalid("duplicate candle")
        o,h,l,c,v = map(num,row[1:])
        if min(o,h,l,c)<=0 or l>min(o,c) or h<max(o,c) or l>h or v<0:
            raise Invalid("invalid OHLCV")
        bars[t]=(o,h,l,c)
    if set(bars)!=need:
        raise Invalid("15 closed contiguous candles unavailable")
    return 1-bars[end-60][3]/max(b[1] for b in bars.values())

def features(candles, trades, end, now, mint, reserve):
    pullback=candle_features(candles,end,now)
    start=end-900
    # Reject a capped response, even if the oldest timestamp looks adequate.
    # The public endpoint has no proven exhaustive pagination contract here.
    if not trades or len(trades)>=300:
        raise Invalid("empty or capped trade response; full flow not verified")
    parsed=[]
    seen=set()
    for row in trades:
        a=row["attributes"]
        t=timestamp(a["block_timestamp"])
        if t>now+5:
            raise Invalid("future trade timestamp")
        ident=row.get("id")
        if not ident or ident in seen:
            raise Invalid("missing/duplicate trade ID")
        seen.add(ident)
        parsed.append((t,a))
    times=[t for t,_ in parsed]
    if min(times)>=start or max(times)<end or now-max(times)>120:
        raise Invalid("trade history does not bracket 15m closed window / stale")
    buy=sell=prev=0.0
    nb=ns=0
    for t,a in parsed:
        if not start<=t<end:
            continue
        f,to=a.get("from_token_address"),a.get("to_token_address")
        if (f,to)==(SOL,mint):
            b=True
            amount=num(a.get("from_token_amount"))
        elif (f,to)==(mint,SOL):
            b=False
            amount=num(a.get("to_token_amount"))
        else:
            raise Invalid("unexpected token direction")
        if amount<=0:
            raise Invalid("invalid SOL trade amount")
        if a.get("kind") not in ("buy" if b else "sell",):
            raise Invalid("trade side mismatch")
        nb+=int(b)
        ns+=int(not b)
        if t>=end-300:
            buy+=amount if b else 0
            sell+=amount if not b else 0
        elif t>=end-600:
            prev+=amount
    vol=buy+sell
    if vol<=0 or nb+ns==0:
        raise Invalid("empty trade window")
    reserve=num(reserve)
    if reserve<0:
        raise Invalid("invalid quote reserve")
    return {"window_start_utc":utc(start),"window_end_utc":utc(end),
            "latest_trade_utc":utc(max(times)), "oldest_trade_utc":utc(min(times)),
            "trade_rows":len(trades),"buy_sol5m":buy,"sell_sol5m":sell,
            "volume_sol5m":vol,"prior_volume_sol5m":prev,
            "volume_ratio":vol/prev if prev>0 else None,
            "reserve_sol":reserve,"netflow_sol5m":buy-sell,
            "imbalance5m":(buy-sell)/vol,"buy_ratio15m":nb/(nb+ns),
            "buys15m":nb,"sells15m":ns,
            "pullback15m":pullback}

def classify(f):
    checks={"pullback":f["pullback15m"]>=.15,
            "volume":f["volume_sol5m"]>VOLUME,
            "reserve":f["reserve_sol"]>RESERVE,
            "imbalance":f["imbalance5m"]>IMBALANCE,
            "buy_ratio":f["buy_ratio15m"]>BUY_SHARE}
    failed=[k for k,v in checks.items() if not v]
    if failed:
        return "FILTER_FAIL", ",".join(failed)
    if f["volume_ratio"] is not None and f["volume_ratio"]<1:
        return "V3_STRICT", "V2 + total-volume contraction proxy"
    return "V2_STANDARD", "V3 unavailable or contraction not met"

class API:
    def __init__(self, budget):
        self.budget=budget
        self.calls=0
        self.last=0.0
        self.deadline=time.monotonic()+26*60
    def get(self,path,**params):
        if time.monotonic()+20>=self.deadline:
            raise RateStop("scan wall-clock budget exhausted")
        if self.calls>=self.budget:
            raise RateStop("request budget exhausted")
        time.sleep(max(0,7-(time.monotonic()-self.last)))
        self.last=time.monotonic()
        self.calls+=1
        url=ROOT+"/"+path+("?" + urlencode(params) if params else "")
        try:
            with urlopen(Request(url,headers={"Accept":"application/json","User-Agent":"TUYUL-ML-research/1.0"}),timeout=12) as r:
                return json.load(r)
        except HTTPError as e:
            if e.code in (403,429):
                raise RateStop("provider HTTP "+str(e.code)+"; stopped without retry") from e
            raise Invalid("provider HTTP "+str(e.code)) from e

def safe_volume(p):
    try:
        return num(p.get("discovery_volume5m_usd"))
    except Invalid:
        return -1

def discovery_rank(p):
    """Soft prioritization only: rolling snapshot is not the closed-window gate."""
    try:
        reserve=num(p.get("reserve_sol"))
        reserve_state=2 if reserve>RESERVE else 0
    except Invalid:
        reserve_state=1
    try:
        price=num(p.get("quote_price_usd"))
        if price<=0:
            raise Invalid("nonpositive quote price")
        vol_sol=num(p.get("discovery_volume5m_usd"))/price
        volume_state=2 if vol_sol>VOLUME else 0
    except Invalid:
        volume_state=1
    return (min(reserve_state,volume_state),reserve_state+volume_state,safe_volume(p))

def scan(limit=30, supplied=None, discovery_limit=500, chart_limit=100):
    if not 1<=limit<=30 or not 1<=chart_limit<=100 or not 1<=discovery_limit<=500:
        raise Invalid("invalid scan limits")
    # 25 list requests, up to 100 candles, up to 30 * (detail+trades).
    api=API(25+chart_limit+2*limit)
    report={"started_utc":utc(time.time()),"source":ROOT,"scope":"SOL quoted pools only",
            "mode":"READ_ONLY_PAPER_LIVE_OFF","validation":"EXPLORATORY_NOT_VALIDATED",
            "raw_discovery":0,"unique_pools":0,"unique_mints":0,"errors":[],
            "discovery_limit":discovery_limit,"chart_limit":chart_limit,"full_limit":limit,
            "universe":"manual pools" if supplied else "trending 5m, top and new; interleaved pages",
            "discovery_pages":0,"chart_attempts":0,"full_attempts":0,"chart_pass":0,
            "discovery_duplicates":0,"discovery_unsupported":0}
    pools={}
    all_pool_ids=set()
    results=[]
    stop=False
    if supplied:
        for p in supplied:
            if not address(p):
                raise Invalid("invalid manual pool address")
            pools[p]={"pool":p}
    else:
        sources=[("trending_pools",{"duration":"5m"}),("pools",{}),("new_pools",{})]
        exhausted=set()
        for page in range(1,11):
            for path,params in sources:
                if path in exhausted:
                    continue
                if report["raw_discovery"]>=discovery_limit or report["discovery_pages"]>=25:
                    break
                report["discovery_pages"]+=1
                try:
                    data=api.get(path,page=page,**params)["data"]
                    if not isinstance(data,list):
                        raise Invalid("invalid discovery list")
                    if not data:
                        exhausted.add(path)
                    for item in data[:discovery_limit-report["raw_discovery"]]:
                        report["raw_discovery"]+=1
                        try:
                            pool_id=item["attributes"]["address"]
                            if pool_id in all_pool_ids:
                                report["discovery_duplicates"]+=1
                            all_pool_ids.add(pool_id)
                            p=pool_info(item)
                            p["discovery_retrieved_utc"]=utc(time.time())
                            p["discovery_source"]=path
                            pools[p["pool"]]=p
                        except (Invalid,KeyError,TypeError):
                            report["discovery_unsupported"]+=1
                except RateStop as e:
                    report["errors"].append(str(e))
                    stop=True
                    break
                except Exception as e:
                    report["errors"].append(path+" page "+str(page)+": "+str(e))
                    exhausted.add(path)
            if stop or report["raw_discovery"]>=discovery_limit or report["discovery_pages"]>=25 or len(exhausted)==len(sources):
                break
    report["unique_pools_all_orientations"]=len(all_pool_ids) if not supplied else len(pools)
    report["unique_pools"]=len(pools)
    report["unique_mints"]=len({p["ca"] for p in pools.values() if "ca" in p})
    ranked=sorted(pools.values(),key=lambda p:discovery_rank(p) if "ca" in p else (0,0,0),reverse=True)
    selected=[]
    seen=set()
    for p in ranked:
        mint=p.get("ca",p["pool"])
        if mint in seen:
            continue
        seen.add(mint)
        selected.append(p)
        if len(selected)>=chart_limit:
            break
    report["selected"]=len(selected)
    for p in selected:
        row=dict(p)
        row.update(level="NOT_CHECKED",status="WAIT",reason="not checked",
                   stage="NOT_CHECKED",parent_gates="NOT_CHECKED",live_trading="OFF")
        if stop or report["full_attempts"]>=limit:
            row["reason"]="API stopped or full-validation budget reached"
            results.append(row)
            continue
        try:
            path="pools/"+p["pool"]
            end=int((time.time()-75)//60)*60
            report["chart_attempts"]+=1
            row["stage"]="CHART"
            candle=api.get(path+"/ohlcv/minute",aggregate=1,limit=30,currency="token",
                           token="base",before_timestamp=end,include_empty_intervals="false")
            bars=candle["data"]["attributes"]["ohlcv_list"]
            pullback=candle_features(bars,end,time.time())
            row.update(pullback15m=pullback,window_end_utc=utc(end))
            if pullback<.15:
                row.update(level="FILTER_FAIL",status="FILTER_FAIL",reason="pullback")
                results.append(row)
                continue
            report["chart_pass"]+=1
            report["full_attempts"]+=1
            row["stage"]="FULL"
            detail=pool_info(api.get(path)["data"])
            if detail["pool"]!=p["pool"] or ("ca" in p and detail["ca"]!=p["ca"]):
                raise Invalid("pool identity mismatch")
            row.update(detail)
            row["reserve_retrieved_utc"]=utc(time.time())
            row["reserve_observed_utc"]=None
            if detail["reserve_sol"] is None:
                raise Invalid("actual quote balance not exposed; no USD proxy")
            reserve=num(detail["reserve_sol"])
            if reserve<0:
                raise Invalid("invalid quote reserve")
            if reserve<=RESERVE:
                row.update(level="FILTER_FAIL",status="FILTER_FAIL",reason="reserve")
                results.append(row)
                continue
            trade=api.get(path+"/trades",trade_volume_in_usd_greater_than=0)["data"]
            now=time.time()
            f=features(bars,trade,end,now,detail["ca"],reserve)
            row.update(f)
            row["retrieved_utc"]=utc(now)
            row["level"],row["reason"]=classify(f)
            row["status"]="WATCH_PROVISIONAL" if row["level"].startswith("V") else "FILTER_FAIL"
        except RateStop as e:
            row["reason"]=str(e)
            stop=True
            report["errors"].append(str(e))
        except Exception as e:
            row["reason"]=str(e)
        results.append(row)
    matched={}
    priority={"V3_STRICT":2,"V2_STANDARD":1}
    finished=time.time()
    for row in results:
        if row["status"]!="WATCH_PROVISIONAL":
            continue
        # Long scans are asynchronous snapshots, not simultaneous signals.
        row["snapshot_age_at_finish_sec"]=round(finished-timestamp(row["window_end_utc"]),1)
        row["freshness_at_finish"]="STALE_RECHECK" if row["snapshot_age_at_finish_sec"]>240 else "WITHIN_240S"
        key=lambda x:(priority[x["level"]],x["volume_sol5m"])
        if row["ca"] not in matched or key(row)>key(matched[row["ca"]]):
            matched[row["ca"]]=row
    candidates=sorted(matched.values(),key=lambda x:(x["freshness_at_finish"]=="WITHIN_240S",priority[x["level"]],x["volume_sol5m"]),reverse=True)
    report.update(finished_utc=utc(finished),calls=api.calls,budget=api.budget,
                  discovered_not_selected=max(0,len(pools)-len(selected)),
                  investigated=sum(x["stage"]!="NOT_CHECKED" for x in results),
                  unique_mints_in_audit=len({r["ca"] for r in results if "ca" in r}),
                  standard_only=sum(x["level"]=="V2_STANDARD" for x in candidates),
                  strict=sum(x["level"]=="V3_STRICT" for x in candidates),
                  fresh_matches=sum(x["freshness_at_finish"]=="WITHIN_240S" for x in candidates),
                  stale_matches=sum(x["freshness_at_finish"]=="STALE_RECHECK" for x in candidates),
                  wait=sum(x["status"]=="WAIT" for x in results),
                  filter_fail=sum(x["status"]=="FILTER_FAIL" for x in results),
                  ready="NOT_CHECKED",paper_entries=0)
    return report,results,candidates

def save(report,rows,candidates,out):
    out.mkdir(parents=True,exist_ok=True)
    for name,data in [("audit",rows),("candidates",candidates)]:
        (out/(name+".json")).write_text(json.dumps(data,indent=2,allow_nan=False))
        fields=list(dict.fromkeys(["name","ca","pool","level","status","reason","chart"]+
                                  [k for row in data for k in row]))
        with (out/(name+".csv")).open("w",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=fields)
            # Spreadsheet formula injection guard for untrusted provider text.
            w.writeheader()
            for row in data:
                w.writerow({k:("'"+v if isinstance(v,str) and v.startswith(("=","+","-","@","\t","\r")) else v)
                            for k,v in row.items()})
    (out/"report.json").write_text(json.dumps(report,indent=2))
    lines=["# TUYUL ML SCREENER V"+str(report.get("version","1.1")),"READ ONLY / WATCHLIST / LIVE OFF",
           "Candidates are provisional, never entry recommendations.",
           "Raw discovery: "+str(report.get("raw_discovery",0))+"; unique supported pools: "+str(report.get("unique_pools",0))+"; unique mints: "+str(report.get("unique_mints",0)),
           "API calls: "+str(report["calls"])+"; chart attempts: "+str(report.get("chart_attempts",0))+"; full attempts: "+str(report.get("full_attempts",0)),
           "Fresh matches: "+str(report.get("fresh_matches",0))+"; stale snapshots require recheck: "+str(report.get("stale_matches",0)),
           "Strict: "+str(report["strict"])+"; Standard only: "+str(report["standard_only"])+"; WAIT: "+str(report["wait"]),
           "Parent gates NOT_CHECKED. Reserve observation timestamp unavailable.",
           "Providers: "+json.dumps(report.get("providers",{})),
           "Seed mints: "+str(report.get("seed_mints",0)),
           "Ranked mints: "+str(report.get("ranked_mints",0)),
           "Ranking lanes: "+json.dumps(report.get("ranking_lanes",{})),
           "WAIT breakdown: "+json.dumps(report.get("wait_reasons",{})),
           ""]
    for x in candidates:
        lines.append("- "+x["level"]+" | CA: "+x["ca"]+" | "+x["freshness_at_finish"]+" | "+x["chart"])
    for e in report["errors"]:
        lines.append("- API blocker: "+str(e).replace("\n"," "))
    if not candidates:
        lines.append("No provisional matches in evaluated scope; not a whole-market claim.")
    md="\n".join(lines)+"\n"
    (out/"SUMMARY.md").write_text(md)
    print(md)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:
            f.write(md)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--limit",type=int,default=30,choices=range(1,31))
    ap.add_argument("--discovery-limit",type=int,default=500,choices=range(1,501))
    ap.add_argument("--chart-limit",type=int,default=100,choices=range(1,101))
    ap.add_argument("--pools",default="",help="comma-separated Solana pool addresses, not mints")
    ap.add_argument("--out",default="ml_scanner_out")
    args=ap.parse_args()
    supplied=list(dict.fromkeys(s.strip() for s in args.pools.split(",") if s.strip()))
    if len(supplied)>min(args.limit,args.chart_limit):
        ap.error("manual pools exceed limit")
    save(*scan(args.limit,supplied,args.discovery_limit,args.chart_limit),Path(args.out))

if __name__=="__main__":
    main()
