import unittest
import numpy as np
import pandas as pd
from entry_exit_research_v3.engine import bars,patterns,trigger,NEW_CONFIGS

def g(o,h,l,c,ts=None):
    n=len(o)
    return dict(o=np.array(o,float),h=np.array(h,float),l=np.array(l,float),c=np.array(c,float),
        ts=np.array(ts if ts is not None else list(range(n))),
        structure_low=np.full(n,.1),seller_exhaustion=np.ones(n,bool),
        smart_proxy=np.zeros(n,bool),higher_low=np.zeros(n,bool),vr=np.ones(n),imb=np.ones(n))

class Tests(unittest.TestCase):
    def test_alignment(self):
        a=bars(g([1]*9,[2]*9,[.5]*9,[1]*9,list(range(1,10))),5)
        self.assertEqual(a.bucket.tolist(),[5])
    def test_engulfing(self):
        x=g([2,.8],[2.1,2.4],[.8,.7],[1,2.2])
        p,_=patterns(bars(x,1))
        self.assertEqual(p["engulfing"].tolist(),[False,True])
    def test_doji_confirmation(self):
        x=g([1,1],[1.2,1.5],[.8,.9],[1,1.4])
        p,_=patterns(bars(x,1))
        self.assertEqual(p["doji_breakout"].tolist(),[False,True])
    def test_prefix_invariance(self):
        rng=np.random.default_rng(9)
        c=np.exp(np.cumsum(rng.normal(0,.08,80)));o=c*.99
        x=g(o,c*1.02,c*.97,c)
        a=bars(x,1);full,_=patterns(a);short,_=patterns(a.iloc[:55])
        for name in full:np.testing.assert_array_equal(full[name][:55],short[name])
    def test_confirmed_frame(self):
        x=g([2,.8],[2.1,2.4],[.8,.7],[1,2.2])
        a=bars(x,1);p,e=patterns(a);cache={1:(a,p,e)}
        self.assertIsNone(trigger(x,0,2,1,"engulfing","alone",cache))
        self.assertEqual(trigger(x,0,3,1,"engulfing","alone",cache)[0],1)
        self.assertIsNone(trigger(x,0,3,1,"engulfing","smart",cache))
    def test_grid(self):
        self.assertEqual(len(NEW_CONFIGS),116)
class PaperRiskTests(unittest.TestCase):
    def data(self,n=8,ret=.1,same=False):
        return pd.DataFrame([dict(trigger_time=100 if same else 100+i*2,mint=str(i),
            xs="CLOSED",xt=101 if same else 101+i*2,xr=ret) for i in range(n)])
    def test_no_daily_entry_limit(self):
        from entry_exit_research_v3.paper_risk import portfolio
        m=portfolio(self.data(),"x")
        self.assertEqual(m["paper_entries"],8)
        self.assertAlmostEqual(m["paper_realized_net"],40.)
    def test_daily_loss_halt_preserved(self):
        from entry_exit_research_v3.paper_risk import portfolio
        m=portfolio(self.data(ret=-.145),"x")
        self.assertEqual(m["paper_entries"],1)
        self.assertAlmostEqual(m["paper_realized_net"],-7.25)
    def test_max_positions_preserved(self):
        from entry_exit_research_v3.paper_risk import portfolio
        m=portfolio(self.data(same=True),"x")
        self.assertEqual(m["paper_entries"],4)
if __name__=="__main__":unittest.main()
