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
if __name__=="__main__":unittest.main()
