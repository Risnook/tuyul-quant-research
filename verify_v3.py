"""Independently reconcile archived journals, rankings and sensitivity with V3 output."""
import json
import sys
from pathlib import Path
import pandas as pd
import numpy as np

def audit_results(folder):
    p=Path(folder)
    meta=json.loads((p/'adaptive_notes.json').read_text())
    def read(name):
        return pd.read_csv(p/('adaptive_'+name+'.csv'))
    grid=read('grid')
    journal=read('journal')
    hold=read('holdout')
    summary=read('summary')
    sens=read('sensitivity')
    assert len(grid)==2*meta['configs']==1632
    assert not meta['age_filter'] and not meta['fixed_holding']
    assert len(hold)==17 and len(summary)==68 and len(sens)==102
    assert (summary.n==summary.closed+summary.unknown).all()
    assert (summary.unknown==summary.boundary+summary.gaps).all()
    assert (summary.n+summary.skipped_cash+summary.skipped_held+summary.no_entry==summary.raw_signals).all()
    assert (journal.signal+journal.lag==journal.entry).all()
    assert not journal.executable.any()
    assert (journal['exit'].isna()==journal.reason.eq('unknown')).all()
    assert (journal.pnl.isna()==journal.reason.eq('unknown')).all()
    assert (journal.exit_price.isna()==journal.reason.eq('unknown')).all()
    keys=['strategy','lag','tp','sl','trail','activation']
    ranked=grid.groupby(keys).agg(ok=('eligible','min'),value=('score','min')).reset_index()
    assert ranked.ok.sum()==meta['eligible_configs']
    champions=ranked.sort_values(['ok','value']+keys,ascending=False).drop_duplicates('strategy')
    pd.testing.assert_frame_equal(champions[keys].reset_index(drop=True),hold[keys].reset_index(drop=True))
    assert np.allclose(hold.selection_score,champions.value)
    base=sens[(sens.extra_delay==0)&(sens.cost==.05)]
    for c in ['n','closed','unknown','realised','stress','dd_marked','PF']:
        assert np.allclose(base[c],hold[c],equal_nan=True)
    checks=0
    for r in summary.itertuples():
        if r.stage not in ('full','holdout') and r.rank!=1:continue
        j=journal[(journal.stage==r.stage)&(journal.strategy==r.strategy)]
        assert len(j)==r.n
        a,b=meta['bounds'][r.stage]
        assert (j.signal>=a).all() and (j.last_obs<=b).all()
        assert (j.last_obs-j.entry==j.duration_observed_min).all()
        for _,t in j.groupby('mint'):
            assert (t.entry.to_numpy()[1:]>=t.exit.fillna(b).to_numpy()[:-1]).all()
        pnl=((j.exit_price/j.entry_price)-1-j.cost)*j.position
        assert np.allclose(pnl,j.pnl,equal_nan=True)
        known=pnl.dropna()
        assert len(known)==r.closed
        expected=np.array([known.sum(),(known>0).sum(),(known<0).sum(),j.marked_pnl.sum(),
                          known.sum()-r.unknown*4.2,200+known.sum()-r.unknown*4.2])
        assert np.allclose(expected,[r.realised,r.wins,r.losses,r.marked,r.stress,r.free])
        if r.closed:
            assert np.isclose(known.mean(),r.expectancy_closed)
            assert np.isclose((known>0).mean()*100,r.win_pct)
        if r.losses:
            assert np.isclose(known[known>0].sum()/abs(known[known<0].sum()),r.PF)
        e=200+np.r_[0,j.groupby('exit').pnl.sum().cumsum().to_numpy()]
        assert np.isclose(100*(1-e/np.maximum.accumulate(e)).max(),r.dd_closed)
        checks+=1
    print('Verified',checks,'journals,',len(grid)//2,'configurations,',len(sens),'sensitivity rows.')
if __name__=='__main__':
    audit_results(sys.argv[1] if len(sys.argv)>1 else 'out')
