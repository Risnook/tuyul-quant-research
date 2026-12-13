import unittest
from ml_scanner import entry_timing as t
from ml_scanner import scanner as core

END=1800000000
MINT="2"*32
def bars():
    return [[v,1,1.03,.95,1,1] for v in range(END-900,END,60)]
def trades():
    def trade(i,ts,buy,amount):
        return {"id":str(i),"attributes":{"block_timestamp":core.utc(ts),
            "from_token_address":core.SOL if buy else MINT,
            "to_token_address":MINT if buy else core.SOL,
            "from_token_amount":amount if buy else 1,
            "to_token_amount":1 if buy else amount,
            "kind":"buy" if buy else "sell"}}
    return [trade(0,END-901,True,1),trade(1,END-450,False,10),
            trade(2,END-120,False,2),trade(3,END-60,True,8),trade(4,END+1,True,1)]
class TimingTests(unittest.TestCase):
    def test_early_reversal_is_watch_only(self):
        b=bars()
        b[-1][4]=1.02
        r=t.timing(b,trades(),END,END+30,MINT)
        self.assertEqual(r["timing_phase"],"EARLY_REVERSAL")
        self.assertAlmostEqual(r["timing_seller_ratio"],.2)
        self.assertTrue(r["timing_seller_flag"])
        self.assertEqual(r["timing_status"],"WAIT")
        self.assertIsNone(r["timing_smart_flag"])
    def test_flat_close_is_not_seller_flag(self):
        r=t.timing(bars(),trades(),END,END+30,MINT)
        self.assertFalse(r["timing_seller_flag"])
        self.assertEqual(r["timing_phase"],"OBSERVING")
    def test_gap_and_cap_never_confirm(self):
        self.assertEqual(t.timing(bars()[1:],trades(),END,END+30,MINT)["timing_candle_status"],"INCOMPLETE")
        self.assertIsNone(t.timing(bars(),trades()*60,END,END+30,MINT)["timing_seller_flag"])
    def test_zero_prior_sell_is_unknown(self):
        r=t.timing(bars(),[x for x in trades() if x["id"]!="1"],END,END+30,MINT)
        self.assertIsNone(r["timing_seller_ratio"])
        self.assertIsNone(r["timing_seller_flag"])
    def test_anchor_floor_invalidates(self):
        b=bars()
        row={"status":"WATCH_PROVISIONAL"}
        t.anchor_evidence(row,b,END)
        self.assertAlmostEqual(row["anchor_floor_sol"],.95)
        t.check_anchor(row,b,END)
        self.assertEqual(row["anchor_status"],"FLOOR_HELD_OBSERVED_PATH")
        later=b+[[END,1,1,.8,.9,2]]
        t.check_anchor(row,later,END+60)
        self.assertEqual(row["anchor_status"],"ANCHOR_INVALIDATED")
    def test_stale_wait(self):
        r=t.mark_freshness({"timing_asof_utc":core.utc(END),"timing_reason":"test"},END+241)
        self.assertEqual(r["timing_freshness"],"STALE_OR_UNKNOWN")
        self.assertEqual(r["timing_status"],"WAIT")
    def test_watchlist_includes_ml_fail(self):
        row={"status":"FILTER_FAIL","reason":"pullback","activity_state":"ACTIVE_PROXY","discovery_volume5m_usd":100}
        self.assertGreater(t.refresh_priority(row),t.refresh_priority({"status":"WAIT"}))
    def test_retest_cannot_use_breakout_bar(self):
        b=bars()
        b[-2]=[END-120,1,1.10,.99,1.08,1]
        b[-1]=[END-60,1.08,1.11,1.07,1.09,1]
        r=t.timing(b,trades(),END,END+30,MINT)
        self.assertTrue(r["timing_breakout"])
        self.assertFalse(r["timing_retest"])
