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
    return f,locals()
