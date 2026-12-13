"""Offline regression tests for V1.5 discovery. No network or trading."""
import time
import unittest
from unittest.mock import Mock
from ml_scanner.multisource import (
    interleave_seeds, pair_age_bucket, activity_state, shortlist,
    gecko_discovery, discover, core, RateStop,
)

class TestActiveDiscoveryV15(unittest.TestCase):
    def test_interleave_dedup_and_backfill(self):
        self.assertEqual(interleave_seeds([["a","b","c"],["a","z"],["x"]],5),["a","z","x","b","c"])
        self.assertEqual(interleave_seeds([["a"],["b"]],1),["a"])
        self.assertEqual(interleave_seeds([["a"]],0),[])

    def test_age_proxy_no_upper_limit(self):
        now=1800000000
        for days,expected in [(0.5,"LT_1D"),(3,"1_7D"),(15,"7_30D"),(400,"GE_30D")]:
            self.assertEqual(pair_age_bucket({"pair_created_ms":(now-days*86400)*1000},now),expected)
        self.assertEqual(pair_age_bucket({},now),"UNKNOWN")
        self.assertEqual(pair_age_bucket({"pair_created_ms":(now+1)*1000},now),"UNKNOWN")

    def test_activity_zero_and_missing(self):
        active={"discovery_volume5m_usd":5000,"discovery_buy5m":2,"discovery_sell5m":1}
        self.assertEqual(activity_state(active),"ACTIVE_PROXY")
        self.assertEqual(activity_state(dict(active,discovery_volume5m_usd=0)),"INACTIVE_PROXY")
        self.assertEqual(activity_state(dict(active,discovery_buy5m=0,discovery_sell5m=0)),"INACTIVE_PROXY")
        self.assertEqual(activity_state(dict(active,discovery_sell5m=0)),"ACTIVE_PROXY")
        self.assertEqual(activity_state(dict(active,discovery_sell5m=None)),"UNKNOWN")
        self.assertEqual(activity_state({}),"UNKNOWN")

    def test_shortlist_diversity_control_and_manual(self):
        now=time.time()
        pools={}
        for i,days in enumerate([.1,.2,.3,.4,3,15,400,50]):
            pools[str(i)]={"ca":str(i),"pool":str(i),"pair_created_ms":(now-days*86400)*1000,
                "discovery_volume5m_usd":0 if i==7 else 20000,
                "discovery_buy5m":20,"discovery_sell5m":10,
                "discovery_change1h":-25,"discovery_change5m":4}
        selected,audit=shortlist(pools,5)
        self.assertEqual(len(selected),5)
        self.assertEqual(len({p["pair_age_bucket"] for p in selected}),4)
        self.assertEqual(sum(p["rank_lane"]=="LEGACY_CONTROL" for p in selected),1)
        self.assertNotIn("7",[p["ca"] for p in selected])
        self.assertEqual(next(p for p in audit if p["ca"]=="7")["rank_reason"],"INACTIVE_PROXY")
        self.assertEqual(shortlist({"7":pools["7"]},1,manual=True)[0][0]["ca"],"7")
        # Sparse cohorts backfill; no age exclusion or forced empty slots.
        picked,_=shortlist({"0":pools["0"],"1":pools["1"]},20)
        self.assertEqual(len(picked),2)

    def test_active_pool_precedes_inactive_duplicate(self):
        base={"ca":"mint","discovery_change1h":-25,"discovery_change5m":4}
        a=dict(base,pool="inactive",discovery_volume5m_usd=0,discovery_buy5m=1,discovery_sell5m=1)
        b=dict(base,pool="active",discovery_volume5m_usd=100,discovery_buy5m=1,discovery_sell5m=1)
        picked,audit=shortlist({"a":a,"b":b},2)
        self.assertEqual(len(audit),1)
        self.assertEqual(picked[0]["pool"],"active")

    def test_gecko_seeds_orientation(self):
        mint="1"*32
        valid={"relationships":{"base_token":{"data":{"id":"solana_"+mint}},
                                  "quote_token":{"data":{"id":"solana_"+core.SOL}}}}
        wrong={"relationships":{"base_token":{"data":{"id":"solana_"+mint}},
                                  "quote_token":{"data":{"id":"solana_"+"2"*32}}}}
        g=Mock(blocked=None)
        g.call.return_value={"data":[valid,valid,wrong,{}]}
        errors=[]
        groups=gecko_discovery(g,errors)
        self.assertEqual(len(groups),4)
        self.assertTrue(all(v==[mint] for v in groups.values()))
        self.assertEqual(errors,[])
        self.assertEqual(g.call.call_count,4)

    def test_gecko_rate_stop(self):
        g=Mock(blocked=None)
        def block(*a,**k):
            g.blocked="HTTP 429"
            raise RateStop(g.blocked)
        g.call.side_effect=block
        errors=[]
        self.assertEqual(gecko_discovery(g,errors),{})
        self.assertEqual(g.call.call_count,1)
        self.assertIn("429",errors[0])

    def test_manual_mints_and_source_coverage(self):
        manual="1"*32
        old="2"*32
        fresh="3"*32
        d=Mock(blocked=None)
        def call(path,**kwargs):
            if path.startswith("/tokens/v1/solana/"):
                mints=path.rsplit("/",1)[1].split(",")
                self.assertEqual(mints,[manual,fresh,old])
                return []
            if path.startswith("/latest/dex/search"):return {"pairs":[]}
            return []
        d.call.side_effect=call
        audit={}
        _,_,seeds=discover(d,3,[],[fresh],[],manual_mints=[manual],
                            source_groups={"OLDER":[old]},coverage=audit)
        self.assertEqual(seeds,3)
        self.assertEqual(audit["OLDER"]["selected_unique"],1)
        self.assertEqual(audit["MANUAL_MINTS"]["selected_unique"],1)

if __name__=="__main__":unittest.main()
