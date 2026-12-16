import tempfile
import unittest
from pathlib import Path
from wallet_intelligence import standalone as a
from wallet_intelligence import lifecycle as l
from wallet_intelligence import helius_first as h
from wallet_intelligence.test_helius_first import tx,M,POOL,Fake

def rows(start=60):
    return [tx(i+1,"buy",0,10,(40 if i<5 else 24)*10**9,start+i*60+1) for i in range(15)]

def query(rr,status="WINDOW_RETURNED",start=60):
    q=h.HistoryCursor(POOL,start,start+900,include_tokens=False)
    q.rows=rr;q.status=status
    return q

def setup():
    s=l.new_state(10*h.DAY,1,None);t=l.seed(tx(100,"buy",0,10,1000,1))
    s["positions"].append(l.position(t,0));s["positions"][0]["status"]="UNKNOWN"
    return s

class Tests(unittest.TestCase):
    def test_pullback_proxy(self):
        self.assertEqual(a.evaluate(query(rows()),M),"PRICE_ONLY")
        rr=rows()
        rr[-1]=tx(15,"buy",0,10,40*10**9,901)
        self.assertEqual(a.evaluate(query(rr),M),"FILTERED_PRICE")
    def test_gap_partial_unsupported(self):
        self.assertEqual(a.evaluate(query(rows()[:-1]),M),"GAP_15")
        self.assertEqual(a.evaluate(query(rows(),"PAGE_LIMIT_PARTIAL"),M),"HISTORY_PAGE_LIMIT_PARTIAL")
        rr=rows();rr[2]["transaction"]["message"]["instructions"]=[]
        self.assertEqual(a.evaluate(query(rr),M),"UNSUPPORTED_POOL_EVENT")
    def test_same_slot_no_guess(self):
        rr=rows();rr[2]["slot"]=rr[1]["slot"]
        self.assertEqual(a.evaluate(query(rr),M),"AMBIGUOUS_SLOT_ORDER")
    def test_future_data_rejected(self):
        rr=rows();rr.append(tx(16,"buy",0,10,1000,960))
        self.assertEqual(a.evaluate(query(rr),M),"IDENTITY_OR_ORDER_UNKNOWN")
    def test_forward_cursor_and_encrypted_resume(self):
        s=setup();rr=rows()
        f=Fake([{"data":rr[:7],"paginationToken":"7:0"}]);l.standalone_step(s,f,2000)
        self.assertEqual(f.requests[0][1][1]["filters"]["blockTime"],{"gte":60,"lt":960})
        self.assertEqual(f.requests[0][1][1]["limit"],7)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"state.enc";l.save(s,path,"fixture");s=l.load(path,"fixture")
        f=Fake([{"data":rr[7:14],"paginationToken":"14:0"},{"data":rr[14:]}])
        l.standalone_step(s,f,2000);l.standalone_step(s,f,2000)
        self.assertEqual(f.requests[0][1][1]["paginationToken"],"7:0")
        self.assertEqual(s["standalone"]["results"],{"PRICE_ONLY":1})
        candidate=s["reverse"]["queue"][0]
        self.assertEqual((candidate["start"],candidate["end"],candidate["rule"]),(960,1260,a.POLICY))
        f=Fake([{"data":[tx(20,"buy",0,10,1000,961)]}]);l.reverse_step(s,f,2000)
        self.assertEqual(s["positions"][-1]["discovery_rule"],a.POLICY)
    def test_outcome_independent_and_future_cutoff(self):
        for status in ("CLOSED","UNKNOWN","OPEN","PENDING"):
            s=setup();s["positions"][0]["status"]=status
            f=Fake([]);self.assertFalse(l.standalone_step(s,f,1259))
            self.assertEqual(f.calls,0)
            f=Fake([{"data":[]}]);l.standalone_step(s,f,1260)
            self.assertEqual(f.requests[0][1][1]["filters"]["blockTime"],{"gte":60,"lt":960})
    def test_shared_budget(self):
        s=setup()
        f=Fake([{"data":[]} for _ in range(65)])
        f.budget=100
        out=l.allocate(s,f,10*h.DAY)
        self.assertLessEqual(f.calls,65)
        self.assertGreater(out["pattern"],0)
        self.assertLessEqual(out["pattern"]+out["pullback"],18)
        self.assertEqual(sum(out[k] for k in ("market","account","enrichment","pattern","pullback")),f.calls)

if __name__=="__main__":unittest.main()
