import unittest
import numpy as np
import pandas as pd
from entry_exit_research.engine import *

def path(o,h,l,c):
    n=len(o)
    return dict(ts=np.arange(100,100+n),o=np.array(o,float),h=np.array(h,float),l=np.array(l,float),c=np.array(c,float),
                structure_low=np.array([.95]*n),atr=np.array([.02]*n),flow_exit=np.zeros(n,bool),
                higher_low=np.zeros(n,bool),bos=np.zeros(n,bool),priorhigh=np.ones(n))

class TestEngine(unittest.TestCase):
    def test_barrier_and_ambiguity(self):
        g=path([1,1],[1,1.6],[1,.89],[1,1.1])
        self.assertEqual(simulate(g,0,110,"tp50_sl10")[0],"AMBIGUOUS")
        g["l"][1]=.95
        self.assertAlmostEqual(simulate(g,0,110,"tp50_sl10")[2],.425)
    def test_gap_stop_and_boundary(self):
        g=path([1,1,.7],[1,1.1,.8],[1,.95,.6],[1,1,.7])
        self.assertAlmostEqual(simulate(g,0,110,"tp50_sl10")[2],-.335)
        self.assertEqual(simulate(g,0,102,"tp50_sl10")[0],"CENSORED")
        self.assertEqual(simulate(g,0,101,"tp50_sl10")[0],"NO_ENTRY")
    def test_trail_no_same_bar_lookahead(self):
        g=path([1,1,1.1],[1,1.3,1.15],[1,.95,1.05],[1,1.2,1.1])
        self.assertAlmostEqual(simulate(g,0,110,"trail20_10")[2],.045)
    def test_trigger_after_confirmation(self):
        g=path([1,1,1,1],[1,1.2,1.2,1.2],[1,.98,.98,.98],[1,1.1,1.1,1.1])
        g["higher_low"][2]=True
        self.assertEqual(trigger(g,0,"higher_low",110),2)
        self.assertIsNone(trigger(g,0,"higher_low",103))
    def test_unknown_not_loss(self):
        d=pd.DataFrame({"xs":["CLOSED","CENSORED","NO_TRIGGER"],"xr":[.2,None,None]})
        m=metrics(d,"x")
        self.assertEqual(m["closed"],1);self.assertEqual(m["unknown"],1)
        self.assertAlmostEqual(m["expectancy"],.2)
        self.assertAlmostEqual(m["pessimistic_net"],-.8)
    def test_screen_constants_and_no_age(self):
        f=pd.DataFrame(dict(dd=[.2,.2],vol=[100,100],imb=[0,0],share=[.8,.8],vr=[.9,1.1]))
        b=pd.DataFrame(dict(reserve=[100,100],age=[1,100000]))
        v2,v3=screen(f,b)
        self.assertEqual(list(v2),[True,True]);self.assertEqual(list(v3),[True,False])
if __name__=="__main__":unittest.main()
