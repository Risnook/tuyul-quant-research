"""Causal features within contiguous 1m runs. No outcomes or future metadata."""
import numpy as np
import pandas as pd

def indicators(b):
    seg=b.seg
    depth=b.groupby('seg',sort=False).cumcount()+1
    def roll(x,k,method='sum'):
        return getattr(x.rolling(k),method)().where(depth>=k)
    def lag(x,i=1):
        return x.shift(i).where(depth>i)
    def ema(x,k,wilder=False):
        return x.groupby(seg,sort=False).ewm(alpha=1/k if wilder else 2/(k+1),
                    min_periods=k,adjust=False).mean().droplevel(0)
    o,h,l,c=b.o,b.h,b.l,b.c
    v=b.buy+b.sell
    vol=roll(v,5)
    flow=roll(b.buy-b.sell,5)
    buys=roll(b.nb,15)
    share=buys/(buys+roll(b.ns,15))
    delta=c-lag(c)
    up=ema(delta.clip(lower=0),14,True)
    down=ema(-delta.clip(upper=0),14,True)
    rsi=100*up/(up+down)
    bottom=roll(rsi,14,'min')
    stoch=100*(rsi-bottom)/(roll(rsi,14,'max')-bottom)
    k=roll(stoch,3)/3
    fast=ema(c,9)
    slow=ema(c,21)
    macd=ema(c,12)-ema(c,26)
    hist=macd-ema(macd,9)
    tr=np.maximum(h-l,np.maximum((h-lag(c)).abs(),(l-lag(c)).abs()).fillna(0))
    atr=ema(tr,14,True)/c
    # SOL turnover / approximate token quantity using typical price.
    vwap=roll(v,15)/roll(3*v/(h+l+c),15)
    p=roll(h,15,'max')
    dd=1-c/p
    duration=14-h.rolling(15).apply(np.argmax,raw=True).where(depth>=15)
    prior=lag(roll(h,10,'max'))
    floor=lag(roll(l,10,'min'))
    vs=vol/lag(vol,5).replace(0,np.nan)
    rebound=(c>o)&(c>lag(c))
    base=(dd>=.15)&(vol>0)
    # V2's ordered drawdown resets at the reported graduation minute.
    age=b.ts-b.grad
    window=(age>=0)&(age<15)
    peak=h.where(window).groupby(seg,sort=False).cummax()
    ddbar=np.maximum((1-l/lag(peak)).fillna(0),1-c/peak)
    dd15=roll(ddbar,15,'max')
    v2=(age==14)&(dd15>=.30)&(c<lag(c,10))&(c>=.2*lag(o,14))&(vol>=100)&(vol<1000)&(flow<0)&(share>=.70)
    f=pd.DataFrame(dict(depth=dd,duration=duration,ret5=c/lag(c,5)-1,
        volume=vol,volratio=vs,buyshare=share,netflow=flow,imbalance=flow/vol,
        rsi=rsi,stoch=k,ema=fast/slow-1,vwap=c/vwap-1,atr=atr,
        macd=hist/c,age=age.where(age>=0),hour_wib=(b.ts//60+7)%24))
    f['reserve_sol']=b.reserve
    f['mcap']=b.mcap
    f['liq_usd']=b.liquidity_usd
    f['buyers']=roll(b.buyers,5)
    f['smart_decile9']=roll(b.smart,5)/roll(b.buy,5)
    f['wash']=roll(b.wash,5)/vol
    f['insider']=roll(b.insider,5)/vol
    f['top_sell']=roll(b.top,5)/vol
    f=f.replace([np.inf,-np.inf],np.nan)
    # Fixed, ex-ante comparison families. Missing attributes do not pass.
    rules={
       'Early Pullback':base&age.between(14,59)&rebound,
       'Adaptive Pullback':base&(dd>=2*atr)&(vs<1)&rebound&(flow>0),
       'Smart Money Pullback proxy':base&(f.smart_decile9>=.20)&(flow>0),
       'Volume Absorption':base&(flow<0)&(share>=.60)&(c>=.98*lag(c,3))&(vs>=1),
       'Liquidity Sweep and Reclaim':base&(l<floor)&(c>floor)&rebound,
       'Reversal Confirmation':base&(lag(rsi)<40)&(rsi>lag(rsi))&(c>lag(h)),
       'Breakout Retest':(lag(dd,2)>=.15)&(lag(c)>lag(prior))&(l<=lag(prior)*1.03)&(c>=lag(prior)),
       'Pullback V2':v2,
       'Hybrid flow':base&rebound&(share>=.55)&(f.imbalance>0)&(vs>1),
       'All pullbacks':base}
    filters={
        'depth':dd>=.30,'duration':duration>=8,'ret5':f.ret5>0,
        'volume':vol>=100,'volratio':vs>=1,'buyshare':share>=.65,
        'netflow':flow>0,'imbalance':f.imbalance>=.1,'rsi':rsi<=35,
        'stoch':k<20,'ema':fast>slow,'vwap':c>vwap,'atr':atr<.10,
        'macd':hist>0,'age':f.age>=60,'hour_wib':f.hour_wib>=12,
        'reserve_sol':b.reserve>=100,'mcap':b.mcap>=100000,'liq_usd':b.liquidity_usd>=20000,
        'buyers':f.buyers>=100,'smart_decile9':f.smart_decile9>=.20,
        'wash':f.wash<.10,'insider':f.insider==0,'top_sell':f.top_sell==0}
    return f,rules,filters

def sample(b,mask):
    # Greedy cooldown per mint, independent of the future return and fill status.
    out=[]
    idx=np.flatnonzero(mask)
    last=None
    until=-1
    for i,m,t in zip(idx,b.mint.to_numpy()[idx],b.ts.to_numpy()[idx]):
        if m!=last or t>=until:
            last=m
            until=t+63
            out.append(i)
    return np.array(out,dtype=int)
