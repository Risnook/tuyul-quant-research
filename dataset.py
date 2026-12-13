import json
from pathlib import Path
import pandas as pd
import numpy as np

def table(name,columns=None):
    files=sorted(Path('data',name).glob('*.parquet'))
    if not files:return pd.DataFrame()
    b=pd.read_parquet(str(files[0].parent),columns=columns)
    for x in b:
        b[x]=b[x].str.decode('utf8') if b[x].notna().any() else np.nan
    return b

def clock(x):
    return pd.to_datetime(x,utc=True,format='mixed',errors='coerce')

def prepare():
    counts=json.load(open('data/counts.json'))
    b=table('pump_minutes').rename(columns=dict(open='o',high='h',low='l',close='c',
        n_buys='nb',n_sells='ns',buy_sol='buy',sell_sol='sell',n_buyers='buyers',
        resq_sol='reserve',wash_sol='wash',insider_sell_sol='insider',top_sell_sol='top'))
    g=table('corpus_tokens',['mint','graduated_at'])
    assert len(b)==counts['pump_minutes'] and len(g)==counts['corpus_tokens']
    for name in ['replay_hours','mature_days']:
        table(name).drop(columns=['last_error'],errors='ignore').to_csv('out/'+name+'.csv',index=False)
    b.isna().sum().rename('missing_raw').to_csv('out/nulls.csv')
    dt=clock(b.ts)
    b.ts=dt.astype('int64')//60000000000
    g['grad']=clock(g.graduated_at).dt.ceil('min').astype('int64')//60000000000
    dup=b.duplicated(['mint','ts'],keep=False)
    prices=['o','h','l','c']
    amounts=['buy','sell','nb','ns']
    for x in prices+amounts+['reserve','wash','top','insider','fee_rate','buyers']:
        b[x]=pd.to_numeric(b[x],errors='coerce')
    valid=(np.isfinite(b[prices])&(b[prices]>0)).all(axis=1)&(b.l<=b[['o','c']].min(axis=1))&(b.h>=b[['o','c']].max(axis=1))
    good=(np.isfinite(b[amounts])&(b[amounts]>=0)).all(axis=1)
    keys=b.mint.notna()&b.pool_id.notna()&dt.notna()&dt.eq(dt.dt.floor('min'))
    ok=keys&valid&good&~dup
    audit=dict(rows=len(b),raw_mints=b.mint.nunique(),corpus_mints=g.mint.nunique(),
        corpus_without_bars=(~g.mint.isin(b.mint)).sum(),duplicate_keys_rows=dup.sum(),
        bad_price=(~valid).sum(),bad_flow=(~good).sum(),bad_key=(~keys).sum(),
        missing_or_invalid=(~ok).sum(),raw_first=str(dt.min()),raw_last=str(dt.max()))
    b=b.loc[ok].copy()
    b['grad']=b.mint.map(g.loc[~g.mint.duplicated(False)].set_index('mint').grad)
    b['smart']=np.nan
    if b.skill_buy.notna().any():
        vals=b.skill_buy.str.strip('{}').str.split(',')
        audit['skill_lengths']=vals.str.len().value_counts().to_dict()
        b['smart']=pd.to_numeric(vals.str[9].where(vals.str.len()==11),errors='coerce')
    b.drop(columns='skill_buy',inplace=True)
    b=b.sort_values('ts')
    # Filter stats in batches so the runner never expands all historical JSON snapshots.
    frames=[]
    daily=[]
    mints=set(b.mint)
    for file in sorted(Path('data/token_stats').glob('*.parquet')):
        chunk=pd.read_parquet(file)
        chunk['ts']=clock(chunk.ts.str.decode('utf8'))
        dates=chunk.ts.dt.floor('D')
        daily.append(dates.value_counts())
        chunk=chunk[chunk.ts.between(pd.Timestamp(int(b.ts.min()-30),unit='m',tz='UTC'),
                                    pd.Timestamp(int(b.ts.max()),unit='m',tz='UTC'))].copy()
        for x in ['mint','mcap','liquidity_usd','holder_count']:
            if chunk[x].notna().any():chunk[x]=chunk[x].str.decode('utf8')
        chunk=chunk[chunk.mint.isin(mints)]
        if len(chunk):frames.append(chunk)
    stats=pd.concat(frames,ignore_index=True) if frames else pd.DataFrame()
    del frames
    if daily:pd.concat(daily).groupby(level=0).sum().sort_index().to_csv('out/stats_by_day.csv')
    audit['stats_rows']=json.load(open('data/extra.json'))['token_stats']
    audit['stats_in_range']=len(stats)
    if len(stats):
        stats['obs']=clock(stats.ts).dt.ceil('min').astype('int64')//60000000000
        stats=stats.loc[~stats.duplicated(['mint','obs'],False)&(stats.obs>0)].sort_values('obs')
        b=pd.merge_asof(b,stats.drop(columns='ts'),by='mint',left_on='ts',right_on='obs',direction='backward',tolerance=30)
        assert (b.obs.dropna()<=b.ts[b.obs.notna()]).all()
    for x in ['mcap','liquidity_usd','holder_count']:
        b[x]=pd.to_numeric(b.get(x,np.nan),errors='coerce')
        b.loc[~np.isfinite(b[x])|(b[x]<=0),x]=np.nan
    b=b.sort_values(['mint','ts']).reset_index(drop=True)
    same=b.mint.eq(b.mint.shift())
    gap=same&b.ts.diff().gt(1)
    b['seg']=(~same|b.pool_id.ne(b.pool_id.shift())|b.ts.diff().ne(1)).cumsum()-1
    b['day']=pd.to_datetime(b.ts,unit='m',utc=True).dt.strftime('%Y-%m-%d')
    audit.update(clean=len(b),mints=b.mint.nunique(),gaps=gap.sum(),missing_minutes_between_observations=(b.ts.diff()[gap]-1).sum(),
        pool_switch=(same&b.pool_id.ne(b.pool_id.shift())).sum(),segments=b.seg.nunique(),
        no_grad=b.grad.isna().sum(),mcap=b.mcap.notna().sum(),liquidity=b.liquidity_usd.notna().sum(),
        smart=b.smart.notna().sum(),wash=b.wash.notna().sum(),insider=b.insider.notna().sum())
    b.groupby('day').agg(mints=('mint','nunique'),rows=('ts','size'),minutes=('ts','nunique'),
        first=('ts','min'),last=('ts','max')).to_csv('out/coverage.csv')
    b.to_parquet('clean',partition_cols=['day'],compression='zstd',index=False)
    assert sum(len(pd.read_parquet(p,columns=['ts'])) for p in Path('clean').glob('*/*.parquet'))==len(b)
    audit={k:int(v) if isinstance(v,(np.integer,np.floating)) else v for k,v in audit.items()}
    Path('out/audit.json').write_text(json.dumps(audit,indent=2))
    print(audit,flush=True)
    return b,audit
