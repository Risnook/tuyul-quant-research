"""Offline entry/exit research. No execution, network market queries, or scheduling."""
import json
from pathlib import Path
from collections import Counter
import numpy as np
import pandas as pd
from sklearn.tree import DecisionTreeClassifier, export_text
from universal_research.engine import load
from ml_scanner.scanner import VOLUME, RESERVE, IMBALANCE, BUY_SHARE

OUT=Path("entry_exit_out")
BOUNDS=(29831467,29832249,29833031) # reused exploratory chronology, not independent holdout
ENTRIES=("baseline","higher_low","bos","retest","seller_exhaustion","smart_proxy","technical")
POLICIES={
    "tp30_sl10":(.30,.10,None,False),
    "tp50_sl10":(.50,.10,None,False),
    "tp100_sl10":(1.,.10,None,False),
    "tp200_sl10":(2.,.10,None,False),
    "tp300_sl10":(3.,.10,None,False),
    "tp50_structure_atr":(.50,.10,None,True),
    "tp100_structure_atr":(1.,.10,None,True),
    "trail20_10":(None,.10,(.20,.10),False),
    "trail50_20":(None,.10,(.50,.20),False),
    "partial30_50_100":(None,.10,None,False),
    "flow_exit":(None,.10,None,False),
}
FEATS=["dd","vol","vr","share","imb","sellratio","ret5","rsi","stoch","stoch_d","ema","vwap","atr","smart","hour_sin","hour_cos","day_sin","day_cos","trend5","trend15","trend60"]
COSTS=(.02,.05,.10)
def split(t):return int(np.searchsorted(BOUNDS,t,side="right"))

def feature_frame(b):
    n=b.groupby("seg",sort=False).cumcount()+1
    def lag(x,k=1):return x.shift(k).where(n>k)
    def roll(x,k,fn="sum"):return getattr(x.rolling(k),fn)().where(n>=k)
    def ema(x,k,alpha=None):
        # Only contiguous segments with sufficient warmup; no backfill.
        return x.groupby(b.seg,sort=False).ewm(alpha=alpha or 2/(k+1),min_periods=k,adjust=False).mean().droplevel(0)
    c,o,h,l=b.c,b.o,b.h,b.l
    v=b.buy+b.sell; vol=roll(v,5); flow=roll(b.buy-b.sell,5)
    nb=roll(b.nb,15); ns=roll(b.ns,15)
    delta=c-lag(c)
    up=ema(delta.clip(lower=0),14,1/14); dn=ema(-delta.clip(upper=0),14,1/14)
    rsi=100*up/(up+dn).replace(0,np.nan)
    stoch=100*(rsi-roll(rsi,14,"min"))/(roll(rsi,14,"max")-roll(rsi,14,"min")).replace(0,np.nan)
    k=roll(stoch,3)/3; d=roll(k,3)/3
    tr=pd.Series(np.maximum(h-l,np.maximum((h-lag(c)).abs(),(l-lag(c)).abs()).fillna(0)),index=b.index)
    atr=roll(tr,14)/14/c
    vwap=roll(v,15)/roll(3*v/(h+l+c),15).replace(0,np.nan)
    # Confirmed pivot low at previous candle; previous pivot value carried within segment.
    pivot=lag(l).where((lag(l)<lag(l,2))&(lag(l)<l))
    priorpivot=pivot.groupby(b.seg,sort=False).ffill().shift(1).where(n>1)
    hl=pivot.notna()&(pivot>priorpivot)&(c>lag(c))
    priorhigh=lag(roll(h,5,"max"))
    bos=c>priorhigh
    # Retest logic uses stored breakout in entry search, not a future pivot.
    share=nb/(nb+ns).replace(0,np.nan)
    vr=vol/lag(vol,5).replace(0,np.nan)
    imb=flow/vol.replace(0,np.nan)
    sellratio=roll(b.sell,5)/lag(roll(b.sell,5),5).replace(0,np.nan)
    dd=1-c/roll(h,15,"max")
    smart=roll(b.smart,5)/roll(b.buy,5).replace(0,np.nan)
    hour=((b.ts+1+420)//60)%24; day=((b.ts+1+420)//1440+3)%7
    f=pd.DataFrame(dict(dd=dd,vol=vol,vr=vr,share=share,imb=imb,sellratio=sellratio,
        ret5=c/lag(c,5)-1,rsi=rsi,stoch=k,stoch_d=d,ema=ema(c,9)/ema(c,21)-1,
        vwap=c/vwap-1,atr=atr,smart=smart,hour_sin=np.sin(hour*2*np.pi/24),
        hour_cos=np.cos(hour*2*np.pi/24),day_sin=np.sin(day*2*np.pi/7),day_cos=np.cos(day*2*np.pi/7),
        trend5=c/lag(c,5)-1,trend15=c/lag(c,15)-1,trend60=c/lag(c,60)-1,
        higher_low=hl,bos=bos,priorhigh=priorhigh,structure_low=roll(l,5,"min"),
        seller_exhaustion=(sellratio<.75)&(c>lag(c))&(imb>0),
        smart_proxy=(smart>=.20)&(imb>0)&(c>lag(c)),
        technical=(k>d)&(lag(k)<=lag(d))&(lag(k)<30)&(c>vwap),
        flow_exit=(imb<-.20)&(c<lag(c))&(vr>=1)))
    return f.replace([np.inf,-np.inf],np.nan)

def screen(f,b):
    v2=(f.dd>=.15)&(f.vol>VOLUME)&(b.reserve>RESERVE)&(f.imb>IMBALANCE)&(f.share>BUY_SHARE)
    return v2, v2&(f.vr<1)

def trigger(g,anchor,method,cut):
    # First causal trigger; pending setup invalidated by closed price below original structure.
    # No fixed waiting/holding clock. Missing data or split boundary ends observable search.
    if method=="baseline":return anchor
    floor=g["structure_low"][anchor]
    if not np.isfinite(floor):return None
    breakout=None
    for j in range(anchor,len(g["ts"])):
        if g["ts"][j]+1>=cut:break
        if g["c"][j]<floor:return None
        if method=="retest":
            if breakout is not None and g["l"][j]<=breakout*1.03 and g["c"][j]>=breakout and g["c"][j]>g["o"][j]:
                return j
            if g["bos"][j] and np.isfinite(g["priorhigh"][j]):
                breakout=g["priorhigh"][j]
        elif bool(g[method][j]):return j
    return None

def simulate(g,j,cut,policy,cost=.05,delay=0):
    # decision j is a closed bar. Entry is next open plus stress latency.
    i=j+1+delay
    if i>=len(g["ts"]) or g["ts"][i]>=cut:return ("NO_ENTRY",None,None,0.)
    px=g["o"][i]; target,sl,trail,structure=POLICIES[policy]
    stop=px*(1-sl)
    if structure:
        low=g["structure_low"][j]; atr=g["atr"][j]*g["c"][j]
        if not np.isfinite(low+atr):return ("INVALID_STOP",None,None,0.)
        stop=low-.5*atr
        if stop<=0 or stop>=px or stop<px*.9:return ("INVALID_STOP",None,None,0.)
    remaining=1.; realized=0.; peak=px
    # Partial sale 20/30/50% of original position, no operational TP change.
    targets=[(.30,.20),(.50,.30),(1.,.50)] if policy=="partial30_50_100" else ([(target,1.)] if target is not None else [])
    def net(price,frac):return frac*(price/px*(1-cost)-1)
    for k in range(i,len(g["ts"])):
        t=int(g["ts"][k])
        if t>=cut:break
        o,h,l,c=(g[x][k] for x in ("o","h","l","c"))
        # Open gap stop, then known open target crossings; conservative target fill.
        if o<=stop:return ("CLOSED",t,realized+net(o,remaining),0.)
        if policy=="flow_exit" and k>i and g["flow_exit"][k-1]:
            return ("CLOSED",t,realized+net(o,remaining),0.)
        while targets and o>=px*(1+targets[0][0]):
            p,f=targets.pop(0);realized+=net(px*(1+p),f);remaining-=f
        if remaining<1e-9:return ("CLOSED",t,realized,0.)
        if l<=stop and targets and h>=px*(1+targets[0][0]):
            return ("AMBIGUOUS",None,None,realized)
        if l<=stop:return ("CLOSED",t+1,realized+net(stop,remaining),0.)
        while targets and h>=px*(1+targets[0][0]):
            p,f=targets.pop(0);realized+=net(px*(1+p),f);remaining-=f
        if remaining<1e-9:return ("CLOSED",t+1,realized,0.)
        # Trail based on completed bar; applies from next bar only.
        peak=max(peak,h)
        if trail and peak/px-1>=trail[0]:stop=max(stop,peak*(1-trail[1]))
    return ("CENSORED",None,None,realized)

def generate(b,f):
    v2,v3=screen(f,b);rows=[];audit=Counter()
    # One first signal per mint per split and cohort, not chosen by outcome.
    for cohort,mask in (("V2",v2),("V3",v3)):
        seeds=b.loc[mask,["mint","seg","ts"]].copy()
        seeds["split"]=np.searchsorted(BOUNDS,seeds.ts+1,side="right")
        seeds=seeds[seeds.split<3].drop_duplicates(["mint","split"])
        audit[cohort]=len(seeds)
        wanted=set(seeds.seg)
        groups={int(s):g.index.to_numpy() for s,g in b[b.seg.isin(wanted)].groupby("seg",sort=False)}
        for idx,r in seeds.iterrows():
            ix=groups[int(r.seg)];a=int(np.searchsorted(ix,idx));s=int(r["split"]);cut=BOUNDS[s]
            g={k:b.loc[ix,k].to_numpy() for k in ("ts","o","h","l","c")}
            g.update({k:f.loc[ix,k].to_numpy() for k in f.columns})
            for entry in ENTRIES:
                j=trigger(g,a,entry,cut)
                row=dict(cohort=cohort,mint=r.mint,split=s,anchor=int(r.ts+1),entry=entry,
                         trigger_time=int(g["ts"][j]+1) if j is not None else np.nan)
                row.update({k:float(g[k][j]) if j is not None else np.nan for k in FEATS})
                for policy in POLICIES:
                    for cost in COSTS:
                        for delay in (0,2):
                            key=f"{policy}|{cost}|{delay}"
                            state,t,ret,partial=simulate(g,j,cut,policy,cost,delay) if j is not None else ("NO_TRIGGER",None,None,0.)
                            row[key+"s"]=state;row[key+"t"]=t;row[key+"r"]=ret;row[key+"p"]=partial
                rows.append(row)
    return pd.DataFrame(rows),dict(audit)

def metrics(d,key):
    states=d[key+"s"];r=d[key+"r"].dropna().astype(float)
    wins=r[r>0];loss=r[r<0]
    unknown=int(states.isin(["AMBIGUOUS","CENSORED"]).sum())
    return dict(signals=len(d),no_trigger=int((states=="NO_TRIGGER").sum()),no_entry=int(states.isin(["NO_ENTRY","INVALID_STOP"]).sum()),closed=len(r),unknown=unknown,
                ambiguous=int((states=="AMBIGUOUS").sum()),censored=int((states=="CENSORED").sum()),
                wins=len(wins),win_rate=float(len(wins)/len(r)) if len(r) else None,
                pf=float(wins.sum()/-loss.sum()) if len(loss) else None,
                expectancy=float(r.mean()) if len(r) else None,net_per_1usd=float(r.sum()),
                pessimistic_net=float(r.sum()-unknown))

def portfolio(d,key,delay):
    cash=equity=peak=10.;dd=0.;active=[];daily=Counter();pnl=Counter();entries=closed=unknown=0
    def settle(t):
        nonlocal cash,equity,peak,dd,closed,active
        due=sorted([a for a in active if a[0]<=t and a[2] is not None],key=lambda a:a[0])
        for end,m,r in due:
            cash+=1+r;equity+=r;closed+=1;pnl[(end+420)//1440]+=r
            peak=max(peak,equity);dd=max(dd,1-equity/peak)
        active=[a for a in active if not (a[0]<=t and a[2] is not None)]
    for x in d.dropna(subset=["trigger_time"]).sort_values(["trigger_time","mint"]).to_dict("records"):
        t=int(x["trigger_time"])+delay;settle(t);day=(t+420)//1440
        if x[key+"s"] in ("NO_TRIGGER","NO_ENTRY","INVALID_STOP") or len(active)>=4 or cash<2 or daily[day]>=6 or pnl[day]<=-5 or any(a[1]==x["mint"] for a in active):continue
        entries+=1;cash-=1;daily[day]+=1
        if pd.isna(x[key+"r"]):
            unknown+=1;active.append((10**12,x["mint"],None))
        else:active.append((int(x[key+"t"]),x["mint"],float(x[key+"r"])))
    settle(10**11)
    return dict(paper_entries=entries,paper_closed=closed,paper_unknown=unknown,paper_realized_net=equity-10,
                paper_realized_dd=dd,paper_worst_case_equity=equity-unknown,executable_trades=0)

def matrix(d):
    x=d[FEATS].astype(float)
    return np.concatenate([x.fillna(0).to_numpy(),x.isna().to_numpy(float)],axis=1)

def research(e):
    comparisons=[];selected=[];models=[]
    for cohort in ("V2","V3"):
        candidates=[]
        for entry in ENTRIES:
            g=e[(e.cohort==cohort)&(e.entry==entry)]
            train=g[g.split==0];val=g[g.split==1];test=g[g.split==2]
            # Model target is net-positive baseline TP50/SL10; fit known train outcomes only.
            ykey="tp50_sl10|0.05|0r";known=train[train[ykey].notna()]
            y=(known[ykey]>0).astype(int);model=None
            if len(known)>=40 and y.nunique()==2 and y.value_counts().min()>=8:
                model=DecisionTreeClassifier(max_depth=2,min_samples_leaf=12,random_state=42).fit(matrix(known),y)
                models.append(dict(cohort=cohort,entry=entry,n_train=len(known),tree=export_text(model,feature_names=FEATS+["missing_"+x for x in FEATS])))
            for q in ([0.,.5,.65,.8] if model is not None else [0.]):
                def choose(d):
                    if q==0 or d.empty:return d
                    d=d[d.trigger_time.notna()]
                    return d[model.predict_proba(matrix(d))[:,1]>=q] if len(d) else d
                v=choose(val)
                for policy in POLICIES:
                    key=f"{policy}|0.05|0";m=metrics(v,key)
                    comparisons.append(dict(cohort=cohort,entry=entry,policy=policy,threshold=q,split="validation",**m))
                    if m["closed"]>=20 and m["expectancy"] is not None and m["expectancy"]>0 and m["pf"] is not None and m["pf"]>=1.5 and m["pessimistic_net"]>0:
                        candidates.append((m["pessimistic_net"],m["closed"],entry,policy,q,model))
                    if q==0:
                        # Descriptive baseline holdout; never used to choose model.
                        comparisons.append(dict(cohort=cohort,entry=entry,policy=policy,threshold=q,split="holdout_baseline",**metrics(test,key),**portfolio(test,key,0)))
        if not candidates:selected.append(dict(cohort=cohort,status="NO_VALIDATION_WINNER"));continue
        score,n,entry,policy,q,model=max(candidates,key=lambda x:(x[0],x[1]))
        t=e[(e.cohort==cohort)&(e.entry==entry)&(e.split==2)]
        if q:
            t=t[t.trigger_time.notna()]
            if len(t):t=t[model.predict_proba(matrix(t))[:,1]>=q]
        for cost in COSTS:
            for delay in (0,2):
                key=f"{policy}|{cost}|{delay}"
                selected.append(dict(cohort=cohort,status="EXPLORATORY",entry=entry,policy=policy,threshold=q,cost=cost,delay=delay,validation_score=score,**metrics(t,key),**portfolio(t,key,delay)))
    return pd.DataFrame(comparisons),pd.DataFrame(selected),models

def main():
    OUT.mkdir(exist_ok=True)
    b,audit=load()
    if int(b.ts.max())>=BOUNDS[-1]:raise ValueError("archive differs from pinned split")
    f=feature_frame(b); e,counts=generate(b,f)
    audit.update(cohort_signals=counts,rows=len(e),bounds=BOUNDS,actual_executable_trades=0,
                 validation="NOT_VALIDATED",holdout="reused exploratory",costs=COSTS,
                 limitations="No actual quotes, wallet identity, safety gates, MTM DD or independent holdout; missing outcomes not losses; no fixed holding or age gate.")
    (OUT/"audit.json").write_text(json.dumps(audit,indent=2));print("AUDIT",json.dumps(audit),flush=True)
    e.to_csv(OUT/"events.csv",index=False)
    if e.empty:
        print("NO_SIGNALS",flush=True);return
    r,s,models=research(e)
    r.to_csv(OUT/"comparison.csv",index=False);s.to_csv(OUT/"selected.csv",index=False)
    (OUT/"models.json").write_text(json.dumps(models,indent=2))
    print("MODELS",len(models),flush=True)
    print("SELECTED",s.to_json(orient="records"),flush=True)
    z=r[(r.split=="holdout_baseline")&(r.policy=="tp50_sl10")]
    print("BASELINES",z.to_json(orient="records"),flush=True)

if __name__=="__main__":main()
