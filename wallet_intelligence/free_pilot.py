"""Wallet Intelligence V1.2: KOL feed research, SOL episodes, sampled verification."""
import argparse
import json
import statistics
import time
from collections import Counter
from pathlib import Path
from ml_scanner import free_sources as fs
from wallet_intelligence.engine import fit, wallet_features

DAY=86400000

def episodes(trades):
    """Observed flat-to-flat feed episodes, opening holdings and missing trades unknown."""
    groups={}
    for t in trades:groups.setdefault(t["mint"],[]).append(t)
    out=[];unknown=0
    for mint,batch in groups.items():
        batch.sort(key=lambda r:r["ts"])
        if len({t["ts"] for t in batch})!=len(batch):
            unknown+=1;continue
        pos=buy=sell=0.;opened=None;local=[];invalid=False
        for t in batch:
            if t["side"]=="buy":
                if opened is None:opened=t
                buy+=t["sol"];pos+=t["amount"]
            elif opened is None or t["amount"]>pos+max(1e-9,pos*1e-8):
                invalid=True;break
            else:
                pos-=t["amount"];sell+=t["sol"]
                if abs(pos)<=max(1e-9,t["amount"]*1e-8):
                    local.append({"mint":mint,"entry":opened["ts"],"exit":t["ts"],"gross_return":sell/buy-1,"buy":opened,"sell":t})
                    pos=buy=sell=0.;opened=None
        if invalid:unknown+=1;continue
        if opened is not None:unknown+=1
        out.extend(local)
    return out,unknown

def run(made,helius,mode,now):
    report={"version":"1.2","status":"NOT_VALIDATED","mode":mode,"as_of_ms":now,"okx":"OFF","live":False,"paper_signals":0,"smart_proxy":"SMART_PROXY_UNAVAILABLE","probe":fs.probe(made,helius)}
    features=[];closed=[];coverage=Counter();checks=Counter();unknown=0
    if mode=="pilot" and all(v["status"]=="PASS" for v in report["probe"].values()):
        try:
            wallets=fs.leaders(made)
            report["wallets_discovered"]=len(wallets)
            report["cohorts"]=dict(Counter(wallets.values()))
            for wallet,kind in wallets.items():
                # Feed is documented for tracked KOLs, alpha-only history not guaranteed.
                if kind!="KOL":
                    coverage["ALPHA_DISCOVERY_ONLY"]+=1;continue
                trades,status=fs.wallet_feed(made,wallet,now-30*DAY,now)
                coverage[status]+=1
                if status!="START_BOUNDARY_OBSERVED":continue
                batch,u=episodes(trades);unknown+=u;closed.extend(batch)
                # Prior-only wallet features, no retrospective leaderboard or entry market values as predictors.
                batch.sort(key=lambda r:r["entry"])
                for i,r in enumerate(batch):
                    x=wallet_features(batch,r["entry"])
                    if x[0]>0:
                        features.append(dict(entry=r["entry"],exit=r["exit"],gross_return=r["gross_return"],x=x))
                # Audit at most two episodes/wallet, evenly selected; not a fully verified sample.
                if batch:
                    for i in sorted(set((0,len(batch)-1))):
                        r=batch[i]
                        for side in ("buy","sell"):
                            t=r[side]
                            checks[fs.tx_sample(helius,t["sig"],wallet,t["mint"])]+=1
        except fs.Blocked as e:report["blocker"]=str(e)
    elif any(v["status"]!="PASS" for v in report["probe"].values()):
        report["blocker"]="PROBE_INCOMPLETE"
    report.update(history_coverage=dict(coverage),unknown_positions=unknown,observed_closed=len(closed),
        transaction_verification_sample=dict(checks),feature_rows=len(features),
        observed_median_hold_minutes=statistics.median((r["exit"]-r["entry"])/60000 for r in closed) if closed else None,
        observed_median_gross_sol_return=statistics.median(r["gross_return"] for r in closed) if closed else None,
        research=fit(features),model_scope="EX_POST_KOL_FEED_PRIOR_WALLET_FEATURES_ONLY",
        providers={"madeonsol":made.report(),"helius":helius.report()})
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--mode",choices=["probe","pilot"],default="probe")
    mode=p.parse_args().mode
    deadline=time.monotonic()+660
    report=run(fs.Client("madeonsol",35,deadline),fs.Client("helius",45,deadline),mode,int(time.time()*1000))
    out=Path("wallet_intelligence_out");out.mkdir(exist_ok=True)
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,indent=2,allow_nan=False))
    if "blocker" in report:raise SystemExit(2)

if __name__=="__main__":main()
