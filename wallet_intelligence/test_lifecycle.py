import tempfile
import unittest
from pathlib import Path
from wallet_intelligence import lifecycle as l
from wallet_intelligence import helius_first as h
from wallet_intelligence.test_helius_first import tx, W, M, B, Fake

def buy(i=1,ts=10):return tx(i,"buy",0,10,1000000000,ts)
def sell(i=2,ts=20):return tx(i,"sell",10,0,1500000000,ts)
def segment(rows,start=10,end=30):
    q=h.HistoryCursor(B,start,end,include_tokens=False)
    q.rows=rows;q.status="WINDOW_RETURNED"
    return q

class Tests(unittest.TestCase):
    def test_seed_only_zero_buy(self):
        self.assertIsNotNone(l.seed(buy()))
        self.assertIsNone(l.seed(sell()))
        self.assertIsNone(l.seed(tx(1,"buy",3,10,1000,10)))
    def test_missing_pre_not_zero(self):
        a=buy();a["meta"]["preTokenBalances"]=[]
        self.assertIsNone(l.seed(a))
        a["meta"]["preBalances"]=[0,0,0,0,0,0]
        self.assertIsNotNone(l.seed(a))
    def test_closed_account_episode(self):
        a,b=buy(),sell();p=l.position(l.seed(a),0)
        l.apply_segment(p,segment([a,b]))
        self.assertEqual(p["status"],"CLOSED")
        self.assertEqual(p["result"]["net_lamports"],499990000)
    def test_open_across_windows(self):
        a,b=buy(),sell();p=l.position(l.seed(a),0)
        l.apply_segment(p,segment([a],10,15))
        self.assertEqual((p["status"],p["next_start"]),("OPEN",15))
        l.apply_segment(p,segment([b],15,30))
        self.assertEqual(p["status"],"CLOSED")
    def test_partial_not_processed(self):
        p=l.position(l.seed(buy()),0);q=segment([buy(),sell()]);q.status="PAGE_LIMIT_PARTIAL"
        with self.assertRaises(h.Bad):l.apply_segment(p,q)
        self.assertEqual(p["status"],"PENDING")
    def test_unsupported_mutation_unknown(self):
        a,b=buy(),sell();b["transaction"]["message"]["instructions"]=[]
        p=l.position(l.seed(a),0);l.apply_segment(p,segment([a,b]))
        self.assertEqual(p["status"],"UNKNOWN")
    def test_same_slot_unknown(self):
        a,b=buy(),sell();b["slot"]=1
        p=l.position(l.seed(a),0);l.apply_segment(p,segment([a,b]))
        self.assertEqual(p["reason"],"AMBIGUOUS_SLOT_ORDER")
    def test_seed_missing_unknown(self):
        p=l.position(l.seed(buy()),0);l.apply_segment(p,segment([sell()]))
        self.assertEqual(p["status"],"UNKNOWN")
    def test_encrypted_roundtrip_tamper_wrong_key(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.enc";s=l.new_state(10*h.DAY,1,None)
            s["positions"].append(l.position(l.seed(buy()),0))
            l.save(s,path,"secret-test")
            self.assertNotIn(W.encode(),path.read_bytes())
            self.assertEqual(l.load(path,"secret-test"),s)
            with self.assertRaises(h.Bad):l.load(path,"different")
            v=bytearray(path.read_bytes());v[-1]^=1;path.write_bytes(v)
            with self.assertRaises(h.Bad):l.load(path,"secret-test")
    def test_cursor_roundtrip_and_resume(self):
        a=buy();q=h.HistoryCursor(B,10,30,include_tokens=False)
        f=Fake([{"data":[a],"paginationToken":"1:0"}]);q.step(f)
        q=l.unpack(l.pack(q));f=Fake([{"data":[sell()]}]);q.step(f)
        self.assertEqual(f.requests[0][1][1]["paginationToken"],"1:0")
        self.assertEqual((len(q.rows),q.status),(2,"WINDOW_RETURNED"))
    def test_fixed_cohort_outcome_independent_and_resume(self):
        s=l.new_state(10*h.DAY,1,None);start=s["next_start"]
        a=buy(1,start+1);b=sell(2,start+2)
        f=Fake([{"data":[a,b]}]);l.advance_discovery(s,f,10*h.DAY-120)
        self.assertEqual(len(s["positions"]),1)
        self.assertEqual(s["positions"][0]["status"],"PENDING")
        self.assertEqual(s["next_start"],start+l.COHORT_SECONDS)
    def test_censored_not_training(self):
        s=l.new_state(10*h.DAY,1,None);s["positions"]=[l.position(l.seed(buy()),0)]
        r=l.summarize(s,Fake([]),10*h.DAY)
        self.assertEqual(r["research"]["status"],"EXPLORATORY_GATE_WAIT")
        self.assertIn("INSUFFICIENT_ROWS",r["research"]["reasons"])
        self.assertEqual(r["observed_closed"]["episodes"],0)
    def test_global_cap(self):
        s=l.new_state(10*h.DAY,1,None);start=s["next_start"]
        a=buy(1,start+1);s["positions"]=[l.position(l.seed(a),0)]
        # Every page is a distinct tx and cursor. No closure until terminal page.
        pages=[{"data":[buy(i,start+i)],"paginationToken":str(i)+":0"} for i in range(1,66)]
        f=Fake(pages);f.budget=100;l.work_positions(s,f,10*h.DAY)
        self.assertEqual(f.calls,65)
        self.assertEqual(s["positions"][0]["status"],"PENDING")
    def test_dedup_cursor_page(self):
        a=buy();q=h.HistoryCursor(B,10,30,include_tokens=False)
        f=Fake([{"data":[a],"paginationToken":"1:0"},{"data":[a]}])
        q.step(f);q=l.unpack(l.pack(q));q.step(f)
        self.assertEqual((q.status,len(q.rows)),("IDENTITY_OR_ORDER_UNKNOWN",1))

if __name__=="__main__":unittest.main()
