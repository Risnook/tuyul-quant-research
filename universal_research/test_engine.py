import unittest
import numpy as np
import pandas as pd
from universal_research.engine import aggregate,features,outcome,partition,metrics,portfolio,TARGETS
class TestUniversal(unittest.TestCase):
    def test_complete_only(self):
        b=pd.DataFrame(dict(seg=[1]*9,mint=["a"]*9,pool_id=["p"]*9,ts=[0,1,2,3,4,5,6,8,9],o=[1]*9,h=[2]*9,l=[.5]*9,c=[1]*9,buy=[1]*9,sell=[1]*9,nb=[1]*9,ns=[1]*9,reserve=[100]*9,smart=[.5]*9))
        a=aggregate(b,5)
        self.assertEqual(len(a),1)
        self.assertEqual(a.end.iloc[0],5)
    def test_outcomes(self):
        ts=np.array([1,2,3]);o=np.ones(3);h=np.array([1.1,1.4,1]);l=np.array([.95,.95,1])
        self.assertEqual(outcome(o,h,l,ts,0,4,.3)[0],"WIN")
        l[1]=.8
        self.assertEqual(outcome(o,h,l,ts,0,4,.3)[0],"AMBIGUOUS")
        self.assertEqual(outcome(o,h,l,ts,0,2,.3)[0],"CENSORED")
        self.assertEqual(outcome(o,h,l,np.array([1,3,4]),0,5,.3)[0],"CENSORED")
    def test_partition(self):
        self.assertEqual([partition(t,[10,20,30]) for t in [9,10,19,20,30]],[0,1,1,2,3])
    def test_unknown_not_loss(self):
        d=pd.DataFrame({"state_0.3":["WIN","CENSORED"],"ret_0.3":[.3,np.nan],"peak":[.3,.1],"exit_0.3":[2,np.nan],"mint":["a","b"],"time":[1,3]})
        m=metrics(d,.3)
        self.assertEqual(m["closed"],1);self.assertEqual(m["censored"],1)
        p=portfolio(d,.3,.05,10)
        self.assertEqual(p["paper_unknown"],1);self.assertEqual(p["executable_trades"],0)
if __name__=="__main__":unittest.main()
