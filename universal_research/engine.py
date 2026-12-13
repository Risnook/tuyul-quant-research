"""Universal pullback research. Offline, no orders, no fixed age/holding."""
from pathlib import Path
import json
import numpy as np
import pandas as pd
from sklearn.tree import DecisionTreeClassifier

FRAMES=(5,15,60,240,1440)
FAMILIES=("seller_exhaustion","volume_absorption","smart_money_proxy","liquidity_sweep","momentum_reversal")
TARGETS=(.30,.50,1.,2.,3.)
STOP=.10
COSTS=(.02,.05,.10)
FEATURES=["dd","ret","volratio","sellratio","imbalance","buyshare","reclaim","body","reserve","smart_ratio","turnover","trades","close_loc"]
OUT=Path("universal_out")

def load():
    # Existing pinned archive; do not alter old dataset or collector.
    cols=["mint","pool_id","ts","open","high","low","close","buy_sol","sell_sol","n_buys","n_sells","resq_sol","skill_buy"]
    b=pd.read_parquet("data/pump_minutes",columns=cols)
    for c in cols:
        if b[c].dtype=="object":
            b[c]=b[c].map(lambda x:x.decode() if isinstance(x,bytes) else x)
    b=b.rename(columns=dict(open="o",high="h",low="l",close="c",buy_sol="buy",sell_sol="sell",n_buys="nb",n_sells="ns",resq_sol="reserve"))
    t=pd.to_datetime(b.ts,utc=True,format="mixed",errors="coerce")
    b["ts"]=t.astype("int64")//60_000_000_000
    for c in ["o","h","l","c","buy","sell","nb","ns","reserve"]:
        b[c]=pd.to_numeric(b[c],errors="coerce")
    b["smart"]=pd.to_numeric(b.skill_buy.str.strip("{}").str.split(",").str[9],errors="coerce").where(b.skill_buy.str.strip("{}").str.split(",").str.len()==11)
    b=b.drop(columns="skill_buy")
    good=t.notna()&t.eq(t.dt.floor("min"))&b.mint.notna()&b.pool_id.notna()
    good&=np.isfinite(b[["o","h","l","c","buy","sell","nb","ns"]]).all(axis=1)
    good&=(b[["o","h","l","c"]]>0).all(axis=1)&(b[["buy","sell","nb","ns"]]>=0).all(axis=1)
    good&=(b.l<=b[["o","c"]].min(axis=1))&(b.h>=b[["o","c"]].max(axis=1))
    good&=~b.duplicated(["mint","ts"],False)
    audit={"raw_rows":len(b),"raw_mints":b.mint.nunique(),"dropped":int((~good).sum())}
    b=b.loc[good].sort_values(["mint","ts"]).reset_index(drop=True)
    b["seg"]=(b.mint.ne(b.mint.shift())|b.pool_id.ne(b.pool_id.shift())|b.ts.diff().ne(1)).cumsum()
    audit.update(clean_rows=len(b),mints=b.mint.nunique(),segments=b.seg.nunique(),first_minute=int(b.ts.min()),last_minute=int(b.ts.max()))
    return b,audit

def aggregate(b,k):
    d=b.assign(bucket=b.ts//k*k, smart_ok=b.smart.notna().astype(int))
    a=d.groupby(["seg","bucket"],sort=False).agg(mint=("mint","first"),pool=("pool_id","first"),o=("o","first"),h=("h","max"),l=("l","min"),c=("c","last"),buy=("buy","sum"),sell=("sell","sum"),nb=("nb","sum"),ns=("ns","sum"),reserve=("reserve","last"),smart=("smart","sum"),smart_ok=("smart_ok","sum"),n=("ts","size"),first=("ts","min"),last=("ts","max"))
    a=a.reset_index()
    a=a.loc[(a.n==k)&(a["first"]==a.bucket)&(a["last"]==a.bucket+k-1)].copy().reset_index(drop=True)
    a["smart"]=a.smart.where(a.smart_ok==k)
    a["end"]=a.bucket+k
    a["run"]=(a.seg.ne(a.seg.shift())|a.bucket.diff().ne(k)).cumsum()
    return a

def features(a):
    a=a.copy()
    run=a.run
    depth=a.groupby("run",sort=False).cumcount()+1
    def lag(x,n=1):return x.shift(n).where(depth>n)
    def roll(x,n,method="sum"):return getattr(x.rolling(n),method)().where(depth>=n)
    v=a.buy+a.sell
    prevpeak=lag(roll(a.h,4,"max"))
    prevfloor=lag(roll(a.l,4,"min"))
    a["dd"]=1-a.c/prevpeak
    a["ret"]=a.c/lag(a.c)-1
    a["turnover"]=v
    a["trades"]=a.nb+a.ns
    a["volratio"]=v/lag(roll(v,2)/2).replace(0,np.nan)
    a["sellratio"]=a.sell/lag(roll(a.sell,2)/2).replace(0,np.nan)
    a["imbalance"]=(a.buy-a.sell)/v.replace(0,np.nan)
    a["buyshare"]=a.nb/a.trades.replace(0,np.nan)
    a["smart_ratio"]=a.smart/a.buy.replace(0,np.nan)
    a["reclaim"]=a.c/prevfloor-1
    a["body"]=(a.c-a.o)/a.o
    a["close_loc"]=(a.c-a.l)/(a.h-a.l).replace(0,np.nan)
    base=(depth>=5)&(a.dd>=.15)&(v>0)&(a.trades>0)&(a.reserve>0)
    masks={
        "seller_exhaustion":base&(a.sellratio<.75)&(a.ret>0)&(a.close_loc>=.5),
        "volume_absorption":base&(a.volratio>=1)&(a.imbalance<0)&(a.ret>=-.02)&(a.close_loc>=.6),
        "smart_money_proxy":base&(a.smart_ratio>=.2)&(a.imbalance>0),
        "liquidity_sweep":base&(a.l<prevfloor)&(a.c>prevfloor)&(a.body>0),
        "momentum_reversal":base&(a.l>lag(a.l))&(a.c>lag(a.h))&(a.volratio>=1)&(a.imbalance>0)}
    return a.replace([np.inf,-np.inf],np.nan),masks

def partition(t,bounds):
    return int(np.searchsorted(bounds,t,side="right"))

def outcome(o,h,l,ts,entry_idx,cut,tp,stop=STOP):
    # One-minute path, next open. Both barriers touched in same bar: unknown.
    if entry_idx>=len(ts) or ts[entry_idx]>=cut:return ("NO_ENTRY",None,None,None)
    px=o[entry_idx]
    j=entry_idx
    peak=0.
    while j<len(ts) and ts[j]<cut:
        if j>entry_idx and ts[j]!=ts[j-1]+1:break
        peak=max(peak,h[j]/px-1)
        # Gap through stop modeled at open, not optimistic stop level.
        if o[j]<=px*(1-stop):return ("LOSS",int(ts[j]+1),float(o[j]/px-1),peak)
        if o[j]>=px*(1+tp):return ("WIN",int(ts[j]+1),tp,peak)
        up=h[j]>=px*(1+tp);down=l[j]<=px*(1-stop)
        if up and down:return ("AMBIGUOUS",None,None,peak)
        if down:return ("LOSS",int(ts[j]+1),-stop,peak)
        if up:return ("WIN",int(ts[j]+1),tp,peak)
        j+=1
    return ("CENSORED",None,None,peak)

def observed_peak(o,h,ts,idx,cut):
    if idx>=len(ts) or ts[idx]>=cut:return np.nan
    j=idx
    peak=0.
    while j<len(ts) and ts[j]<cut and (j==idx or ts[j]==ts[j-1]+1):
        peak=max(peak,h[j]/o[idx]-1)
        j+=1
    return peak

def events(b,a,masks,k,bounds):
    arrays={int(seg):(g.ts.to_numpy(),g.o.to_numpy(),g.h.to_numpy(),g.l.to_numpy()) for seg,g in b.groupby("seg",sort=False) if len(g)>=k*5}
    rows=[]
    last={}
    for family,mask in masks.items():
        for r in a.loc[mask].itertuples(index=False):
            s=partition(r.end,bounds)
            if s>2:continue
            # Non-overlap in signal generation: one signal per mint/family per timeframe.
            key=(family,r.mint)
            if r.end<last.get(key,-1):continue
            last[key]=r.end+k
            if r.seg not in arrays:continue
            ts,o,h,l=arrays[r.seg]
            idx=int(np.searchsorted(ts,r.end))
            row={"family":family,"frame":k,"mint":r.mint,"pool":r.pool,"time":int(r.end),"split":s}
            row.update({f:getattr(r,f) for f in FEATURES})
            if idx>=len(ts) or ts[idx]!=r.end or r.end>=bounds[s]:
                row["peak"]=np.nan
                for tp in TARGETS:row.update({f"state_{tp}":"NO_ENTRY",f"exit_{tp}":np.nan,f"ret_{tp}":np.nan})
            else:
                row["peak"]=observed_peak(o,h,ts,idx,bounds[s])
                for tp in TARGETS:
                    state,exit_,ret,_=outcome(o,h,l,ts,idx,bounds[s],tp)
                    row.update({f"state_{tp}":state,f"exit_{tp}":exit_,f"ret_{tp}":ret})
            rows.append(row)
    return pd.DataFrame(rows)

def net_return(r,cost):
    # Assumed aggregate round-trip cost applied multiplicatively; no actual quotes.
    return (1+r)*(1-cost)-1

def metrics(d,tp,cost=.05):
    state=d[f"state_{tp}"]
    r=net_return(d[f"ret_{tp}"].dropna().to_numpy(float),cost)
    win=r[r>0];loss=r[r<0]
    return dict(signals=len(d),no_entry=int((state=="NO_ENTRY").sum()),closed=len(r),ambiguous=int((state=="AMBIGUOUS").sum()),censored=int((state=="CENSORED").sum()),wins=len(win),win_rate=float(len(win)/len(r)) if len(r) else None,net_per_1usd=float(r.sum()),expectancy=float(r.mean()) if len(r) else None,pf=float(win.sum()/-loss.sum()) if len(loss) else None,observed_hit=int((d.peak>=tp).sum()),observed_peak_available=int(d.peak.notna().sum()))

def portfolio(d,tp,cost,cut):
    # $10 paper research, $1/order, $1 cash reserve, max 4 positions,
    # max 6 entries/day, daily realized halt $5. Unknown locks capital to cutoff.
    equity=10.;cash=10.;active=[];trades=0;closed=0;wins=0;gp=gl=0.;peak=10.;dd=0.;daily={};pnl_day={};unknown=0
    def settle(t):
        nonlocal equity,cash,active,closed,wins,gp,gl,peak,dd
        due=sorted([x for x in active if x[0]<=t],key=lambda x:x[0])
        for e,m,r in due:
            if r is None:continue
            cash+=1+r;equity+=r;closed+=1;wins+=r>0;gp+=max(r,0);gl+=max(-r,0)
            day=e//1440;pnl_day[day]=pnl_day.get(day,0)+r
            peak=max(peak,equity);dd=max(dd,1-equity/peak)
        active=[x for x in active if x[0]>t or x[2] is None]
    for x in d.sort_values(["time","mint"]).to_dict("records"):
        t=int(x["time"]);settle(t)
        day=t//1440
        if x[f"state_{tp}"]=="NO_ENTRY" or len(active)>=4 or cash<2 or daily.get(day,0)>=6 or pnl_day.get(day,0)<=-5 or any(a[1]==x["mint"] for a in active):continue
        cash-=1;trades+=1;daily[day]=daily.get(day,0)+1
        if pd.isna(x[f"ret_{tp}"]):
            active.append((cut+1,x["mint"],None));unknown+=1
        else:active.append((int(x[f"exit_{tp}"]),x["mint"],net_return(x[f"ret_{tp}"],cost)))
    settle(cut)
    return dict(paper_entries=trades,paper_closed=closed,paper_unknown=unknown,paper_realized_net=equity-10,paper_pf=gp/gl if gl else None,paper_win_rate=wins/closed if closed else None,paper_realized_dd=dd,paper_worst_case_end_equity=equity-unknown,executable_trades=0)

def model_features(d):
    # Missing data explicit via indicators; no price outcomes or age features.
    x=d[FEATURES].astype(float)
    return np.concatenate([x.fillna(0).to_numpy(),x.isna().to_numpy(float)],axis=1)

def research(e,bounds):
    result=[];selected=[]
    for k in FRAMES:
        for family in FAMILIES:
            g=e[(e.frame==k)&(e.family==family)] if len(e) else e
            if g.empty:
                result.append(dict(frame=k,family=family,status="INSUFFICIENT_SIGNALS"));continue
            train=g[g.split==0];val=g[g.split==1];test=g[g.split==2]
            choices=[]
            for tp in TARGETS:
                state=f"state_{tp}"
                known=train[train[state].isin(["WIN","LOSS"])]
                modes=[("RULE",None,0.)]
                if len(known)>=50 and known[state].nunique()==2 and min(known[state].value_counts())>=10:
                    model=DecisionTreeClassifier(max_depth=3,min_samples_leaf=20,random_state=42)
                    model.fit(model_features(known),(known[state]=="WIN").astype(int))
                    modes.extend(("ML_TREE",model,q) for q in (.5,.65,.8))
                for mode,model,q in modes:
                    def select(d):
                        if model is None or d.empty:return d
                        return d[model.predict_proba(model_features(d))[:,1]>=q]
                    v=select(val)
                    m=metrics(v,tp)
                    # Select only on validation, penalize every unresolved entered event as -100%.
                    pessimistic=m["net_per_1usd"]-m["ambiguous"]-m["censored"]
                    result.append(dict(frame=k,family=family,mode=mode,threshold=q,target=tp,split="validation",status="EVALUATED",**m,selection_score=pessimistic))
                    if m["closed"]>=20 and m["expectancy"] is not None and m["expectancy"]>0 and pessimistic>0:
                        choices.append((pessimistic,m["closed"],tp,mode,q,model))
                    if mode=="RULE":
                        # All preregistered baselines reported; not used to pick winner.
                        for cost in COSTS:
                            mm=metrics(test,tp,cost)
                            result.append(dict(frame=k,family=family,mode=mode,threshold=q,target=tp,split="holdout_baseline",cost=cost,status="EVALUATED",**mm,**portfolio(test,tp,cost,bounds[2])))
            if choices:
                score,n,tp,mode,q,model=max(choices,key=lambda z:(z[0],z[1]))
                t=test if model is None or test.empty else test[model.predict_proba(model_features(test))[:,1]>=q]
                for cost in COSTS:
                    selected.append(dict(frame=k,family=family,mode=mode,threshold=q,target=tp,cost=cost,validation_score=score,**metrics(t,tp,cost),**portfolio(t,tp,cost,bounds[2])))
            else:
                selected.append(dict(frame=k,family=family,status="NO_VALIDATION_WINNER"))
    return pd.DataFrame(result),pd.DataFrame(selected)

def main():
    OUT.mkdir(exist_ok=True)
    b,audit=load()
    # Reused chronological boundaries, not a virgin external holdout.
    bounds=[29831467,29832249,29833031]
    if int(b.ts.max())>=bounds[2]:raise ValueError("dataset differs from pinned archive")
    coverage=[];all_events=[]
    for k in FRAMES:
        a=aggregate(b,k)
        a,masks=features(a)
        depth=a.groupby("run",sort=False).cumcount()+1
        row={"frame":k,"complete_bars":len(a),"mints":a.mint.nunique(),"five_contiguous_bars":int((depth>=5).sum()),"eligible_mints":a.loc[depth>=5,"mint"].nunique()}
        for f,mask in masks.items():row[f]=int(mask.sum())
        coverage.append(row)
        print("COVERAGE",json.dumps(row),flush=True)
        ev=events(b,a,masks,k,bounds)
        if len(ev):all_events.append(ev)
    e=pd.concat(all_events,ignore_index=True) if all_events else pd.DataFrame()
    e.to_csv(OUT/"events.csv",index=False)
    pd.DataFrame(coverage).to_csv(OUT/"coverage.csv",index=False)
    r,s=research(e,bounds)
    r.to_csv(OUT/"comparison.csv",index=False);s.to_csv(OUT/"selected_holdout.csv",index=False)
    audit.update(bounds=bounds,signals=len(e),actual_executable_trades=0,validation="NOT_VALIDATED",cost_model="assumed 2/5/10% round trip; not observed quotes",dataset="pinned fly-trader-seed",holdout="reused exploratory")
    (OUT/"audit.json").write_text(json.dumps(audit,indent=2))
    print("AUDIT",json.dumps(audit),flush=True)
    print("SELECTED",s.to_json(orient="records"),flush=True)
    print("COVERAGE_TABLE",pd.DataFrame(coverage).to_json(orient="records"),flush=True)
    # Compact baseline results at 5% cost, 30% target for each family/timeframe.
    if len(r) and "split" in r:
        z=r[(r.split=="holdout_baseline")&(r.cost==.05)&(r.target==.30)]
        print("BASELINES",z.to_json(orient="records"),flush=True)

if __name__=="__main__":main()
