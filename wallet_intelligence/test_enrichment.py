import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from wallet_intelligence import lifecycle as l
from wallet_intelligence import helius_first as h
from wallet_intelligence import censoring as c
from wallet_intelligence.test_helius_first import tx,W,Fake,addr

NOW=10*h.DAY
def buy(i,ts):return tx(i,"buy",0,10,1000000000,ts)
def sell(i,ts):return tx(i,"sell",10,0,1500000000,ts)
def setup(status="UNKNOWN"):
    s=l.new_state(NOW,1,None)
    t=l.seed(buy(1,s["next_start"]+1))
    pos=l.position(t,0);pos["status"]=status
    s["positions"]=[pos]
    s["cohorts"]=[dict(start=s["next_start"],end=s["next_start"]+3600,rows=1,pages=1,eligible=1,selected=1,not_selected=0,coverage="WINDOW_RETURNED")]
    s["next_start"]+=3600
    return s,t

class Tests(unittest.TestCase):
    def test_enrollment_independent_of_outcome(self):
        for status in ("UNKNOWN","OPEN","PENDING","CLOSED"):
            s,t=setup(status)
            f=Fake([{"data":[]}])
            self.assertTrue(l.enrich_step(s,f,NOW-120))
            req=f.requests[0][1]
            self.assertEqual(req[0],W)
            self.assertEqual(req[1]["filters"]["blockTime"]["gte"],t["ts"]//1000+1)
            self.assertEqual(req[1]["limit"],7)
            self.assertEqual(req[1]["filters"]["tokenAccounts"],"none")
    def test_followup_seed_and_cross_source_dedup(self):
        s,t=setup();ts=t["ts"]//1000
        a=buy(2,ts+10);b=buy(3,ts+30)
        old=l.position(l.seed(a),0);old["status"]="UNKNOWN";s["positions"].append(old)
        f=Fake([{"data":[a,b]}]);l.enrich_step(s,f,NOW-120)
        self.assertEqual(len(s["positions"]),3)
        self.assertEqual(s["positions"][-1]["enrollment_sig"],t["sig"])
        self.assertEqual(s["positions"][-1]["source"],"WALLET_FOLLOWUP")
        self.assertEqual(s["enrichment"]["duplicate_seeds"],1)
        self.assertEqual(s["cohorts"][-1]["selected"],1)
        self.assertEqual(l.enrichment_audit(s)["wallets_with_multiple_entries"],1)
    def test_resume_cursor_encrypted_legacy_checkpoint(self):
        s,t=setup();ts=t["ts"]//1000
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.enc";l.save(s,path,"test-secret")
            s=l.load(path,"test-secret")
            self.assertNotIn("enrichment",s)
            f=Fake([{"data":[buy(2,ts+10)],"paginationToken":"2:0"}])
            l.enrich_step(s,f,NOW-120)
            l.save(s,path,"test-secret");s=l.load(path,"test-secret")
            f=Fake([{"data":[buy(3,ts+20)]}]);l.enrich_step(s,f,NOW-120)
            self.assertEqual(f.requests[0][1][1]["paginationToken"],"2:0")
            self.assertEqual(len(s["positions"]),3)
            self.assertIsNone(s["enrichment"]["active"])
    def test_malformed_window_not_admitted(self):
        s,t=setup()
        f=Fake([{"data":"invalid"}]);l.enrich_step(s,f,NOW-120)
        self.assertEqual(len(s["positions"]),1)
        self.assertEqual(s["cohorts"][-1]["coverage"],"SCHEMA_UNKNOWN")
    def test_no_future_anchor_and_no_recursive_enrollment(self):
        s,t=setup();s["positions"][0]["source"]="WALLET_FOLLOWUP"
        f=Fake([]);self.assertFalse(l.enrich_step(s,f,NOW-120));self.assertEqual(f.calls,0)
        s["positions"][0]["source"]="MARKET"
        self.assertFalse(l.enrich_step(s,f,t["ts"]//1000+30))
    def test_bad_enrollment_blocks_training(self):
        s,t=setup();p=l.position(l.seed(buy(2,t["ts"]//1000+10)),0)
        p.update(source="WALLET_FOLLOWUP",enrollment_sig="missing")
        s["positions"].append(p)
        _,a,r=c.analyze(s,NOW)
        self.assertEqual(a["integrity"],"INVALID_FOLLOWUP_ENROLLMENT")
        self.assertFalse(r["trained"])
    def test_budget_reallocated_to_wallet_history(self):
        s,t=setup()
        f=Fake([{"data":[]} for _ in range(65)])
        f.budget=100
        # No unresolved positions. Initial market sample then forward wallet windows.
        # More than 65 eligible historical windows, so the budget cap binds.
        out=l.allocate(s,f,NOW+3*h.DAY-120)
        self.assertEqual(f.calls,65)
        self.assertGreater(out["enrichment"],0)
        self.assertEqual(out["market"]+out["account"]+out["enrichment"]+out["pattern"]+out["pullback"],65)
        self.assertEqual(out["unused"],0)
        self.assertTrue(all(x[1][1]["limit"]==7 for x in f.requests))
    def test_stops_when_eligible_windows_exhausted(self):
        s,t=setup()
        f=Fake([{"data":[]} for _ in range(65)])
        # Bound observation to one hour after the enrollment so both wallet and
        # standalone pool windows exhaust before the request budget.
        out=l.allocate(s,f,t["ts"]//1000+3630)
        self.assertLess(f.calls,65)
        self.assertGreater(f.calls,0)
        self.assertEqual(out["unused"],65-f.calls)
        self.assertEqual(out["market"]+out["account"]+out["enrichment"]+out["pattern"]+out["pullback"],f.calls)
    def test_round_robin_wallets_independent_of_results(self):
        s,t=setup()
        a=dict(t,wallet=addr(12),sig="other")
        pos=l.position(a,0);pos["status"]="UNKNOWN";s["positions"].append(pos)
        f=Fake([{"data":[]},{"data":[]}])
        l.enrich_step(s,f,NOW-120);l.enrich_step(s,f,NOW-120)
        self.assertEqual([r[1][0] for r in f.requests],[W,addr(12)])
    def test_source_coverage_and_no_future_exit(self):
        s,t=setup()
        first=s["positions"][0]
        first.update(status="CLOSED",result=dict(entry=t["ts"],exit=t["ts"]+20000,mint=t["mint"],gross_return=.2,net_network_return=.19,net_lamports=1000))
        p=l.position(l.seed(buy(2,t["ts"]//1000+10)),0)
        p.update(source="WALLET_FOLLOWUP",enrollment_sig=t["sig"],status="CLOSED",result=dict(entry=p["entry"],exit=p["entry"]+30000,mint=t["mint"],gross_return=.2,net_network_return=.19,net_lamports=1000))
        s["positions"].append(p)
        f,a,r=c.analyze(s,NOW)
        self.assertEqual(f,[])
        self.assertEqual(a["sources"]["WALLET_FOLLOWUP"]["all_entries"]["entries"],1)
        self.assertEqual(a["sources"]["WALLET_FOLLOWUP"]["feature_eligible"]["entries"],0)

if __name__=="__main__":unittest.main()
