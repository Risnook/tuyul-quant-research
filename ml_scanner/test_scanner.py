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
if __name__=="__main__":
    unittest.main()
