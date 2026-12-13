import unittest
import pandas as pd
import numpy as np
from screening_ablation.engine import signal_masks,first_seeds,portfolio,BOUNDS
class Tests(unittest.TestCase):
    def test_recent_no_cross_segment(self):
        b=pd.DataFrame(dict(seg=[1,1,2,2,2],c=[1,2,1,2,3],ts=np.arange(BOUNDS[0]-10,BOUNDS[0]-5),mint=["a","a","b","b","b"]))
        f=pd.DataFrame(dict(imb=[1]*5,sellratio=[1,.5,1,1,.5],smart=[0,0,0,.2,0]))
        self.assertEqual(signal_masks(b,f,.1).tolist(),[False,False,False,False,True])
    def test_first_only(self):
        b=pd.DataFrame(dict(mint=["a","a","b"],seg=[1,1,2],ts=[BOUNDS[0]-4,BOUNDS[0]-3,BOUNDS[0]-3]))
        self.assertEqual(len(first_seeds(b,pd.Series([True]*3))),2)
    def test_halt(self):
        d=pd.DataFrame([dict(mint=str(i),trigger_time=100+i*2,xs="CLOSED",xt=101+i*2,xr=-.145) for i in range(8)])
        p=portfolio(d,"x",0)
        self.assertEqual(p["paper_entries"],1)
        self.assertAlmostEqual(p["paper_net"],-7.25)
    def test_unlimited(self):
        d=pd.DataFrame([dict(mint=str(i),trigger_time=100+i*2,xs="CLOSED",xt=101+i*2,xr=.1) for i in range(8)])
        self.assertEqual(portfolio(d,"x",0)["paper_entries"],8)
if __name__=="__main__":unittest.main()
