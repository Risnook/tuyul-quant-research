import unittest
from unittest.mock import patch
from wallet_intelligence import censoring as c
from wallet_intelligence import lifecycle as l
from wallet_intelligence import helius_first as h
from wallet_intelligence.test_helius_first import tx, addr, Fake

def record(i,status="CLOSED",wallet=None,exit=None):
    entry=(i+1)*100000
    w=wallet or addr(2+i%6)
    r=dict(entry=entry,exit=entry+10000 if exit is None else exit,
           gross_return=.2 if i%2 else -.1,net_network_return=.19 if i%2 else -.11,
           net_lamports=1000 if i%2 else -1000,mint=addr(12))
    return dict(seed=dict(sig=str(i),wallet=w,ts=entry),cohort=0,status=status,
                reason=status,result=r)

def state(rows):
    return dict(positions=rows,cohorts=[dict(coverage="PAGE_LIMIT_PARTIAL",rows=84,eligible=len(rows),selected=len(rows),not_selected=0)])

class Tests(unittest.TestCase):
    def test_unknown_does_not_block_adequate_sample(self):
        rows=[record(i,"UNKNOWN" if i%11==0 else "CLOSED") for i in range(110)]
        features,audit,research=c.analyze(state(rows),20000)
        self.assertEqual(research["status"],"EXPLORATORY_ONLY")
        self.assertTrue(research["trained"])
        self.assertGreater(audit["feature_eligible"]["unobserved_labels"],0)
        self.assertEqual(len(features),audit["feature_eligible"]["observed_labels"])
    def test_low_coverage_blocks_even_with_sixty_rows(self):
        rows=[record(i,"CLOSED" if i%3==0 or i<6 else "UNKNOWN",wallet=addr(2+i%5)) for i in range(240)]
        features,audit,r=c.analyze(state(rows),30000)
        self.assertGreaterEqual(len(features),60)
        self.assertIn("LOW_LABEL_COVERAGE",r["reasons"])
        self.assertFalse(r["trained"])
    def test_prior_exit_strict_and_unknown_not_label(self):
        w=addr(2)
        rows=[record(0,wallet=w,exit=200000),record(1,wallet=w),
              record(2,"UNKNOWN",wallet=w),record(3,wallet=w)]
        f,a,r=c.analyze(state(rows),1000)
        self.assertEqual(a["without_prior_closed"],2)
        self.assertEqual(len(f),1)
        self.assertEqual(a["feature_eligible"]["unobserved_labels"],1)
        self.assertAlmostEqual(f[0]["x"][0],__import__("math").log1p(2))
    def test_split_uses_all_eligible_and_purges_future_exit(self):
        rows=[record(i,wallet=addr(2+i%6)) for i in range(120)]
        rows[20]["result"]["exit"]=11900000
        rows[100]["status"]="UNKNOWN"
        f,a,r=c.analyze(state(rows),20000)
        self.assertEqual(a["split_entry_ms"],rows[85]["seed"]["ts"])
        self.assertGreater(a["train_as_of_split"]["unobserved_labels"],0)
        self.assertEqual(a["holdout_as_of_now"]["unobserved_labels"],1)
    def test_bounds_unknown_not_actual_loss(self):
        rows=[record(0),record(1,"UNKNOWN",wallet=addr(2)),record(2,wallet=addr(2))]
        f,a,r=c.analyze(state(rows),1000)
        b=a["feature_eligible"]["win_rate_bounds_all_entries"]["0.05"]
        self.assertEqual(b,{"lower":0.0,"upper":0.5})
        self.assertEqual(len(f),1)
    def test_duplicate_seed_blocks(self):
        a=record(1)
        f,audit,r=c.analyze(state([a,a]),1000)
        self.assertEqual(r["status"],"DATA_INTEGRITY_BLOCK")
        self.assertEqual(f,[])
    def test_invalid_label_no_training(self):
        rows=[record(i) for i in range(110)]
        rows[4]["result"]["exit"]=rows[4]["result"]["entry"]
        f,a,r=c.analyze(state(rows),20000)
        self.assertIn("INVALID_LABEL_OR_FUTURE_ENTRY",r["reasons"])
    def test_split_wallet_diversity(self):
        rows=[record(i,wallet=addr(2)) for i in range(110)]
        f,a,r=c.analyze(state(rows),20000)
        self.assertIn("LOW_WALLET_DIVERSITY",r["reasons"])
    def test_v15_checkpoint_schema_unchanged(self):
        self.assertEqual(l.SCHEMA,1)
        self.assertEqual(l.MAGIC,b"TUYUL-WALLET-V15\x00")
        s=l.new_state(10*h.DAY,1,None)
        r=l.summarize(s,Fake([]),10*h.DAY)
        self.assertEqual(r["version"],"1.8.1")
        self.assertEqual(r["status"],"NOT_VALIDATED")
        self.assertFalse(r["live"])

if __name__=="__main__":unittest.main()
