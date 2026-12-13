import unittest
import numpy as np
import pandas as pd
from adaptive_pullback import entry_indices,portfolio,replay,score,eligible,signals
from signals import indicators

def frame(n=40):
    return pd.DataFrame(dict(ts=np.arange(n),mint='a',seg=0,o=1.,h=1.01,l=.99,c=1.))

def play(b,idx=(0,),end=None,tp=.5,sl=.10,trail=0.,activation=0.):
    # Synthetic tape includes entry at 0, decision at -1.
    end=end or len(b)
    return portfolio(b,replay(b,np.array(idx),-1,end,tp,sl,trail,activation),end)

class AdaptiveTests(unittest.TestCase):
    def test_unresolved_and_capital(self):
        b=frame()
        b.loc[5:,'seg']=4
        b.loc[6,'h']=10.
        m,j=play(b,(0,5))
        self.assertEqual((m['unknown'],m['closed'],m['skipped_held']),(1,0,1))
        self.assertEqual(m['realised'],0.)
        self.assertAlmostEqual(m['stress'],-4.2)
        self.assertAlmostEqual(m['free'],195.8)
        self.assertTrue(j[['exit','pnl','net','exit_price']].isna().all().all())
        self.assertEqual(j.censor.iloc[0],'gap_or_pool_end')
        self.assertIsNone(m['win_pct'])
        self.assertIsNone(m['PF'])
    def test_late_target_no_timeout(self):
        b=frame(2801)
        b.loc[2800,'h']=1.8
        m,j=play(b)
        self.assertEqual(j.exit.iloc[0],2801)
        self.assertAlmostEqual(m['realised'],1.8)
        self.assertEqual(m['unknown'],0)
    def test_no_stop_and_adverse_open(self):
        b=frame()
        b.loc[1,['o','l','h']]=[.5,.4,2.]
        m,j=play(b)
        self.assertEqual(j.reason.iloc[0],'stop')
        self.assertAlmostEqual(m['realised'],-2.2)
        self.assertEqual(play(b,sl=0)[1].reason.iloc[0],'tp')
    def test_trail_is_causal(self):
        b=frame()
        b.loc[0,'h']=2.
        m,j=play(b,tp=0,sl=0,trail=.2,activation=.50)
        self.assertEqual((j.reason.iloc[0],j.exit.iloc[0]),('trail',2))
    def test_holdout_future_not_used(self):
        b=frame()
        b.loc[10,'h']=2.
        m,j=play(b,end=10)
        self.assertEqual(m['boundary'],1)
        self.assertEqual(j.last_obs.iloc[0],10)
        self.assertTrue(pd.isna(j.exit.iloc[0]))
    def test_no_entry_in_gap(self):
        b=frame(7)
        b.loc[2:,'seg']=1
        mask=pd.Series([False,True,True,True,False,True,True])
        self.assertEqual(entry_indices(b,mask).tolist(),[3,6])
        self.assertEqual(entry_indices(b,mask,2).tolist(),[4])
    def test_zero_trades(self):
        m,j=play(frame(),idx=np.array([],dtype=int))
        self.assertFalse(eligible(m))
        self.assertEqual(score(m),-1000)
    def test_locked_budget(self):
        b=frame(75)
        b['mint']=b['seg']=np.arange(75)
        m,_=play(b,np.arange(75))
        self.assertEqual((m['unknown'],m['skipped_cash']),(47,28))
    def test_mixed_denominators(self):
        b=frame()
        b.loc[0,'h']=2
        b.loc[1,'l']=.8
        m,j=play(b,(0,1,2))
        self.assertEqual((m['wins'],m['losses'],m['unknown'],m['win_pct']),(1,1,1,50.))
        self.assertAlmostEqual(m['PF'],3.)
        self.assertAlmostEqual(m['realised'],1.2)
        self.assertAlmostEqual(m['expectancy_closed'],.6)
    def test_no_age_leakage(self):
        b=frame(70)
        for name in ('buy','sell','nb','ns','buyers','top','insider','wash','smart','reserve','liquidity_usd','mcap'):
            b[name]=20.
        b['grad']=0
        b['h']=1.7
        a=signals(b,indicators(b)[0])
        b['grad']=-1000000
        b.loc[40:,'h']=1.01
        z=signals(b,indicators(b)[0])
        for name in a:
            pd.testing.assert_series_equal(a[name].iloc[:40],z[name].iloc[:40])
