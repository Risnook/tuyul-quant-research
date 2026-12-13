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
    rebound=(b.c>b.o)&(b.c>b.c.shift())&(b.seg==b.seg.shift())
    base=(d>=.15)&(v>0)
    return {
        'reclaim':core&weak&rebound,
        'rebound_light':base&vol&weak&rebound&(buy>=.60),
        'contract_rebound':base&vol&(f.volratio<1)&rebound&(buy>=.6),
        'liquid_rebound':base&(f.reserve_sol>=100)&(f.atr<.10)&rebound&(flow>0),
        'shallow_flow':base&(d<.30)&(buy>=.60)&(flow>0)&(f.volratio<1),
        'stoch_reclaim':base&(f.stoch<20)&(flow>0)&rebound,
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

def crossings(b,mask):
    # A new signal when condition turns true. No age restriction or fixed cooldown.
    mask=mask.fillna(False).to_numpy(bool)
    seg=b.seg.to_numpy()
    prev=np.r_[False,mask[:-1]] & np.r_[False,seg[1:]==seg[:-1]]
    s=np.flatnonzero(mask&~prev)
    return s

def entry_indices(b,mask,lag=1):
    if lag<1:raise ValueError("positive lag required")
    seg=b.seg.to_numpy()
    s=crossings(b,mask)
    i=s+lag
    valid=i<len(b)
    s,i=s[valid],i[valid]
    return i[seg[i]==seg[s]]

def replay(b,idx,start,end,tp,sl,trail,activation,cost=COST,lag=1):
    # entry and all prices use SOL units; constant SOL/USD is an approximation.
    ts,seg,o,h,l,c=[b[x].to_numpy() for x in ['ts','seg','o','h','l','c']]
    mint=b.mint.to_numpy()
    segend=np.r_[np.flatnonzero(seg[1:]!=seg[:-1]),len(seg)-1]
    idx=idx[(ts[idx]-lag>=start)&(ts[idx]<end)]
    last=segend[np.searchsorted(segend,idx)]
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
        rid=np.where(peak[live]*(1-trail)>1-sl if sl else True,'trail','stop') if trail else 'stop'
        if trail:
            rid=np.where(peak[live]>=1+activation,rid,'stop')
        reason[live]=np.where(stop,rid,np.where(target,'tp','unknown'))
        peak[live]=np.maximum(peak[live],h[k]/base[live])
        live=live[~(stop|target)]
        t+=1
    df=pd.DataFrame(dict(idx=idx,mint=mint[idx],entry=ts[idx],last_obs=ts[idx]+dur,
        reason=reason,gross=gross,duration=dur))
    known=df.reason.ne('unknown')
    df['exit']=df.last_obs.where(known).astype('Int64')
    df['censor']=np.where(known,'',np.where(df.last_obs>=end,'boundary','gap_or_pool_end'))
    df['signal']=df.entry-lag
    df['entry_price']=base
    df['exit_price']=(df.gross*base).where(known)
    df['net']=np.where(df.reason=='unknown',np.nan,df.gross-1-cost)
    df['mark']=df.gross-1-cost
    return df.sort_values(['entry','mint']).reset_index(drop=True)

def portfolio(b,tr,end,cost=COST):
    cash=CAPITAL
    active=[]
    held=set()
    take=[]
    skipped_cash=skipped_held=0
    for i,r in enumerate(tr.itertuples(index=False)):
        while active and active[0][0]<=r.entry:
            _,_,m,proceeds=heapq.heappop(active)
            cash+=proceeds
            held.remove(m)
        if r.mint in held:
            skipped_held+=1
            continue
        if cash+1e-9<SIZE*(1+cost):
            skipped_cash+=1
            continue
        cash-=SIZE*(1+cost)
        held.add(r.mint)
        # Unknown positions lock the capital until study boundary.
        proceeds=0. if r.reason=='unknown' else SIZE*r.gross
        heapq.heappush(active,(end if r.reason=='unknown' else int(r.exit),i,r.mint,proceeds))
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
    j['pnl']=j.net*SIZE
    j['marked_pnl']=j.mark*SIZE
    j['executable']=False
    free=cash+sum(item[-1] for item in active)
    assert np.isclose(free,CAPITAL+stress)
    assert j.loc[~known,'exit'].isna().all() and j.loc[~known,'pnl'].isna().all()
    dd=0.
    dd_closed=0.
    if known.any():
        closed_eq=np.r_[CAPITAL,CAPITAL+j[known].groupby('exit').pnl.sum().cumsum().to_numpy()]
        dd_closed=100*(1-closed_eq/np.maximum.accumulate(closed_eq)).max()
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
        assert np.isclose(eq[-1],CAPITAL+mark)
        dd=float((1-eq/np.maximum.accumulate(eq)).max()*100)
    return dict(n=len(j),closed=int(known.sum()),unknown=unknown,unique=j.mint.nunique(),
        dd_closed=dd_closed,free=free,locked=unknown*SIZE*(1+cost),
        skipped_cash=skipped_cash,skipped_held=skipped_held,
        gaps=int((j.censor=='gap_or_pool_end').sum()),boundary=int((j.censor=='boundary').sum()),
        losses=int((pnl<0).sum()),without_three=realised-float(pos.nlargest(3).sum()),
        wins=int((pnl>0).sum()),win_pct=float((pnl>0).mean()*100) if len(pnl) else None,
        PF=float(pos.sum()/loss) if loss else (np.inf if len(pos) else None),
        realised=realised,marked=mark,stress=stress,
        expectancy_closed=float(pnl.mean()) if len(pnl) else None,
        dd_marked=dd,without_best=realised-float(pos.max()) if len(pos) else realised,
        executable=0),j


EXITS=[(tp,sl,0.,0.) for tp in (.50,1.,2.,3.) for sl in (0.,.10,.25,.40)]
EXITS += [(0.,sl,trail,act) for sl in (0.,.25) for trail,act in ((.20,.50),(.30,1.),(.15,.25))]
EXITS += [(.25,sl,0.,0.) for sl in (.10,.25)]

def score(m):
    """Worst-case unknown proceeds and removal of largest win for selection only."""
    if not m['n']:return -1000.
    return ((m['without_best']-m['locked'])/(SIZE*m['n'])
            -.15/np.sqrt(m['unique'])-.0025*m['dd_marked'])

def eligible(m):
    return m['closed']>=20 and m['unique']>=15 and 2*m['closed']>=m['n']

def run(b,audit):
    out=Path('out')
    out.mkdir(exist_ok=True)
    minutes=np.sort(b.ts.unique())
    # Same split as V1 for this snapshot. Count actual observed market minutes.
    cuts=[int(x[0]) for x in np.array_split(minutes,5)]+[int(minutes[-1]+1)]
    stages={'train':(cuts[0],cuts[3]),'validation':(cuts[3],cuts[4]),
            'holdout':(cuts[4],cuts[5]),'full':(cuts[0],cuts[5])}
    seen=set(b.mint[b.ts<cuts[4]])
    b=b[b.groupby('seg').ts.transform('size')>=15].reset_index(drop=True)
    b.seg=pd.factorize(b.seg,sort=False)[0]
    f,_,_=indicators(b)
    masks=signals(b,f)
    starts={name:b.ts.to_numpy()[crossings(b,m)] for name,m in masks.items()}
    entries={(name,lag):entry_indices(b,mask,lag) for name,mask in masks.items() for lag in (1,2,3)}
    print('Data',audit['clean'],len(b),'after feature warm-up segment check',cuts,flush=True)
    def evaluate(cfg,stage,cost=COST):
        name,lag,rule=cfg
        start,end=stages[stage]
        tr=replay(b,entries[name,lag],start,end,*rule,cost=cost,lag=lag)
        m,j=portfolio(b,tr,end,cost)
        ss=starts[name]
        raw=int(((ss>=start)&(ss<end)).sum())
        assert raw>=len(tr) and len(tr)==m['n']+m['skipped_cash']+m['skipped_held']
        return dict(strategy=name,lag=lag,tp=rule[0],sl=rule[1],trail=rule[2],
                    activation=rule[3],stage=stage,cost=cost,raw_signals=raw,
                    no_entry=raw-len(tr),score=score(m),eligible=eligible(m),**m),j
    grid=[]
    rank=[]
    for name in masks:
        group=[]
        for lag in (1,2):
            for rule in EXITS:
                cfg=(name,lag,rule)
                t,_=evaluate(cfg,'train')
                v,_=evaluate(cfg,'validation')
                grid.extend([t,v])
                group.append((t['eligible'] and v['eligible'],min(t['score'],v['score']),cfg))
        rank.append(max(group))
        print('Locked',rank[-1],flush=True)
    rank.sort(reverse=True)
    pd.DataFrame(grid).to_csv(out/'adaptive_grid.csv',index=False)
    notes=dict(status='EXPLORATORY_NOT_VALIDATED',age_filter=False,fixed_holding=False,
           same_bar='stop first',bounds=stages,capital=CAPITAL,size=SIZE,cost=COST,
           prior_holdout_seen=True,execution_verified=0,quote_available=False,
           configs=len(grid)//2,eligible_configs=sum(x['eligible'] and y['eligible'] for x,y in zip(grid[::2],grid[1::2])),
           selection=rank)
    (out/'adaptive_notes.json').write_text(json.dumps(notes,indent=2,default=float))
    rows=[];journals=[];stress=[]
    for n,(ok,value,cfg) in enumerate(rank,1):
        for stage in stages:
            m,j=evaluate(cfg,stage)
            rows.append(dict(rank=n,selection_score=value,fit_eligible=ok,**m))
            if stage in ('holdout','full') or n==1:
                j=j.copy()
                for col in ['stage','strategy','lag','tp','sl','trail','activation','cost']:
                    j[col]=m[col]
                j['seen_preholdout']=j.mint.isin(seen)
                j['duration_observed_min']=j.duration
                for col in ['signal','entry','exit','last_obs']:
                    j[col+'_utc']=pd.to_datetime(j[col].astype(float),unit='m',utc=True)
                j['position']=SIZE
                j['gross_exit']=j.gross.where(j.net.notna())
                j['last_mark_multiple']=j.gross
                j.drop(columns=['gross','duration'],inplace=True)
                journals.append(j)
        for cost in (.02,.05,.10):
            for lag in (cfg[1],cfg[1]+1):
                s,_=evaluate((cfg[0],lag,cfg[2]),'holdout',cost)
                stress.append(dict(rank=n,extra_delay=lag-cfg[1],**s))
    summary=pd.DataFrame(rows)
    summary.to_csv(out/'adaptive_summary.csv',index=False)
    hold=summary[summary.stage=='holdout']
    hold.to_csv(out/'adaptive_holdout.csv',index=False)
    allj=pd.concat(journals,ignore_index=True)
    allj.to_csv(out/'adaptive_journal.csv',index=False)
    sensitivity=pd.DataFrame(stress)
    sensitivity.to_csv(out/'adaptive_sensitivity.csv',index=False)
    from v3_report import report
    report(out,notes,summary,allj,sensitivity,audit)
    from v3_diagnostics import run_diagnostics
    run_diagnostics(out,grid,rank,evaluate)
    from verify_v3 import audit_results
    audit_results(out)
    print(hold[['strategy','closed','unknown','realised','PF','dd_marked']].to_string(index=False))

if __name__=='__main__':
    run(*prepare())
