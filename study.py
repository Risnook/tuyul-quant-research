import json
from pathlib import Path
import numpy as np
import pandas as pd
from replay import Tape,EXITS,SIZES
from signals import indicators,sample
from event_study import event_study
from reporting import render

def evaluate(tape,signals,start,end,cfg,cost=.05,fail=0.,detail=False):
    name,lag,rule,size=cfg
    s=signals[name]
    # Signal t, entry at open t+lag, last permissible close no later than end.
    s=s[(tape.ts[s]>=start)&(tape.ts[s]+lag+EXITS[rule][0]<=end)]
    idx=tape.enter(s,lag)
    tr=tape.replay(idx,rule,cost=cost,fail=fail)
    m,j,curve=tape.portfolio(tr,size,True)
    row=dict(strategy=name,lag=lag,rule=rule,size=size,signals=len(s),no_open=len(s)-len(idx),**m)
    if not detail:return row
    j['signal']=j.entry-lag
    j['entry_utc']=pd.to_datetime(j.entry,unit='m',utc=True)
    j['exit_utc']=pd.to_datetime(j.exit,unit='m',utc=True)
    j['position']=size
    j['strategy']=name
    j['rule']=rule
    j['lag']=lag
    j['executable']=False
    return row,j,curve

def score(m):
    # Prefer ample independent coverage and stability without three largest winners.
    return (m['ex3']/max(1,m['n'])/m['size']-.005*m['dd_pct']
            -.15/np.sqrt(max(1,m['unique']))-(m['unique']<30)*2) if m['n'] else -1000.

def run(b,audit):
    # Five chronological blocks by observed market minutes. No splits by token rows.
    active=np.sort(b.ts.unique())
    bounds=[int(x[0]) for x in np.array_split(active,5)]+[int(active[-1]+1)]
    print('Time boundaries',bounds)
    path=Path('out')
    seen=set(b.mint[b.ts<bounds[4]])
    # Segments shorter than 15 cannot generate any strategy signal.
    b=b[b.groupby('seg').ts.transform('size')>=15].reset_index(drop=True)
    b.seg=pd.factorize(b.seg,sort=False)[0]
    tape=Tape(b)
    features,rules,filters=indicators(b)
    signals={k:sample(b,v) for k,v in rules.items()}
    print('Candidate counts',{k:len(v) for k,v in signals.items()})
    # Design a data-driven variant exclusively from the first 2 blocks.
    scores=[]
    for col in ('buyshare','volratio','netflow','ema','rsi','stoch','macd','vwap','atr','reserve_sol','duration','depth'):
        key='test'
        mask=rules['All pullbacks']&filters[col]
        cand=sample(b,mask)
        row=evaluate(tape,{key:cand},bounds[0],bounds[2],(key,1,'time15',4))
        scores.append(dict(filter=col,score=score(row),**row))
    design=pd.DataFrame(scores).sort_values('score',ascending=False)
    design.to_csv(path/'design.csv',index=False)
    pair=design['filter'].tolist()[:2]
    signals['Hybrid train']=sample(b,rules['All pullbacks']&filters[pair[0]]&filters[pair[1]])
    print('Train-only hybrid',pair)
    grid=[(name,lag,rule,size) for name in signals for lag in (1,3) for rule in EXITS for size in SIZES]
    grid_rows=[]
    def scan(stage,start,end,models):
        rows=[]
        for cfg in models:
            m=evaluate(tape,signals,start,end,cfg)
            m.update(stage=stage,score=score(m))
            rows.append(m)
        grid_rows.extend(rows)
        return {k:r for k,r in zip(models,rows)}
    walk=[]
    fixed=[cfg for cfg in grid if cfg[-1]==4]
    for fold in (2,3):
        train=scan('fit'+str(fold),bounds[0],bounds[fold],fixed)
        best=max(fixed,key=lambda x:score(train[x]))
        row=evaluate(tape,signals,bounds[fold],bounds[fold+1],best)
        walk.append(dict(fold=fold,start=bounds[fold],end=bounds[fold+1],**row))
    tr=scan('train',bounds[0],bounds[3],grid)
    va=scan('validation',bounds[3],bounds[4],grid)
    def quality(cfg):
        return min(score(tr[cfg]),score(va[cfg]))
    locked=[max((x for x in fixed if x[0]==k),key=quality) for k in signals]
    locked.sort(key=quality,reverse=True)
    # Keep original V2 exit available as an explicit extra benchmark.
    benchmark=('Pullback V2',1,'time15',4)
    Path('out/lock.json').write_text(json.dumps(dict(bounds=bounds,hybrid=pair,locked=locked),indent=2))
    pd.DataFrame(grid_rows).to_csv(path/'grid.csv',index=False)
    print('Frozen by train/validation',locked[0])
    test=[]
    journals=[]
    curves=[]
    stress=[]
    for rank,cfg in enumerate(locked,1):
        m,j,c=evaluate(tape,signals,*bounds[-2:],cfg,detail=True)
        if rank==1:walk.append(dict(fold=4,start=bounds[4],end=bounds[5],**m))
        test.append(dict(rank=rank,train_net=tr[cfg]['net'],val_net=va[cfg]['net'],
                    train_n=tr[cfg]['n'],val_n=va[cfg]['n'],selection_score=quality(cfg),**m))
        j['seen_before_holdout']=j.mint.isin(seen)
        journals.append(j)
        c['strategy']=cfg[0]
        if m['n']:curves.append(c)
        for size in SIZES:
            for cost,fail in [(.05,0),(.02,0),(.10,0),(.10,.05),(.15,.10)]:
                st=evaluate(tape,signals,*bounds[-2:],(*cfg[:3],size),cost,fail)
                stress.append(dict(cost=cost,fail=fail,**st))
    ranking=pd.DataFrame(test)
    ranking.to_csv(path/'ranking.csv',index=False)
    pd.concat(journals).to_csv(path/'journal.csv',index=False)
    curves=pd.concat(curves) if curves else pd.DataFrame(columns=['strategy','ts','equity'])
    curves['utc']=pd.to_datetime(curves.ts,unit='m',utc=True)
    curves.to_csv(path/'equity.csv',index=False)
    pd.DataFrame(stress).to_csv(path/'sensitivity.csv',index=False)
    pd.DataFrame(walk).to_csv(path/'walk_forward.csv',index=False)
    m,j,_=evaluate(tape,signals,bounds[0],bounds[-1],benchmark,detail=True)
    j.to_csv(path/'benchmark.csv',index=False)
    print('V2',m)
    examples=event_study(tape,signals['All pullbacks'],features,filters,bounds,bounds[3])
    render(tape,examples,curves,ranking,m,audit,bounds,pair)
