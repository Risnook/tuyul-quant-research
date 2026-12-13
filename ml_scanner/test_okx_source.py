import unittest
from ml_scanner import okx_source as o

MINT='GfU6MjnZagCCbfiaFbnAvVpC92D4rQntt6hHGTLypump'
WALLET='8Jx8AAHj86wbQgUTjGuj6GTTL5Ps3cqxKRTvpaJApump'
END=1800
class Fake:
    def __init__(self,pages): self.pages=iter(pages); self.requests=[]
    def get(self,endpoint,**params): self.requests.append((endpoint,params)); return next(self.pages)

def trade(i,ts,side='buy',amount='2'):
    return dict(id=str(i),time=str(ts*1000),chainIndex='501',tokenContractAddress=MINT,type=side,isFiltered='0',userAddress=WALLET,changedTokenInfo=[dict(tokenContractAddress=MINT,amount='1'),dict(tokenContractAddress=o.SOL,amount=amount)])

class Tests(unittest.TestCase):
    def test_discovery_dedup_chain(self):
        a=dict(chainIndex='501',tokenContractAddress=MINT)
        g=o.discovery(Fake([[a,a,dict(a,chainIndex='1')],[a]]),[])
        self.assertEqual(g['OKX_HOT_VOLUME_1'],[MINT])
    def test_sign(self):
        import hmac, hashlib, base64
        self.assertEqual(o.sign('s','t','/x?a=1'),base64.b64encode(hmac.new(b's',b'tGET/x?a=1',hashlib.sha256).digest()).decode())
    def test_missing_and_allowlist(self):
        c=o.Client(1,('', '', ''))
        with self.assertRaisesRegex(o.Unavailable,'MISSING_CREDENTIALS'): c.get('trades')
        with self.assertRaisesRegex(o.Unavailable,'ENDPOINT_NOT_ALLOWED'): c.get('swap')
    def test_budget(self):
        c=o.Client(1,('a','b','c'));c.calls=o.BUDGET
        with self.assertRaisesRegex(o.Unavailable,'REQUEST_BUDGET'): c.get('trades')
    def test_candle_gap_duplicate_open(self):
        rows=[[i*60000,'1','2','.5','1','1','1','1'] for i in range(15,30)]
        self.assertEqual(o.candle_proxy(rows,END),.5)
        self.assertIsNone(o.candle_proxy(rows[:-1],END))
        self.assertIsNone(o.candle_proxy(rows+[rows[0]],END))
        rows[0][-1]='0'; self.assertIsNone(o.candle_proxy(rows,END))
    def test_pagination_cursor_dedup(self):
        p=[trade(i,1800-i) for i in range(500)]
        f=Fake([p,[p[-1],trade(500,899)]])
        rows,status=o.trade_pages(f,MINT,END)
        self.assertEqual((len(rows),status),(501,'START_BOUNDARY_OBSERVED'))
        self.assertEqual(f.requests[1][1]['after'],'499')
    def test_conflicting_duplicate(self):
        p=[trade(i,1800-i) for i in range(500)]
        bad=dict(p[-1],type='sell')
        self.assertEqual(o.trade_pages(Fake([p,[bad]]),MINT,END)[1],'CONFLICTING_DUPLICATE')
    def test_cap_not_complete(self):
        p=[trade(i,1800-i//10) for i in range(1000)]
        self.assertEqual(o.trade_pages(Fake([p[:500],p[500:]]),MINT,END)[1],'PAGE_LIMIT')
    def test_flow_only_exact_legs(self):
        a=trade(1,1790); b=trade(2,1780,'sell','1'); c=trade(3,1400,'sell','4')
        bad=dict(a,changedTokenInfo=[dict(tokenContractAddress=MINT,amount='1')])
        s=o.flow_sample([a,b,c,bad],MINT,END,{WALLET})
        self.assertEqual((s['net_sol5m_sample'],s['sell_ratio_sample'],s['current_leaderboard_buyers5m_sample'],s['rejected_15m']),(1,.25,1,1))
        self.assertEqual(s['smart_proxy'],'SMART_PROXY_UNAVAILABLE')
        self.assertNotIn(WALLET,str(s))
    def test_diagnostic_does_not_mutate(self):
        r={'ca':MINT,'status':'WAIT','level':'NOT_CHECKED'}; before=dict(r)
        x=o.diagnose(Fake([[],[]]),r,END)
        self.assertEqual(r,before)
        self.assertEqual(x['pool_equivalence'],'UNVERIFIED')
        self.assertEqual(x['smart_proxy'],'SMART_PROXY_UNAVAILABLE')
        self.assertIsNone(x['flow']['net_sol5m_sample'])

if __name__=='__main__': unittest.main()
