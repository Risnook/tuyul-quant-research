"""Fill-free, minute OHLC replay. All indices refer to sorted, gap-segmented bars."""
import heapq
import numpy as np
import pandas as pd

# minutes, target, hard floor loss, trailing loss
EXITS={'time5':(5,0,0,0),'time15':(15,0,0,0),'time60':(60,0,0,0),
       'bracket':(15,.50,.10,0),'wide':(60,1,.25,0),'trail':(30,0,0,.20)}
SIZES=(2,4,10)

class Tape:
    def __init__(self,b):
        for key in ('ts','mint','seg','o','h','l','c'):
            setattr(self,key,b[key].to_numpy())
        self.end=np.r_[np.flatnonzero(np.diff(self.seg)),len(b)-1]
        assert self.seg[0]==0 and self.seg[-1]==len(self.end)-1

    def enter(self,signals,lag):
        idx=signals+lag
        return idx[idx<=self.end[self.seg[signals]]]

    def replay(self,idx,rule,cost=.05,fail=0.):
        period,tp,sl,trail=EXITS[rule]
        last=self.end[self.seg[idx]]
        base=self.o[idx]
        n=len(idx)
        duration=np.zeros(n,int)
        gross=np.zeros(n)
        reason=np.full(n,'gap',dtype='U10')
        peak=np.ones(n)
        live=np.arange(n)
        for t in range(period):
            j=live[idx[live]+t<=last[live]]
            if not len(j): break
            k=idx[j]+t
            floor=np.maximum(1-sl if sl else 0,peak[j]*(1-trail) if trail else 0)
            stop=self.l[k]/base[j]<=floor
            hit=(tp>0)&(self.h[k]/base[j]>=1+tp)
            duration[j]=t+1
            # Hold cash through the first missing minute. No forward fills.
            gross[j]=np.where(stop,np.minimum(floor,self.o[k]/base[j]),
                        np.where(hit,1+tp,self.c[k]/base[j] if t==period-1 else 0))
            reason[j]=np.where(stop,'stop',np.where(hit,'tp','time' if t==period-1 else 'gap'))
            peak[j]=np.maximum(peak[j],self.h[k]/base[j])
            live=j[~(stop|hit)]
        duration+=reason=='gap'
        if fail:
            # Stable shocks shared across models for the same mint and entry minute.
            keys=pd.DataFrame(dict(mint=self.mint[idx],ts=self.ts[idx]))
            bad=(pd.util.hash_pandas_object(keys,index=False).to_numpy()%10000<fail*10000)&(reason!='gap')
            gross[bad]=0
            reason[bad]='fail'
        return pd.DataFrame(dict(idx=idx,mint=self.mint[idx],entry=self.ts[idx],
              exit=self.ts[idx]+duration,price=base,gross=gross,reason=reason,
              net=gross-1-cost,cost=cost)).sort_values(['entry','mint']).reset_index(drop=True)

    def portfolio(self,tr,size,detail=False):
        cash=200.
        active=[]
        take=[]
        peak=0
        for i,start,end,net,cost in tr[['entry','exit','net','cost']].itertuples():
            while active and active[0][0]<=start:
                cash+=heapq.heappop(active)[1]
            if cash+1e-9<size*(1+cost): continue
            cash-=size*(1+cost)
            heapq.heappush(active,(end,max(0.,size*(1+net+cost))))
            peak=max(peak,len(active))
            take.append(i)
        j=tr.loc[take].copy()
        pnl=j.net.to_numpy()*size
        j['pnl']=pnl
        net=pnl.sum()
        assert abs(cash+sum(x[1] for x in active)-200-net)<1e-5
        # Minute close equity, including open positions marked at close, costs at entry.
        curve=np.array([200.])
        begin=0
        if len(j):
            begin=int(j.entry.min())
            diff=np.zeros(int(j.exit.max())-begin+1)
            a=j.idx.to_numpy()
            dur=(j.exit-j.entry).to_numpy()
            start=j.entry.to_numpy()-begin
            final=j.net.to_numpy()
            prev=np.zeros(len(j))
            for t in range(dur.max()):
                ix=np.flatnonzero(dur>t)
                more=ix[dur[ix]>t+1]
                val=final.copy()
                val[more]=self.c[a[more]+t]/self.o[a[more]]-1-j.cost.to_numpy()[more]
                np.add.at(diff,start[ix]+t+1,(val[ix]-prev[ix])*size)
                prev=val
            curve=200+np.cumsum(diff)
            assert np.isclose(curve[-1],200+net)
        loss=-pnl[pnl<0].sum()
        p=np.sort(pnl[pnl>0])[::-1]
        m=dict(n=len(j),unique=j.mint.nunique(),skipped_cash=len(tr)-len(j),peak_open=peak,
               win_pct=100*(pnl>0).mean() if len(j) else np.nan,
               PF=p.sum()/loss if loss else (np.inf if len(p) else np.nan),
               expectancy=net/len(j) if len(j) else np.nan,net=net,
               dd_pct=100*(1-curve/np.maximum.accumulate(curve)).max(),
               gaps=(j.reason=='gap').sum(),fails=(j.reason=='fail').sum(),
               ex1=net-p[:1].sum(),ex3=net-p[:3].sum(),ex5=net-p[:5].sum(),executable=0)
        if not detail:return m
        return m,j,pd.DataFrame(dict(ts=np.arange(len(curve))+begin,equity=curve))
