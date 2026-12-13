"""Fixed-rule screening ablation, research only. No production filter changes."""
import json
from pathlib import Path
from collections import Counter
from itertools import product
import numpy as np
import pandas as pd
from entry_exit_research import engine as v1
from entry_exit_research_v2 import engine as v2
from entry_exit_research_v3 import paper_risk as risk

OUT=Path("screen_ablation_out")
COSTS=(.02,.05,.10)
DELAYS=(0,1,2)
BOUNDS=v1.BOUNDS
THRESHOLDS=(.10,.20)
COHORTS=("NO_ML","CORRECTION_ONLY","ML_V2_AT_TRIGGER","ML_V3_AT_TRIGGER","ML_V2_LEGACY","ML_V3_LEGACY")
POLICY="tp50_sl10"

def signal_masks(b,f,threshold):
    n=b.groupby("seg",sort=False).cumcount()
    rising=(b.c>b.c.shift())&(n>0)
    pos=f.imb>0
    seller=(f.sellratio<.75)&rising&pos
    smart=(f.smart>=threshold)&rising&pos
    # Last 3 closed bars, no evidence crosses a contiguous segment or split boundary.
    splits=pd.Series(np.searchsorted(BOUNDS,b.ts+1,side="right"),index=b.index)
    def recent(x):
        return x | (x.shift(1,fill_value=False)&(n>=1)&splits.eq(splits.shift(1))) | (x.shift(2,fill_value=False)&(n>=2)&splits.eq(splits.shift(2)))
    return rising&pos&recent(seller)&recent(smart)&(splits<3)

def first_seeds(b,mask):
    x=b.loc[mask,["mint","seg","ts"]].copy()
    x["split"]=np.searchsorted(BOUNDS,x.ts+1,side="right")
    return x[x.split<3].drop_duplicates(["mint","split"])

def generate(b,f):
    ml2,ml3=v1.screen(f,b)
    masks={}
    for q in THRESHOLDS:
        sig=signal_masks(b,f,q)
        for name,mask in (("NO_ML",sig),("CORRECTION_ONLY",sig&(f.dd>=.15)),
                ("ML_V2_AT_TRIGGER",sig&ml2),("ML_V3_AT_TRIGGER",sig&ml3),
                ("ML_V2_LEGACY",ml2),("ML_V3_LEGACY",ml3)):
            masks[(q,name)]=first_seeds(b,mask)
    wanted=set().union(*(set(d.seg) for d in masks.values()))
    groups={int(s):g.index.to_numpy() for s,g in b[b.seg.isin(wanted)].groupby("seg",sort=False)}
    rows=[];cache={};anchor_counts={}
    for (q,name),seeds in masks.items():
        anchor_counts[f"{q}:{name}"]=len(seeds)
        for idx,r in seeds.iterrows():
            ix=groups[int(r.seg)];a=int(np.searchsorted(ix,idx));s=int(r["split"]);cut=BOUNDS[s]
            if int(r.seg) not in cache:
                g={k:b.loc[ix,k].to_numpy() for k in ("ts","o","h","l","c")}
                g.update({k:f.loc[ix,k].to_numpy() for k in ("structure_low","atr","flow_exit","imb","sellratio","smart","higher_low")})
                cache[int(r.seg)]=(g,{})
            g,outcomes=cache[int(r.seg)]
            j=v2.trigger(g,a,("seller_smart",.75,q,3),cut) if name.endswith("LEGACY") else a
            if j is None:continue
            if (j,s) not in outcomes:
                vals={}
                for cost,delay in product(COSTS,DELAYS):
                    key=f"{cost}|{delay}"
                    state,t,ret,_=v1.simulate(g,j,cut,POLICY,cost,delay)
                    vals.update({key+"s":state,key+"t":t,key+"r":ret})
                outcomes[(j,s)]=vals
            rows.append(dict(cohort=name,smart_threshold=q,mint=r.mint,split=s,anchor=int(r.ts+1),
                trigger_time=int(g["ts"][j]+1),**outcomes[(j,s)]))
    return pd.DataFrame(rows),anchor_counts

def portfolio(d,key,delay):
    # Same capital/risk config, with a sticky daily halt once realized loss reaches $5.
    cash=equity=peak=risk.CAPITAL;dd=0.;active=[];pnl=Counter();halted=set();daily=Counter();closed=[];unknown=0
    blocked=Counter()
    def settle(t):
        nonlocal cash,equity,peak,dd,active
        due=sorted([a for a in active if a[0]<=t and a[2] is not None],key=lambda a:(a[0],a[1]))
        for end,m,r in due:
            cash+=risk.ORDER+r;equity+=r;closed.append(r)
            day=(end+420)//1440;pnl[day]+=r
            if pnl[day]<=-risk.DAILY_LOSS_HALT:halted.add(day)
            peak=max(peak,equity);dd=max(dd,1-equity/peak)
        active=[a for a in active if not (a[0]<=t and a[2] is not None)]
    for x in d.sort_values(["trigger_time","mint"]).to_dict("records"):
        t=int(x["trigger_time"])+delay;settle(t);day=(t+420)//1440
        if x[key+"s"] in ("NO_ENTRY","INVALID_STOP","NO_TRIGGER"):blocked["no_entry"]+=1;continue
        if day in halted:blocked["daily_halt"]+=1;continue
        if len(active)>=risk.MAX_POSITIONS:blocked["max_positions"]+=1;continue
        if cash<risk.ORDER+risk.CASH_RESERVE:blocked["cash"]+=1;continue
        if any(a[1]==x["mint"] for a in active):blocked["duplicate"]+=1;continue
        cash-=risk.ORDER;daily[day]+=1
        if pd.isna(x[key+"r"]):unknown+=1;active.append((10**12,x["mint"],None))
        else:active.append((int(x[key+"t"]),x["mint"],risk.ORDER*float(x[key+"r"])))
    settle(10**11)
    r=np.asarray(closed);wins=r[r>0];loss=r[r<0]
    return dict(paper_entries=sum(daily.values()),paper_closed=len(r),paper_unknown=unknown,
        paper_win_rate=float(len(wins)/len(r)) if len(r) else None,
        paper_pf=float(wins.sum()/-loss.sum()) if len(loss) else None,
        paper_expectancy_usd=float(r.mean()) if len(r) else None,
        paper_net=float(r.sum()),paper_realized_dd=dd,paper_worst_case_equity=equity-risk.ORDER*unknown,
        paper_entries_by_day=dict(daily),paper_realized_pnl_by_day=dict(pnl),blocked=dict(blocked))

def main():
    OUT.mkdir(exist_ok=True)
    b,audit=v1.load()
    if int(b.ts.max())>=BOUNDS[-1]:raise ValueError("archive differs from pinned split")
    f=v1.feature_frame(b);e,anchors=generate(b,f)
    # Include days with raw data, even with zero signals. Days with no raw data are NOT zero-signal observations.
    d=b[["mint","ts"]].copy()
    d["split"]=np.searchsorted(BOUNDS,d.ts+1,side="right")
    d["day"]=(d.ts+1+420)//1440
    daycov=d.groupby(["split","day"]).agg(bars=("ts","size"),mints=("mint","nunique"),observed_minutes=("ts","nunique")).reset_index()
    daycov.to_csv(OUT/"day_coverage.csv",index=False)
    audit.update(paper_risk=risk.settings(),anchor_counts=anchors,trigger_rows=len(e),
        smart_data_mints=int(b.loc[f.smart.notna(),"mint"].nunique()),sellratio_data_mints=int(b.loc[f.sellratio.notna(),"mint"].nunique()),
        executable_trades=0,validation="NOT_VALIDATED",holdout="reused",daily_halt="sticky within WIB day",
        limitations="No wallet identities or point-in-time skill provenance, actual quotes, MTM drawdown, independent holdout; no fixed age/holding; first trigger per mint per split; no daily count cap.")
    print("AUDIT",json.dumps(audit),flush=True);print("DAY_COVERAGE",daycov.to_json(orient="records"),flush=True)
    (OUT/"audit.json").write_text(json.dumps(audit,indent=2))
    if e.empty:print("NO_TRIGGERS");return
    e.to_parquet(OUT/"events.parquet",index=False)
    rows=[];daily_rows=[]
    for s,q,cohort,cost,delay in product(range(3),THRESHOLDS,COHORTS,COSTS,DELAYS):
        z=e[(e.split==s)&(e.smart_threshold==q)&(e.cohort==cohort)]
        key=f"{cost}|{delay}"
        m=v1.metrics(z,key)
        r=z[key+"r"].dropna()
        largest=max(0.,float(r.max())) if len(r) else 0.
        p=portfolio(z,key,delay)
        rows.append(dict(split=s,threshold=q,cohort=cohort,cost=cost,delay=delay,**m,
            net_without_top_win=float(r.sum()-largest),**p))
        if cost==.05 and delay==0:
            signal_days=Counter((int(t)+420)//1440 for t in z.trigger_time)
            for x in daycov[daycov.split==s].to_dict("records"):
                day=x["day"];daily_rows.append(dict(**x,threshold=q,cohort=cohort,
                    signals=signal_days[day],paper_entries=p["paper_entries_by_day"].get(day,0),
                    paper_realized_net=p["paper_realized_pnl_by_day"].get(day,0.)))
    result=pd.DataFrame(rows);daily=pd.DataFrame(daily_rows)
    result.to_csv(OUT/"comparison.csv",index=False);daily.to_csv(OUT/"daily.csv",index=False)
    print("PRIMARY",result[(result.cost==.05)&(result.delay==0)].to_json(orient="records"),flush=True)
    cols=["split","threshold","cohort","cost","delay","signals","closed","unknown","win_rate","pf","expectancy","net_per_1usd","net_without_top_win","paper_entries","paper_closed","paper_unknown","paper_win_rate","paper_pf","paper_net","paper_realized_dd"]
    print("HOLDOUT_STRESS",result[result.split==2][cols].to_json(orient="records"),flush=True)
    print("DAILY_HOLDOUT",daily[daily.split==2].to_json(orient="records"),flush=True)
if __name__=="__main__":main()
