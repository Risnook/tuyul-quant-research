import unittest
from unittest.mock import patch
import tempfile
from pathlib import Path
from ml_scanner.scanner import *

MINT="11111111111111111111111111111111"
END=1800000000
def trade(t,b,amount,i):
    return {"id":str(i),"attributes":{"block_timestamp":utc(t),
            "kind":"buy" if b else "sell","from_token_address":SOL if b else MINT,
            "to_token_address":MINT if b else SOL,
            "from_token_amount":str(amount if b else 1),
            "to_token_amount":str(1 if b else amount)}}
def fixture():
    candles=[[t,1,1.2,.9,1,1] for t in range(END-900,END,60)]
    trades=[trade(END-901,True,1,0),trade(END+5,True,1,1)]
    trades.extend(trade(END-400+i,True,20,10+i) for i in range(8))
    trades.extend(trade(END-200+i,True,15,30+i) for i in range(6))
    trades.append(trade(END-180,False,10,50))
    return candles,trades
class TestScanner(unittest.TestCase):
    def f(self,c=None,t=None,r=100):
        a,b=fixture()
        return features(a if c is None else c,b if t is None else t,END,END+65,MINT,r)
    def test_strict(self):
        f=self.f()
        self.assertEqual(f["volume_sol5m"],100)
        self.assertEqual(f["prior_volume_sol5m"],160)
        self.assertAlmostEqual(f["buy_ratio15m"],14/15)
        self.assertAlmostEqual(f["imbalance5m"],.8)
        self.assertEqual(classify(f)[0],"V3_STRICT")
    def test_standard_and_threshold(self):
        f=self.f()
        f["volume_ratio"]=1
        self.assertEqual(classify(f)[0],"V2_STANDARD")
        f["volume_sol5m"]=VOLUME
        self.assertEqual(classify(f)[0],"FILTER_FAIL")
    def test_candle_gap_duplicate(self):
        c,_=fixture()
        for data in (c[:-1],c+[c[0]]):
            with self.assertRaises(Invalid):self.f(c=data)
    def test_open_candle_ignored(self):
        c,_=fixture()
        self.assertEqual(self.f(c=c+[[END,1,999,.1,1,1]])["pullback15m"],self.f()["pullback15m"])
    def test_cap_and_window(self):
        _,t=fixture()
        for rows in (t[1:],t+[trade(END+5,True,1,100+i) for i in range(300)]):
            with self.assertRaises(Invalid):self.f(t=rows)
    def test_wrong_direction_duplicate(self):
        _,t=fixture()
        with self.assertRaises(Invalid):self.f(t=t+[t[-1]])
        t[-1]["attributes"]["kind"]="buy"
        with self.assertRaises(Invalid):self.f(t=t)
    def test_missing_reserve(self):
        with self.assertRaises(Invalid):self.f(r=None)
    def test_stale(self):
        c,t=fixture()
        with self.assertRaises(Invalid):features(c,t,END,END+241,MINT,100)
    def test_output_empty(self):
        with tempfile.TemporaryDirectory() as d:
            with patch.dict("os.environ",{},clear=True):
                save({"calls":0,"selected":0,"strict":0,"standard_only":0,"wait":0,"errors":[]},[],[],Path(d))
            self.assertTrue((Path(d)/"candidates.csv").exists())
    def test_rate_stop(self):
        with patch.object(API,"get",side_effect=RateStop("429")) as get:
            report,rows,candidates=scan(2)
            self.assertEqual(get.call_count,1)
            self.assertFalse(candidates)
            self.assertEqual(report["errors"],["429"])
    def test_discovery_rank(self):
        a={"reserve_sol":100,"quote_price_usd":100,"discovery_volume5m_usd":10000}
        b={"reserve_sol":10,"quote_price_usd":100,"discovery_volume5m_usd":100000}
        self.assertGreater(discovery_rank(a),discovery_rank(b))
        self.assertGreater(discovery_rank({}),discovery_rank(b))
    def test_staged_scan(self):
        c,t=fixture()
        pool="22222222222222222222222222222222"
        item={"attributes":{"address":pool,"quote_token_balance":"100","volume_usd":{"m5":"10000"}},
              "relationships":{"base_token":{"data":{"id":"solana_"+MINT}},
                               "quote_token":{"data":{"id":"solana_"+SOL}}}}
        def fake(path,**kw):
            if path.endswith("/ohlcv/minute"):
                return {"data":{"attributes":{"ohlcv_list":c}}}
            if path.endswith("/trades"):
                return {"data":t}
            if path=="pools/"+pool:
                return {"data":item}
            return {"data":[item]}
        with patch("ml_scanner.scanner.time.time",return_value=END+95),patch.object(API,"get",side_effect=fake):
            report,rows,matches=scan(1,discovery_limit=3,chart_limit=1)
        self.assertEqual(report["raw_discovery"],3)
        self.assertEqual(report["discovery_duplicates"],2)
        self.assertEqual(report["chart_attempts"],1)
        self.assertEqual(report["full_attempts"],1)
        self.assertEqual(matches[0]["level"],"V3_STRICT")
        self.assertEqual(matches[0]["freshness_at_finish"],"WITHIN_240S")
    def test_chart_early_reject(self):
        c,t=fixture()
        c=[[r[0],1,1.01,.99,1,1] for r in c]
        pool="22222222222222222222222222222222"
        with patch("ml_scanner.scanner.time.time",return_value=END+95),patch.object(API,"get",return_value={"data":{"attributes":{"ohlcv_list":c}}}) as get:
            report,rows,matches=scan(1,[pool],chart_limit=1)
        self.assertEqual(get.call_count,1)
        self.assertEqual(report["full_attempts"],0)
        self.assertEqual(rows[0]["reason"],"pullback")
        self.assertFalse(matches)
if __name__=="__main__":
    unittest.main()
