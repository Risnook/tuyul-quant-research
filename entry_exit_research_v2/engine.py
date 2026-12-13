"""TUYUL V2: isolated offline research, no orders, no age/holding limits."""
from pathlib import Path
from itertools import product
from collections import Counter
import json
import numpy as np
import pandas as pd
from sklearn.tree import DecisionTreeClassifier, export_text
from entry_exit_research.engine import (load, feature_frame, screen, simulate, metrics,
    portfolio, matrix, BOUNDS, FEATS, COSTS)

OUT=Path("entry_exit_v2_out")
FAMILIES=("seller","seller_hl","seller_smart","hl_smart","all_three")
POLICIES=("tp30_sl10","tp50_sl10","tp100_sl10","tp50_structure_atr","tp100_structure_atr","trail20_10","trail50_20","flow_exit")
# Fixed before run. Small grid, no holdout-dependent additions.
CONFIGS=[(family,sell,smart,window) for family in FAMILIES
         for sell in ((.60,.75,.90) if "seller" in family or family=="all_three" else (.75,))
         for smart in ((.10,.20,.30) if "smart" in family or family=="all_three" else (.20,))
         for window in (1,3)]
DELAYS=(0,1,2)
PRIMARY="0.05|0"

def trigger(g,a,cfg,cut):
    family,sell,smart,window=cfg
    floor=g["structure_low"][a]
    if not np.isfinite(floor):return None
    needed={"seller":("seller",),"seller_hl":("seller","hl"),
            "seller_smart":("seller","smart"),"hl_smart":("hl","smart"),
            "all_three":("seller","hl","smart")}[family]
    latest={}
    for j in range(a,len(g["ts"])):
        if g["ts"][j]+1>=cut or g["c"][j]<floor:break
        rising=j>0 and g["c"][j]>g["c"][j-1]
        positive=np.isfinite(g["imb"][j]) and g["imb"][j]>0
        if positive and rising and g["sellratio"][j]<sell:latest["seller"]=j
        if g["higher_low"][j]:latest["hl"]=j
        if positive and rising and g["smart"][j]>=smart:latest["smart"]=j
        # Confirmation evidence may span up to three closed bars; no maximum holding.
        if rising and positive and all(k in latest and j-latest[k]<window for k in needed):
            return j
    return None

def generate(b,f):
    rows=[];counts={}
    v2,v3=screen(f,b)
    for cohort,mask in (("V2",v2),("V3",v3)):
        seeds=b.loc[mask,["mint","seg","ts"]].copy()
        seeds["split"]=np.searchsorted(BOUNDS,seeds.ts+1,side="right")
        seeds=seeds[seeds.split<3].drop_duplicates(["mint","split"])
        counts[cohort]=int(len(seeds))
        groups={int(s):g.index.to_numpy() for s,g in b[b.seg.isin(set(seeds.seg))].groupby("seg",sort=False)}
        for idx,r in seeds.iterrows():
            ix=groups[int(r.seg)];a=int(np.searchsorted(ix,idx));s=int(r["split"]);cut=BOUNDS[s]
            g={k:b.loc[ix,k].to_numpy() for k in ("ts","o","h","l","c")}
            g.update({k:f.loc[ix,k].to_numpy() for k in f.columns})
            # Reuse identical causal trigger outcomes across parameter variants.
            cache={}
            for i,cfg in enumerate(CONFIGS):
                j=trigger(g,a,cfg,cut)
                if j is None:continue
                if j not in cache:
                    vals={k:float(g[k][j]) for k in FEATS}
                    for p,cost,delay in product(POLICIES,COSTS,DELAYS):
                        key=f"{p}|{cost}|{delay}"
                        state,t,ret,partial=simulate(g,j,cut,p,cost,delay)
                        vals.update({key+"s":state,key+"t":t,key+"r":ret})
                    cache[j]=vals
                rows.append(dict(cohort=cohort,mint=r.mint,split=s,config=i,
                                 anchor=int(r.ts+1),trigger_time=int(g["ts"][j]+1),**cache[j]))
    return pd.DataFrame(rows),counts

def robust(d,key,delay=0):
    m=metrics(d,key);r=d[key+"r"].dropna().astype(float)
    largest=max(0.,float(r.max())) if len(r) else 0.
    wins=r[r>0];loss=r[r<0]
    without=float(r.sum()-largest)
    pf_without=float((wins.sum()-largest)/-loss.sum()) if len(loss) else None
    # Cluster-aware bootstrap by mint, deterministic, descriptive not independent evidence.
    known=d[d[key+"r"].notna()]
    cluster=known.groupby("mint")[key+"r"].agg(["sum","count"])
    ci=[None,None]
    if len(cluster)>=5:
        rng=np.random.default_rng(42)
        draws=rng.integers(0,len(cluster),size=(500,len(cluster)))
        a=cluster["sum"].to_numpy()[draws].sum(axis=1)
        n=cluster["count"].to_numpy()[draws].sum(axis=1)
        ci=[float(x) for x in np.quantile(a/n,[.025,.975])]
    return dict(**m,net_without_top_win=without,pf_without_top_win=pf_without,
                winner_concentration=float(largest/wins.sum()) if len(wins) else None,
                bootstrap_expectancy_lo=ci[0],bootstrap_expectancy_hi=ci[1],
                **portfolio(d,key,delay))

def passes(m):
    return (m["closed"]>=20 and m["pf"] is not None and m["pf"]>=1.5
            and m["expectancy"] is not None and m["expectancy"]>0
            and m["pessimistic_net"]>0)

def score(d,key):
    m=metrics(d,key)
    r=d[key+"r"].dropna()
    largest=max(0.,float(r.max())) if len(r) else 0.
    return m["pessimistic_net"]-largest,m

def research(e,counts):
    train_rows=[];val_rows=[];hold=[];models=[];summary=[]
    # Select top eight rule configurations per cohort on train only, then
    # train shallow trees within these fixed candidates; validation picks final.
    for cohort in ("V2","V3"):
        sub=e[e.cohort==cohort]
        train=sub[sub.split==0];val=sub[sub.split==1];test=sub[sub.split==2]
        choices=[]
        for i,cfg in enumerate(CONFIGS):
            tr=train[train.config==i]
            for p in POLICIES:
                key=f"{p}|{PRIMARY}";sc,m=score(tr,key)
                train_rows.append(dict(cohort=cohort,config=i,policy=p,score=sc,**m))
                if m["closed"]>=20:choices.append((sc,m["closed"],i,p))
        choices.sort(reverse=True)
        candidates=[]
        for rank,(_,_,i,p) in enumerate(choices[:8]):
            tr=train[train.config==i];v=val[val.config==i];key=f"{p}|{PRIMARY}"
            known=tr[tr[key+"r"].notna()];y=(known[key+"r"]>0).astype(int)
            variants=[(0.,None)]
            if len(known)>=40 and y.nunique()==2 and y.value_counts().min()>=10:
                model=DecisionTreeClassifier(max_depth=2,min_samples_leaf=12,random_state=42).fit(matrix(known),y)
                models.append(dict(cohort=cohort,config=i,policy=p,n_train=len(known),
                    tree=export_text(model,feature_names=FEATS+["missing_"+x for x in FEATS])))
                variants.extend((q,model) for q in (.5,.65,.8))
            for q,model in variants:
                d=v if model is None or v.empty else v[model.predict_proba(matrix(v))[:,1]>=q]
                m=robust(d,key)
                # Unknowns penalized at full principal for selection only.
                sc=m["pessimistic_net"]-max(0.,m["net_per_1usd"]-m["net_without_top_win"])
                ok=passes(m) and sc>0 and m["paper_realized_dd"]<=.10 and m["paper_worst_case_equity"]>=9.
                val_rows.append(dict(cohort=cohort,config=i,policy=p,threshold=q,train_rank=rank+1,
                                     score=sc,passed=ok,**m))
                if ok:candidates.append((sc,m["closed"],i,p,q,model))
        # Prespecified rule comparison; not a fallback winner if validation fails.
        fixed=[("seller",.75,.20,1),("seller_hl",.75,.20,3),
               ("seller_smart",.75,.20,3),("hl_smart",.75,.20,3),("all_three",.75,.20,3)]
        def evaluate(i,p,q,model,label):
            d=test[test.config==i]
            if model is not None and len(d):d=d[model.predict_proba(matrix(d))[:,1]>=q]
            family,sell,smart,window=CONFIGS[i]
            for cost,delay in product(COSTS,DELAYS):
                key=f"{p}|{cost}|{delay}"
                m=robust(d,key,delay)
                hold.append(dict(cohort=cohort,label=label,config=i,family=family,sell=sell,smart=smart,
                                 window=window,policy=p,threshold=q,cost=cost,delay=delay,**m))
        for cfg in fixed:evaluate(CONFIGS.index(cfg),"tp50_sl10",0.,None,"FIXED_BASELINE")
        if candidates:
            _,_,i,p,q,model=max(candidates,key=lambda x:(x[0],x[1]))
            evaluate(i,p,q,model,"VALIDATION_SELECTED")
            summary.append(dict(cohort=cohort,status="EXPLORATORY",config=i,policy=p,threshold=q))
        else:summary.append(dict(cohort=cohort,status="NO_VALIDATION_WINNER"))
    return pd.DataFrame(train_rows),pd.DataFrame(val_rows),pd.DataFrame(hold),models,summary

def main():
    OUT.mkdir(exist_ok=True)
    b,audit=load()
    if int(b.ts.max())>=BOUNDS[-1]:raise ValueError("archive differs from pinned split")
    f=feature_frame(b);e,counts=generate(b,f)
    audit.update(cohort_signals=counts,configs=len(CONFIGS),policies=len(POLICIES),trigger_rows=len(e),
        bounds=BOUNDS,executable_trades=0,validation="NOT_VALIDATED",holdout="reused exploratory",
        limitations="Historical smart-skill proxy only; no quote or independent-wallet validation; realized DD not MTM; no age/holding constraint; no real execution")
    (OUT/"audit.json").write_text(json.dumps(audit,indent=2));print("AUDIT",json.dumps(audit),flush=True)
    if e.empty:print("NO_TRIGGERS",flush=True);return
    # Long enough to audit every variant; compact parquet rather than repeated CSV.
    e.to_parquet(OUT/"trigger_outcomes.parquet",index=False)
    pd.DataFrame(CONFIGS,columns=["family","sell","smart","window"]).to_csv(OUT/"configs.csv",index_label="config")
    tr,v,h,models,summary=research(e,counts)
    tr.to_csv(OUT/"train.csv",index=False);v.to_csv(OUT/"validation.csv",index=False);h.to_csv(OUT/"holdout_stress.csv",index=False)
    (OUT/"models.json").write_text(json.dumps(models,indent=2));(OUT/"summary.json").write_text(json.dumps(summary,indent=2))
    print("MODELS",len(models),flush=True);print("SELECTION",json.dumps(summary),flush=True)
    z=h[(h.cost==.05)&(h.delay==0)]
    print("HOLDOUT_BASE",z.to_json(orient="records"),flush=True)
    print("SELECTED_STRESS",h[h.label=="VALIDATION_SELECTED"].to_json(orient="records"),flush=True)
    if len(v):print("VALIDATION_TOP",v.sort_values("score",ascending=False).head(4).to_json(orient="records"),flush=True)

if __name__=="__main__":main()
