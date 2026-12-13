"""Pullback populations and univariate conditional differences."""
import numpy as np
import pandas as pd

def event_study(tape,s,f,filters,bounds,train_end):
    # Same population across indicators, with availability denominators.
    i=tape.enter(s,1)
    e=f.iloc[i-1].reset_index(drop=True).copy()
    e['ts']=tape.ts[i]-1
    e['mint']=tape.mint[i]
    e['utc']=pd.to_datetime(e.ts,unit='m',utc=True)
    e['stage']=np.select([e.ts<train_end,e.ts<bounds[-2]],['train','validation'],'holdout')
    rows=[]
    examples={}
    for horizon in (15,60,240):
        n=np.minimum(horizon,tape.end[tape.seg[i]]-i+1)
        high=np.zeros(len(i))
        low=np.ones(len(i))
        for j in range(horizon):
            ix=np.flatnonzero(n>j)
            high[ix]=np.maximum(high[ix],tape.h[i[ix]+j]/tape.o[i[ix]])
            low[ix]=np.minimum(low[ix],tape.l[i[ix]+j]/tape.o[i[ix]])
        close=tape.c[i+n-1]/tape.o[i]
        full=n==horizon
        e['minutes'+str(horizon)]=n
        e['max'+str(horizon)]=high-1
        e['min'+str(horizon)]=low-1
        e['close'+str(horizon)]=np.where(full,close-1,np.nan)
        groups={f'peak +{p}%':high>=1+p/100 for p in [50,100,200,300,1000]}
        groups.update(dump=full&(high<1.5)&(close<=.5),
                      failed=full&(high<1.5)&(close<1),
                      incomplete=~full,complete=full,all_entries=n>0)
        for group,yes in groups.items():
            rows.append(dict(horizon=horizon,group=group,events=int(yes.sum()),
                mints=e.mint[yes].nunique(),complete_events=int((yes&full).sum()),
                **e.loc[yes,f.columns].median().to_dict()))
        if horizon==60:
            for key in ['peak +200%','dump']:
                ids=np.flatnonzero(groups[key]&full)
                if len(ids): examples[key]=i[ids[np.argsort(high[ids])[len(ids)//2]]]
    pd.DataFrame(rows).to_csv('out/outcomes.csv',index=False)
    e.to_csv('out/events.csv',index=False,float_format='%.8g')
    # Fixed hold 15. Keep gaps as total loss. Exclude boundary-crossing labels.
    r=tape.replay(i,'time15').set_index('idx').loc[i,'net'].to_numpy()
    rows=[]
    for stage,start,end in [('train',bounds[0],train_end),('validation',train_end,bounds[-2]),('holdout',bounds[-2],bounds[-1])]:
        valid=(e.ts>=start)&(e.ts+16<=end)
        for col,flag in filters.items():
            v=valid&e[col].notna()
            yes=flag.to_numpy()[i-1]
            a=r[v&yes]
            b=r[v&~yes]
            effect=a.mean()-b.mean() if len(a) and len(b) else np.nan
            rows.append(dict(stage=stage,indicator=col,eligible=int(valid.sum()),available=int(v.sum()),
                  yes=len(a),no=len(b),avg_yes=a.mean() if len(a) else np.nan,
                  avg_no=b.mean() if len(b) else np.nan,delta_pp=100*effect))
    stats=pd.DataFrame(rows)
    stats.to_csv('out/indicators.csv',index=False)
    return examples
