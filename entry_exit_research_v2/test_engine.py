import unittest
import numpy as np
from entry_exit_research_v2.engine import trigger,CONFIGS,passes
from entry_exit_research.test_engine import path

class TestV2(unittest.TestCase):
    def make(self):
        g=path([1,1,1,1],[1,1.1,1.2,1.3],[.98,.99,1.,1.1],[1,1.05,1.1,1.2])
        g.update(sellratio=np.array([1,.5,1,1]),imb=np.array([0,.1,.2,.3]),
                 smart=np.array([np.nan,.1,.3,.3]),higher_low=np.array([False,False,True,False]))
        return g
    def test_grid(self):
        self.assertEqual(len(CONFIGS),len(set(CONFIGS)))
        self.assertIn(("all_three",.75,.20,3),CONFIGS)
    def test_combo_causal(self):
        g=self.make()
        self.assertEqual(trigger(g,0,("all_three",.75,.20,3),110),2)
        self.assertIsNone(trigger(g,0,("all_three",.75,.20,1),110))
        self.assertIsNone(trigger(g,0,("all_three",.75,.20,3),103))
    def test_invalidation(self):
        g=self.make();g["c"][1]=.9
        self.assertIsNone(trigger(g,0,("all_three",.75,.20,3),110))
    def test_missing_proxy(self):
        g=self.make();g["smart"][:]=np.nan
        self.assertIsNone(trigger(g,0,("seller_smart",.75,.20,3),110))
    def test_gate(self):
        self.assertFalse(passes(dict(closed=19,pf=4,expectancy=.3,pessimistic_net=2)))
        self.assertFalse(passes(dict(closed=20,pf=2,expectancy=.3,pessimistic_net=-1)))
if __name__=="__main__":unittest.main()
