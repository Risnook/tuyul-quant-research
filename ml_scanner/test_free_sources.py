import unittest
import time
from unittest.mock import Mock
from urllib.error import HTTPError
from io import BytesIO
from ml_scanner import free_sources as f
from wallet_intelligence.free_pilot import episodes

W="So11111111111111111111111111111111111111112"
M="11111111111111111111111111111111"
S="1"*64
class Fake:
    def __init__(self,pages):self.pages=iter(pages)
    def request(self,*a,**k):return next(self.pages)

class Tests(unittest.TestCase):
    def test_address(self):
        self.assertTrue(f.address(W));self.assertFalse(f.address("bad"))
        self.assertTrue(f.signature(S))
    def test_block(self):
        c=f.Client("helius",2,time.monotonic()+30,"x");c.opener=Mock()
        c.opener.open.side_effect=HTTPError("https://hidden?api-key=x",403,"deny",{},BytesIO(b"secret"))
        for _ in range(2):
            with self.assertRaisesRegex(f.Blocked,"HTTP_403"):c.request("getSlot")
        self.assertEqual(c.calls,1)
        with self.assertRaisesRegex(f.Blocked,"ENDPOINT_NOT_ALLOWED"):c.request("sendTransaction")
    def test_made_allowlist(self):
        c=f.Client("madeonsol",1,time.monotonic()+30,"x")
        with self.assertRaisesRegex(f.Blocked,"ENDPOINT_NOT_ALLOWED"):c.request("/x402")
    def test_trade(self):
        r=dict(wallet_address=W,token_mint=M,tx_signature=S,action="buy",sol_amount=1,token_amount=2,traded_at="2026-01-01T00:00:00Z")
        self.assertEqual(f.trade(r)["amount"],2)
        self.assertEqual(f.seeds(Fake([{"trades":[r,r]}])),[M])
        self.assertIsNone(f.trade(dict(r,sol_amount="nan")))
    def test_no_cursor(self):
        r=dict(wallet_address=W,token_mint=M,tx_signature=S,action="buy",sol_amount=1,token_amount=2,traded_at="2026-01-01T00:00:00Z")
        self.assertEqual(f.wallet_feed(Fake([{"trades":[r]}]),W,0,2000000000000)[1],"CURSOR_MISSING_OR_STALLED")
    def test_pool_scope(self):
        r=f.pool_sample(Fake([[{"signature":S,"blockTime":1}]]),W)
        self.assertEqual(r["scope"],"POOL_ADDRESS_ACTIVITY_NOT_SWAP_FLOW")
        self.assertEqual(r["smart_proxy"],"SMART_PROXY_UNAVAILABLE")
    def test_episode(self):
        a=dict(wallet=W,mint=M,sig=S,side="buy",sol=2,amount=1,ts=1)
        b=dict(a,side="sell",sol=3,ts=2)
        out,u=episodes([a,b])
        self.assertEqual((out[0]["gross_return"],u),(.5,0))
        self.assertEqual(episodes([b]),([],1))
        self.assertEqual(episodes([a]),([],1))
    def test_tx_no_balance(self):
        self.assertEqual(f.tx_sample(Fake([None]),S,W,M),"TX_UNAVAILABLE")
    def test_no_secret_report(self):
        c=f.Client("madeonsol",1,time.monotonic()+30,"TOP_SECRET")
        self.assertNotIn("TOP_SECRET",str(c.report()))
