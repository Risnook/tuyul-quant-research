import unittest
from unittest.mock import patch
from ml_scanner.multisource import *
class TestMulti(unittest.TestCase):
    def test_vault_layout(self):
        # Synthetic Pump pool with base mint all ones and WSOL bytes.
        def decode(s):
            n=0
            for ch in s:n=n*58+ALPH.index(ch)
            return n.to_bytes(32,"big")
        d=bytearray(203)
        d[:8]=discriminator("Pool")
        d[75:107]=decode(core.SOL)
        d[171:203]=bytes([2])*32
        a={"owner":PUMP,"data":[base64.b64encode(d).decode(),"base64"]}
        self.assertEqual(pool_vault(a,"1"*32),(b58(bytes([2])*32),PUMP))
        with self.assertRaises(Invalid):pool_vault(a,"2"*32)
        a["owner"]="unknown"
        with self.assertRaises(Invalid):pool_vault(a,"1"*32)
    def test_vault_amount(self):
        a={"owner":SPL,"data":{"parsed":{"info":{"mint":core.SOL,"state":"initialized","tokenAmount":{"decimals":9,"amount":"80000000000"}}}}}
        self.assertEqual(vault_amount(a),80)
        a["data"]["parsed"]["info"]["mint"]="wrong"
        with self.assertRaises(Invalid):vault_amount(a)
    def test_cache_and_stop(self):
        client=Client(DEX,0,2,time.monotonic()+90)
        with patch("ml_scanner.multisource.urlopen") as u:
            u.return_value.__enter__.return_value.read.return_value='{"ok":true}'
            self.assertEqual(client.call("/x",ttl=30),{"ok":True})
            client.call("/x",ttl=30)
            self.assertEqual(client.calls,1)
            self.assertEqual(client.hits,1)
            client.blocked="429"
            with self.assertRaises(RateStop):client.call("/x",ttl=30)
    def test_batch(self):
        self.assertEqual([len(x) for x in chunks(list(range(65)),30)],[30,30,5])
    def test_dex_not_reserve(self):
        x={"chainId":"solana","baseToken":{"address":"1"*32},"quoteToken":{"address":core.SOL},"pairAddress":"2"*32,"liquidity":{"quote":100}}
        p=dex_pair(x)
        self.assertEqual(p["discovery_quote_reserve_proxy"],100)
        self.assertNotIn("reserve_sol",p)
    def test_graduations(self):
        day="2027-01-15"
        ts=int(dt.datetime(2027,1,15,12,tzinfo=dt.timezone.utc).timestamp())
        a={"day":day,"complete":True,"count":2,"columns":["mint","ts"],"graduations":[["1"*32,ts-1],["2"*32,ts-2]]}
        self.assertEqual(graduation_seeds(a,day,ts),["1"*32,"2"*32])
        a["more"]=True
        with self.assertRaises(Invalid):graduation_seeds(a,day,ts)
    def test_rank_cap_proxy_not_gate(self):
        p={"dex":"pumpswap","discovery_quote_reserve_proxy":100,"discovery_volume5m_usd":20000,"discovery_buy5m":25,"discovery_sell5m":20}
        q=dict(p,discovery_buy5m=200)
        self.assertGreater(legacy_rank(p),legacy_rank(q))
        self.assertEqual(reversal_rank(p)["rank_components"]["flow_coverage_proxy"],5)
        self.assertEqual(reversal_rank(q)["rank_components"]["flow_coverage_proxy"],0)
        self.assertGreater(rank(q),rank(p)) # Buyer share can outweigh the soft coverage bonus.
    def test_mint_proxy_identity(self):
        mint="1"*32
        p={"ca":mint,"pool":canonical_pool(mint)}
        a={"mint":mint,"quote":"SOL","res":"1m","more":False,"candles":[[60000,1,1,1,1,5,2]]}
        self.assertEqual(pump_bars(a,p,900),[[60,1,1,1,1,5]])
        a["mint"]="wrong"
        with self.assertRaises(Invalid):pump_bars(a,p,900)
    def test_reversal_ranking(self):
        base={"dex":"pumpswap","discovery_quote_reserve_proxy":100,"discovery_buy5m":35,"discovery_sell5m":15}
        a=dict(base,discovery_volume5m_usd=15000,discovery_change1h=-30,discovery_change5m=4)
        b=dict(base,discovery_volume5m_usd=150000,discovery_change1h=45,discovery_change5m=20)
        self.assertGreater(rank(a),rank(b))
        self.assertAlmostEqual(reversal_rank(a)["rank_prior55m_return_pct"],100*(.7/1.04-1))
        self.assertEqual(reversal_rank({})["rank_score"],0)
        self.assertIn("h1",reversal_rank({})["rank_missing"])
    def test_rank_no_age_filter(self):
        p={"discovery_change1h":-25,"discovery_change5m":4}
        self.assertEqual(rank(dict(p,pair_created_ms=1)),rank(dict(p,pair_created_ms=9999999999999)))
    def test_shortlist_audit_and_control(self):
        p={str(i):{"ca":str(i),"pool":str(i),"discovery_change1h":-25 if i<8 else 40,"discovery_change5m":4,
                   "discovery_volume5m_usd":15000+i*100} for i in range(12)}
        p["duplicate"]=dict(p["0"],pool="duplicate")
        selected,audit=shortlist(p,10)
        self.assertEqual(len(audit),12)
        self.assertEqual(len({x["ca"] for x in selected}),10)
        self.assertEqual(sum(x["rank_lane"]=="LEGACY_CONTROL" for x in selected),2)
        self.assertEqual(sum(x["rank_status"]=="NOT_CHECKED" for x in audit),2)
        self.assertEqual(selected[4]["rank_lane"],"LEGACY_CONTROL")
        self.assertEqual(selected[9]["rank_lane"],"LEGACY_CONTROL")
    def test_manual_shortlist(self):
        p={"p":{"ca":"a","pool":"p"}}
        selected,audit=shortlist(p,1,manual=True)
        self.assertEqual(selected[0]["rank_lane"],"MANUAL")
        self.assertEqual(audit[0]["rank_status"],"SELECTED")
if __name__=="__main__":unittest.main()
