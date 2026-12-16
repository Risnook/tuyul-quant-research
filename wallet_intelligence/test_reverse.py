import tempfile
import unittest
from pathlib import Path
from wallet_intelligence import reverse as r
from wallet_intelligence import lifecycle as l
from wallet_intelligence import helius_first as h
from wallet_intelligence.test_helius_first import tx, M, Fake

class Tests(unittest.TestCase):
    def test_import_ignores_future_outcomes_and_dedups(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"sol_coverage.csv"
            f.write_text("mint,start_utc,minutes15,minutes30,status,return\n"+M+",1970-01-01T00:00:00Z,15,15,PRICE_ONLY,-90\n")
            s=l.new_state(10*h.DAY,1,None)
            r.ingest(s,f,2000);self.assertEqual(len(s["reverse"]["queue"]),1)
            self.assertEqual(s["reverse"]["queue"][0]["start"],900)
            f.write_text(f.read_text().replace("-90","999").replace(",15,15,",",15,30,"))
            r.ingest(s,f,2000);self.assertEqual(len(s["reverse"]["queue"]),1)
    def test_gap_filtered_future_not_enrolled(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/"a.csv"
            f.write_text("mint,start_utc,minutes15,status\n"+M+",1970-01-01T00:00:00Z,15,FILTERED_PRICE\n")
            s=l.new_state(10*h.DAY,1,None);r.ingest(s,f,2000)
            self.assertFalse(s["reverse"]["queue"])
            f.write_text(f.read_text().replace("FILTERED_PRICE","PRICE_ONLY"))
            r.ingest(s,f,1000);self.assertFalse(s["reverse"]["queue"])
    def test_source_missing_preserves_checkpoint(self):
        s=l.new_state(10*h.DAY,1,None);r.ingest(s,"",2000)
        self.assertEqual(r.audit(s)["import_status"],"NOT_CONFIGURED")
        self.assertEqual(l.SCHEMA,1);self.assertEqual(l.MAGIC,b"TUYUL-WALLET-V15\x00")
    def test_reverse_seed_and_enrollment(self):
        a=tx(1,"buy",0,10,1000,901);t=l.seed(a)
        s=l.new_state(10*h.DAY,1,None);rs=r.reverse_state(s)
        rs["queue"].append(dict(key="fixture",mint=t["mint"],pool=t["pool"],start=900,end=1200))
        f=Fake([{"data":[a]}]);self.assertTrue(l.reverse_step(s,f,2000))
        self.assertEqual(s["positions"][0]["source"],"PULLBACK")
        self.assertIn(t["wallet"],l.enrollments(s))
        self.assertEqual(rs["done"],["fixture"])
        self.assertEqual(f.requests[0][1][1]["limit"],7)
    def test_reverse_cursor_resume(self):
        a=tx(1,"buy",0,10,1000,901);t=l.seed(a)
        s=l.new_state(10*h.DAY,1,None);rs=r.reverse_state(s)
        rs["queue"].append(dict(key="fixture",mint=t["mint"],pool=t["pool"],start=900,end=1200))
        l.reverse_step(s,Fake([{"data":[a],"paginationToken":"1:0"}]),2000)
        self.assertIsNotNone(rs["active"]);self.assertEqual(len(s["positions"]),0)
        f=Fake([{"data":[]}]);l.reverse_step(s,f,2000)
        self.assertEqual(f.requests[0][1][1]["paginationToken"],"1:0")
        self.assertEqual(len(s["positions"]),1)
    def test_global_signature_dedup(self):
        a=tx(1,"buy",0,10,1000,901);t=l.seed(a)
        s=l.new_state(10*h.DAY,1,None);s["positions"].append(l.position(t,0));rs=r.reverse_state(s)
        rs["queue"].append(dict(key="fixture",mint=t["mint"],pool=t["pool"],start=900,end=1200))
        l.reverse_step(s,Fake([{"data":[a]}]),2000)
        self.assertEqual(len(s["positions"]),1);self.assertEqual(rs["duplicates"],1)

if __name__=="__main__":unittest.main()
