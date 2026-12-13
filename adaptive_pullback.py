"""Offline event-driven pullback study. No age filter or time exit.
Missing data is UNKNOWN, not a realized loss. Research-only, no orders."""
import heapq
import json
from pathlib import Path
import numpy as np
import pandas as pd
from dataset import prepare
from signals import indicators

SIZE=4.
CAPITAL=200.
COST=.05

def signals(b,f):
    d=f.depth
    v=f.volume
    buy=f.buyshare
    flow=f.netflow
    vol=v.between(100,1000,inclusive='left')
    core=d.between(.30,.60)&vol
    neg=flow<0
    weak=neg&(f.imbalance>=-.10)
    return {
        'pullback_all':(d>=.15)&(v>0),
        'shallow_volume':d.between(.15,.30,inclusive='left')&vol,
        'depth_volume':core,
        'depth_volume_buy':core&(buy>=.70),
        'orderflow':core&(buy>=.70)&neg,
        'orderflow_light':core&(buy>=.70)&weak,
        'orderflow_relaxed':core&(buy>=.65)&neg,
        'orderflow_shallow':d.between(.15,.30,inclusive='left')&vol&(buy>=.70)&neg,
        'contraction':core&(buy>=.70)&neg&(f.volratio<1),
        'low_atr':core&(buy>=.70)&neg&(f.atr<.10),
        'reserve':core&(buy>=.70)&neg&(f.reserve_sol>=100),
    }

def entry_indices(b,mask):
    # A new signal when condition turns true. No age restriction or fixed cooldown.
    mask=mask.fillna(False).to_numpy(bool)
    seg=b.seg.to_numpy()
    prev=np.r_[False,mask[:-1]] & np.r_[False,seg[1:]==seg[:-1]]
    s=np.flatnonzero(mask&~prev)
    i=s+1
    valid=i<len(b)
    s,i=s[valid],i[valid]
    return i[seg[i]==seg[s]]

def replay(b,idx,start,end,tp,sl,trail,activation,cost=COST):
    # entry and all prices use SOL units; constant SOL/USD is an approximation.
    ts,seg,o,h,l,c=[b[x].to_numpy() for x in ['ts','seg','o','h','l','c']]
    mint=b.mint.to_numpy()
    segend=np.r_[np.flatnonzero(seg[1:]!=seg[:-1]),len(seg)-1]
    idx=idx[(ts[idx]>start)&(ts[idx]<end)]
    last=segend[seg[idx]]
    base=o[idx]
    n=len(idx)
    gross=np.ones(n)
    dur=np.zeros(n,dtype=int)
    reason=np.full(n,'unknown',dtype='U16')
    peak=np.ones(n)
    live=np.arange(n)
    t=0
    while len(live):
        k=idx[live]+t
        ok=k<=last[live]
        live,k=live[ok],k[ok]
        if not len(live):break
        ok=ts[k]<end
        live,k=live[ok],k[ok]
        if not len(live):break
        floor=np.full(len(live),1-sl if sl else 0.)
        if trail:
            floor=np.maximum(floor,np.where(peak[live]>=1+activation,peak[live]*(1-trail),0.))
        stop=(floor>0)&(l[k]/base[live]<=floor)
        target=(tp>0)&(h[k]/base[live]>=1+tp)
        # Both in same candle: stop wins; gaps through stop use open.
        gross[live]=np.where(stop,np.minimum(floor,o[k]/base[live]),
                         np.where(target,1+tp,c[k]/base[live]))
        dur[live]=t+1
        reason[live]=np.where(stop,'stop',np.where(target,'tp','unknown'))
        peak[live]=np.maximum(peak[live],h[k]/base[live])
        live=live[~(stop|target)]
        t+=1
    df=pd.DataFrame(dict(idx=idx,mint=mint[idx],entry=ts[idx],last_obs=ts[idx]+dur,
        reason=reason,gross=gross,duration=dur))
    df['exit']=np.where(df.reason=='unknown',end,df.last_obs)
    df['net']=np.where(df.reason=='unknown',np.nan,df.gross-1-cost)
    df['mark']=df.gross-1-cost
    return df.sort_values(['entry','mint']).reset_index(drop=True)

def portfolio(b,tr,end,cost=COST):
    cash=CAPITAL
    active=[]
    held=set()
    take=[]
    for i,r in enumerate(tr.itertuples(index=False)):
        while active and active[0][0]<=r.entry:
            _,_,m,proceeds=heapq.heappop(active)
            cash+=proceeds
            held.remove(m)
        if r.mint in held or cash+1e-9<SIZE*(1+cost):continue
        cash-=SIZE*(1+cost)
        held.add(r.mint)
        # Unknown positions lock the capital until study boundary.
        proceeds=0. if r.reason=='unknown' else SIZE*r.gross
        heapq.heappush(active,(r.exit,i,r.mint,proceeds))
        take.append(i)
    j=tr.iloc[take].copy()
    known=j.net.notna()
    pnl=j.loc[known,'net']*SIZE
    pos=pnl[pnl>0]
    loss=-pnl[pnl<0].sum()
    unknown=int((~known).sum())
    realised=float(pnl.sum())
    stress=realised-unknown*SIZE*(1+cost)
    # Last observed close is a stale mark, not a realised sale.
    mark=float(j.mark.sum()*SIZE)
    # Minute-close marked equity: unknown positions retain last observed mark.
    # No claim of executable drawdown when a position has missing price.
    dd=0.
    if len(j):
        begin=int(j.entry.min())
        diff=np.zeros(end-begin+1)
        close=b.c.to_numpy();op=b.o.to_numpy()
        for r in j.itertuples(index=False):
            start=int(r.entry-begin)
            marks=close[r.idx:r.idx+r.duration]/op[r.idx]-1-cost
            marks=marks.copy()
            if r.reason!='unknown':marks[-1]=r.net
            diff[start+1:start+1+len(marks)]+=SIZE*np.diff(np.r_[0.,marks])
        eq=CAPITAL+np.cumsum(diff)
        dd=float((1-eq/np.maximum.accumulate(eq)).max()*100)
    return dict(n=len(j),closed=int(known.sum()),unknown=unknown,unique=j.mint.nunique(),
        wins=int((pnl>0).sum()),win_pct=float((pnl>0).mean()*100) if len(pnl) else None,
        PF=float(pos.sum()/loss) if loss else None,
        realised=realised,marked=mark,stress=stress,
        expectancy_closed=float(pnl.mean()) if len(pnl) else None,
        dd_marked=dd,without_best=realised-float(pos.max()) if len(pos) else realised,
        executable=0),j

def main():
    b,audit=prepare()
    # A 15-minute feature window requires historical bars, not token age.
    b=b[b.groupby('seg').ts.transform('size')>=15].reset_index(drop=True)
    b.seg=pd.factorize(b.seg,sort=False)[0]
    f,_,_=indicators(b)
    masks=signals(b,f)
    del f
    entries={name:entry_indices(b,mask) for name,mask in masks.items()}
    active=np.sort(b.ts.unique())
    # Same historical boundaries as previous report, already seen: exploratory.
    bounds=[29822578,29831467,29832249,29833031]
    exits=[(tp,sl,0.,0.) for tp in (.50,1.,2.,3.) for sl in (0.,.10,.25,.40)]
    exits += [(0.,sl,trail,act) for sl in (0.,.25) for trail,act in ((.20,.50),(.30,1.))]
    results=[]
    def evaluate(name,rule,stage,cost=COST):
        start,end=bounds[stage:stage+2]
        tr=replay(b,entries[name],start,end,*rule,cost=cost)
        m,j=portfolio(b,tr,end,cost)
        return dict(strategy=name,tp=rule[0],sl=rule[1],trail=rule[2],activation=rule[3],
                    stage=['train','validation','holdout'][stage],cost=cost,
                    raw_signals=len(tr),**m),j
    def score(m):
        # Ranking is a separate worst-case stress, not reported as actual loss.
        # Penalise small samples and missing realised outcomes.
        return m['stress']/max(1,m['n'])/SIZE-.15/np.sqrt(max(1,m['unique']))-.5*(m['closed']<10)
    winners=[]
    for name in entries:
        ranked=[]
        for rule in exits:
            t,_=evaluate(name,rule,0)
            v,_=evaluate(name,rule,1)
            results.extend([t,v])
            ranked.append((min(score(t),score(v)),rule))
        ranked.sort(reverse=True)
        selection,rule=ranked[0]
        winners.append((selection,name,rule))
        print('locked',name,rule,selection,flush=True)
    winners.sort(reverse=True)
    holdout=[];journals=[];sensitivity=[]
    for selection,name,rule in winners:
        m,j=evaluate(name,rule,2)
        holdout.append(dict(selection_score=selection,**m))
        j['strategy']=name
        j['tp']=rule[0];j['sl']=rule[1];j['trail']=rule[2];j['activation']=rule[3]
        journals.append(j)
        for cost in (.02,.05,.10):
            s,_=evaluate(name,rule,2,cost)
            sensitivity.append(s)
    pd.DataFrame(results).to_csv('out/adaptive_grid.csv',index=False)
    pd.DataFrame(holdout).to_csv('out/adaptive_holdout.csv',index=False)
    pd.concat(journals).to_csv('out/adaptive_journal.csv',index=False)
    pd.DataFrame(sensitivity).to_csv('out/adaptive_sensitivity.csv',index=False)
    Path('out/adaptive_notes.json').write_text(json.dumps({
        'status':'EXPLORATORY_NOT_VALIDATED','age_filter':False,'fixed_holding':False,
        'exit':'price triggers only','unknown':'no sale; capital locked, separate stress and stale mark',
        'same_bar':'stop first','signal':'rising edge, next contiguous open, one position per mint',
        'bounds':bounds,'capital':CAPITAL,'size':SIZE,'cost':COST,
        'execution_verified':0,'prior_holdout_seen':True,'quote_available':False
    },indent=2))
    print(pd.DataFrame(holdout).to_string(index=False),flush=True)

if __name__=='__main__':
    main()
