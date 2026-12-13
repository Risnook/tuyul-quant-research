import unittest
import pandas as pd
import numpy as np
from replay import Tape,EXITS

def candles():
    n=90
    return pd.DataFrame(dict(ts=np.arange(n),mint=['aa']*n,seg=[0]*n,
        o=np.ones(n),h=np.full(n,1.02),l=np.full(n,.99),c=np.ones(n)))

class Tests(unittest.TestCase):
    def test_stop_precedes_tp_and_respects_open(self):
        b=candles()
        b.loc[1,['o','l','h']]=[.75,.68,1.8]
        r=Tape(b).replay(np.array([0]),'bracket')
        self.assertAlmostEqual(r.net[0],-.30)
        self.assertEqual(r.reason[0],'stop')

    def test_gap(self):
        b=candles()
        b.loc[2:,'seg']=1
        t=Tape(b)
        self.assertEqual(len(t.enter(np.array([1]),1)),0)
        r=t.replay(np.array([0]),'time5')
        self.assertEqual(r.reason[0],'gap')
        self.assertEqual(r.exit[0],3)
        self.assertAlmostEqual(t.portfolio(r,4)['net'],-4.2)

    def test_trail(self):
        b=candles()
        b.loc[0,'h']=2
        r=Tape(b).replay(np.array([0]),'trail')
        self.assertEqual(r.exit[0],2)
        self.assertAlmostEqual(r.net[0],-.05)

    def test_budget(self):
        t=Tape(candles())
        r=t.replay(np.arange(40),'time60')
        self.assertEqual(t.portfolio(r,10)['n'],19)
        self.assertAlmostEqual(t.portfolio(r,10)['dd_pct'],4.75)

    def test_fee_and_failure(self):
        t=Tape(candles())
        for rule in EXITS:
            r=t.replay(np.array([0]),rule)
            self.assertAlmostEqual(r.net[0],-.05)
            self.assertEqual(t.replay(np.array([0]),rule,fail=1).reason[0],'fail')

class SignalTests(unittest.TestCase):
    def test_future_invariance(self):
        from signals import indicators
        b=candles()
        b['grad']=0
        for col in ['buy','sell','nb','ns','smart','wash','insider','buyers','top']:
            b[col]=1.
        b['c']=1+.01*np.sin(b.ts)
        a=indicators(b)[0]
        b.loc[45:,'h']=100
        b.loc[45:,'c']=90
        z=indicators(b)[0]
        pd.testing.assert_frame_equal(a.iloc[:45],z.iloc[:45])
