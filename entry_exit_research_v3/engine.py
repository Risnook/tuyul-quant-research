"""Cumulative V3: original V1/V2 rules + causal price action, offline only."""
from pathlib import Path
from itertools import product
import json
import numpy as np
import pandas as pd
from sklearn.tree import DecisionTreeClassifier, export_text
from universal_research.engine import aggregate
from entry_exit_research import engine as v1
from entry_exit_research_v2 import engine as v2
from entry_exit_research_v3 import paper_risk as risk

def robust(d,key,delay=0):
    m=v2.robust(d,key,delay)
    m.update(risk.portfolio(d,key,delay))
    return m

OUT=Path("entry_exit_v3_out")
FRAMES=(1,5,15,60)
PATTERNS=("ha_reversal","doji_breakout","engulfing","hammer","rsi_div","stoch_div","macd_div")
MODES=("alone","seller","smart","higher_low")
NEW_CONFIGS=list(product(FRAMES,PATTERNS,MODES))+[(k,"hammer","volume") for k in FRAMES]
POLICIES=tuple(v1.POLICIES)
COSTS=v1.COSTS
DELAYS=(0,2) # common to V1/V2/V3, V2's 1m stress remains in its original workflow
BOUNDS=v1.BOUNDS
EXTRA=["pa_"+p for p in PATTERNS]+["pa_rsi","pa_stoch","pa_macd","pa_body","pa_lower_wick"]
FEATURES=v1.FEATS+EXTRA

def bars(g,k):
    # input is a single contiguous raw 1m segment, in chronological order.
    d=pd.DataFrame({x:g[x] for x in ("ts","o","h","l","c")})
    d["bucket"]=d.ts//k*k
    a=d.groupby("bucket",sort=False).agg(o=("o","first"),h=("h","max"),l=("l","min"),c=("c","last"),
        n=("ts","size"),first=("ts","min"),last=("ts","max")).reset_index()
    a=a[(a.n==k)&(a["first"]==a.bucket)&(a["last"]==a.bucket+k-1)].copy()
    return a.reset_index(drop=True)

def patterns(a):
    n=len(a)
    o,h,l,c=(a[x].to_numpy(float) for x in ("o","h","l","c"))
    out={p:np.zeros(n,dtype=bool) for p in PATTERNS}
    ha_c=(o+h+l+c)/4
    ha_o=np.zeros(n)
    if n:ha_o[0]=(o[0]+c[0])/2
    for i in range(1,n):ha_o[i]=(ha_o[i-1]+ha_c[i-1])/2
    delta=pd.Series(c).diff()
    up=delta.clip(lower=0).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    down=-delta.clip(upper=0).ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    rsi=100*up/(up+down).replace(0,np.nan)
    # flat oscillator is unavailable, not a divergence.
    st=100*(rsi-rsi.rolling(14).min())/(rsi.rolling(14).max()-rsi.rolling(14).min()).replace(0,np.nan)
    st=st.rolling(3).mean()
    mac=pd.Series(c).ewm(span=12,adjust=False,min_periods=12).mean()-pd.Series(c).ewm(span=26,adjust=False,min_periods=26).mean()
    hist=mac-mac.ewm(span=9,adjust=False,min_periods=9).mean()
    osc={"rsi_div":rsi.to_numpy(),"stoch_div":st.to_numpy(),"macd_div":hist.to_numpy()}
    rng=h-l
    body=np.divide(abs(c-o),rng,out=np.full(n,np.nan),where=rng>0)
    lower=np.divide(np.minimum(o,c)-l,rng,out=np.full(n,np.nan),where=rng>0)
    upper=np.divide(h-np.maximum(o,c),rng,out=np.full(n,np.nan),where=rng>0)
    prior=None
    for i in range(n):
        if i>=2:out["ha_reversal"][i]=(ha_c[i]>ha_o[i] and ha_c[i-1]<ha_o[i-1] and ha_c[i-2]<ha_o[i-2])
        if i>=1:
            out["doji_breakout"][i]=body[i-1]<=.10 and c[i]>h[i-1] and c[i]>o[i]
            out["engulfing"][i]=c[i-1]<o[i-1] and c[i]>o[i] and o[i]<=c[i-1] and c[i]>=o[i-1]
        out["hammer"][i]=lower[i]>=.60 and upper[i]<=.20 and body[i]<=.35
        # 2 left + 2 right bars: pivot at i-2 is known ONLY at close i.
        if i>=4:
            j=i-2
            if l[j]<min(l[j-2],l[j-1],l[j+1],l[j+2]):
                if prior is not None and l[j]<l[prior]:
                    for name,x in osc.items():
                        out[name][i]=np.isfinite(x[j]) and np.isfinite(x[prior]) and x[j]>x[prior]
                prior=j
    extra={**{"pa_"+p:x.astype(float) for p,x in out.items()},
           "pa_rsi":rsi.to_numpy(),"pa_stoch":st.to_numpy(),
           "pa_macd":hist.to_numpy()/c,"pa_body":body,"pa_lower_wick":lower}
    return out,extra

def trigger(g,a,cut,k,p,mode,cache):
    a_b,flags,extra=cache[k]
    floor=g["structure_low"][a]
    if not np.isfinite(floor):return None
    # First close below original floor invalidates setup, regardless of timeframe.
    end_idx=len(g["ts"])
    bad=np.flatnonzero(g["c"][a:]<floor)
    if len(bad):end_idx=a+int(bad[0])
    end_ts=a_b.bucket.to_numpy()+k
    for z in np.flatnonzero(flags[p]):
        t=int(end_ts[z])
        if t<g["ts"][a]+1 or t>=cut:continue
        j=int(np.searchsorted(g["ts"],t-1))
        if j>=end_idx:break
        if j>=len(g["ts"]) or g["ts"][j]!=t-1:continue
        # Cross-indicator evidence from latest closed 1m bar; no future higher-timeframe bar.
        if mode=="seller" and not g["seller_exhaustion"][j]:continue
        if mode=="smart" and not g["smart_proxy"][j]:continue
        if mode=="higher_low" and not g["higher_low"][j]:continue
        if mode=="volume" and not (g["vr"][j]>=1 and g["imb"][j]>0):continue
        return j,{name:float(arr[z]) for name,arr in extra.items()}
    return None

def generate(b,f):
    rows=[];counts={};frame_coverage=[]
    for k in FRAMES:
        a=aggregate(b,k)
        depth=a.groupby("run",sort=False).cumcount()+1
        frame_coverage.append(dict(frame=k,complete_bars=len(a),mints=int(a.mint.nunique()),
            rsi_warmup_mints=int(a.loc[depth>=15,"mint"].nunique()),
            stoch_warmup_mints=int(a.loc[depth>=30,"mint"].nunique()),
            macd_warmup_mints=int(a.loc[depth>=34,"mint"].nunique())))
        del a
    s2,s3=v1.screen(f,b)
    for cohort,mask in (("V2",s2),("V3",s3)):
        seeds=b.loc[mask,["mint","seg","ts"]].copy()
        seeds["split"]=np.searchsorted(BOUNDS,seeds.ts+1,side="right")
        seeds=seeds[seeds.split<3].drop_duplicates(["mint","split"])
        counts[cohort]=len(seeds)
        groups={int(s):g.index.to_numpy() for s,g in b[b.seg.isin(set(seeds.seg))].groupby("seg",sort=False)}
        for idx,r in seeds.iterrows():
            ix=groups[int(r.seg)];a=int(np.searchsorted(ix,idx));s=int(r["split"]);cut=BOUNDS[s]
            g={k:b.loc[ix,k].to_numpy() for k in ("ts","o","h","l","c")}
            g.update({k:f.loc[ix,k].to_numpy() for k in f.columns})
            cache={}
            for k in FRAMES:
                ab=bars(g,k);flags,extra=patterns(ab);cache[k]=(ab,flags,extra)
            outcomes={}
            for k,p,mode in NEW_CONFIGS:
                t=trigger(g,a,cut,k,p,mode,cache)
                if t is None:continue
                j,extra=t
                if j not in outcomes:
                    vals={k:float(g[k][j]) for k in v1.FEATS}
                    for policy,cost,delay in product(POLICIES,COSTS,DELAYS):
                        key=f"{policy}|{cost}|{delay}"
                        state,exit_t,ret,_=v1.simulate(g,j,cut,policy,cost,delay)
                        vals.update({key+"s":state,key+"t":exit_t,key+"r":ret})
                    outcomes[j]=vals
                rows.append(dict(cohort=cohort,mint=r.mint,split=s,method=f"PA:{k}:{p}:{mode}",frame=k,
                    anchor=int(r.ts+1),trigger_time=int(g["ts"][j]+1),**outcomes[j],**extra))
    return pd.DataFrame(rows),counts,frame_coverage

def matrix(d):
    x=d.reindex(columns=FEATURES).astype(float)
    return np.concatenate([x.fillna(0).to_numpy(),x.isna().to_numpy(float)],axis=1)

def legacy_frames(b,f):
    old,_=v1.generate(b,f)
    old=old[old.trigger_time.notna()].copy()
    old["method"]="V1:"+old.entry;old["frame"]=1
    combo,_=v2.generate(b,f)
    combo["method"]=combo.config.map(lambda i:"V2:"+":".join(map(str,v2.CONFIGS[int(i)])))
    combo["frame"]=1
    # V2 evaluates eight policies; missing V1-only policies are not evaluated for V2 configs.
    return old,combo

def eligible_policies(method):
    return v2.POLICIES if method.startswith("V2:") else POLICIES

def research(e):
    train_log=[];validation=[];hold=[];models=[];selected=[];coverage=[]
    for cohort in ("V2","V3"):
        sub=e[e.cohort==cohort]
        methods=sorted(sub.method.unique())
        tr=sub[sub.split==0];va=sub[sub.split==1];te=sub[sub.split==2]
        shortlist=[]
        for method in methods:
            t=tr[tr.method==method]
            for p in eligible_policies(method):
                key=f"{p}|0.05|0"
                sc,m=v2.score(t,key)
                train_log.append(dict(cohort=cohort,method=method,policy=p,score=sc,**m))
                if m["closed"]>=20:shortlist.append((sc,m["closed"],method,p))
        shortlist.sort(reverse=True)
        # Limit multiple testing: top 12 train choices, max 3 per exact method.
        chosen=[];per={}
        for x in shortlist:
            method=x[2]
            if per.get(method,0)>=3:continue
            chosen.append(x);per[method]=per.get(method,0)+1
            if len(chosen)>=12:break
        winners=[]
        for sc,n,method,p in chosen:
            key=f"{p}|0.05|0"
            t=tr[tr.method==method];v=va[va.method==method]
            known=t[t[key+"r"].notna()];y=(known[key+"r"]>0).astype(int)
            variants=[(0.,None)]
            if len(known)>=40 and y.nunique()==2 and y.value_counts().min()>=10:
                mdl=DecisionTreeClassifier(max_depth=2,min_samples_leaf=12,random_state=42).fit(matrix(known),y)
                models.append(dict(cohort=cohort,method=method,policy=p,n_train=len(known),
                    tree=export_text(mdl,feature_names=FEATURES+["missing_"+x for x in FEATURES])))
                variants.extend((q,mdl) for q in (.5,.65,.8))
            for q,mdl in variants:
                d=v if mdl is None or v.empty else v[mdl.predict_proba(matrix(v))[:,1]>=q]
                m=robust(d,key);score=m["pessimistic_net"]-(m["net_per_1usd"]-m["net_without_top_win"])
                passed=v2.passes(m) and score>0 and m["paper_realized_dd"]<=.10 and m["paper_worst_case_equity"]>=risk.CAPITAL*.90
                validation.append(dict(cohort=cohort,method=method,policy=p,threshold=q,score=score,passed=passed,**m))
                if passed:winners.append((score,m["closed"],method,p,q,mdl))
        # All fixed TP50/SL10 baselines, including zeros, are descriptive only.
        fixed=["V1:"+x for x in v1.ENTRIES]+["V2:"+":".join(map(str,x)) for x in v2.CONFIGS]+[f"PA:{k}:{p}:{mode}" for k,p,mode in NEW_CONFIGS]
        def evaluate(method,p,q,mdl,label,stress):
            t=te[te.method==method]
            if mdl is not None and len(t):t=t[mdl.predict_proba(matrix(t))[:,1]>=q]
            for cost,delay in stress:
                key=f"{p}|{cost}|{delay}"
                hold.append(dict(cohort=cohort,method=method,policy=p,threshold=q,label=label,cost=cost,delay=delay,**robust(t,key,delay)))
        for method in fixed:evaluate(method,"tp50_sl10",0,None,"FIXED_BASELINE",[(.05,0)])
        # Prespecified stress for all standalone patterns and seller combinations, plus original baseline.
        for method in ["V1:seller_exhaustion"]+[f"PA:{k}:{p}:{m}" for k,p,m in NEW_CONFIGS if m in ("alone","seller")]:
            evaluate(method,"tp50_sl10",0,None,"FIXED_STRESS",list(product(COSTS,DELAYS)))
        if winners:
            _,_,method,p,q,mdl=max(winners,key=lambda x:(x[0],x[1]))
            evaluate(method,p,q,mdl,"VALIDATION_SELECTED",list(product(COSTS,DELAYS)))
            selected.append(dict(cohort=cohort,status="EXPLORATORY",method=method,policy=p,threshold=q))
        else:selected.append(dict(cohort=cohort,status="NO_VALIDATION_WINNER"))
        for k in FRAMES:
            for p in PATTERNS:
                method=f"PA:{k}:{p}:alone"
                z=sub[sub.method==method]
                coverage.append(dict(cohort=cohort,frame=k,pattern=p,train=int((z.split==0).sum()),validation=int((z.split==1).sum()),holdout=int((z.split==2).sum())))
    return pd.DataFrame(train_log),pd.DataFrame(validation),pd.DataFrame(hold),models,selected,pd.DataFrame(coverage)

def main():
    OUT.mkdir(exist_ok=True)
    b,audit=v1.load()
    if int(b.ts.max())>=BOUNDS[-1]:raise ValueError("archive differs from pinned split")
    f=v1.feature_frame(b)
    pa,counts,coverage=generate(b,f)
    old,combo=legacy_frames(b,f)
    # Keep common outcome columns and all original features; no policy data fabricated.
    e=pd.concat([old,combo,pa],ignore_index=True,sort=False)
    audit.update(paper_risk=risk.settings(),cohort_signals=counts,price_action_configs=len(NEW_CONFIGS),v1_methods=len(v1.ENTRIES),
        v2_configs=len(v2.CONFIGS),rows=len(e),price_action_rows=len(pa),bounds=BOUNDS,
        actual_executable_trades=0,validation="NOT_VALIDATED",holdout="reused exploratory",
        limitations="Historical smart proxy, no actual quotes, safety checks, independent holdout or MTM DD; no fixed age/holding. Outcomes unknown separate.")
    (OUT/"audit.json").write_text(json.dumps(audit,indent=2));print("AUDIT",json.dumps(audit),flush=True)
    pd.DataFrame(coverage).to_csv(OUT/"frame_coverage.csv",index=False);print("FRAME_COVERAGE",json.dumps(coverage),flush=True)
    tr,v,h,models,selected,c=research(e)
    tr.to_csv(OUT/"train.csv",index=False);v.to_csv(OUT/"validation.csv",index=False)
    h.to_csv(OUT/"holdout.csv",index=False);c.to_csv(OUT/"pattern_coverage.csv",index=False)
    (OUT/"models.json").write_text(json.dumps(models,indent=2));(OUT/"selected.json").write_text(json.dumps(selected,indent=2))
    print("MODELS",len(models),flush=True);print("SELECTION",json.dumps(selected),flush=True)
    print("PATTERN_COVERAGE",c.to_json(orient="records"),flush=True)
    z=h[(h.cohort=="V3")&(h.label=="FIXED_BASELINE")&h.method.str.startswith("PA:")]
    # Descriptive result by pattern/frame, fixed rules only; not a chosen strategy.
    print("PA_BASELINES",z[z.method.str.endswith(":alone")].to_json(orient="records"),flush=True)
    print("PA_COMBO_TOP",z[(z.closed>=5)&~z.method.str.endswith(":alone")].sort_values("pessimistic_net",ascending=False).head(8).to_json(orient="records"),flush=True)
    print("SELECTED_STRESS",h[h.label=="VALIDATION_SELECTED"].to_json(orient="records"),flush=True)
    if len(v):print("VALIDATION_TOP",v.sort_values("score",ascending=False).head(5).to_json(orient="records"),flush=True)

if __name__=="__main__":main()
