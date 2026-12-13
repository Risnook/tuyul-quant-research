import unittest
from wallet_intelligence.engine import Client, Blocked, features, episodes, history, fit, signature, MINUTE, wallet_features

MINT = 'So11111111111111111111111111111111111111112'

class Fake:
    def __init__(self, pages): self.pages = iter(pages)
    def get(self, *args, **kwargs): return next(self.pages)

class Tests(unittest.TestCase):
    def test_signature(self):
        import base64, hmac, hashlib
        msg = b'2026-01-01T00:00:00.000ZGET/api/v6/test?a=1'
        self.assertEqual(signature('secret','2026-01-01T00:00:00.000Z','/api/v6/test?a=1'), base64.b64encode(hmac.digest(b'secret',msg,'sha256')).decode())
    def test_allowlist_and_budget(self):
        c = Client('a','b','c',0)
        with self.assertRaisesRegex(Blocked,'ENDPOINT_NOT_ALLOWED'): c.get('swap')
        with self.assertRaisesRegex(Blocked,'BUDGET_EXHAUSTED'): c.get('leaderboard/list')
    def test_missing_credentials(self):
        with self.assertRaisesRegex(Blocked,'MISSING_CREDENTIALS'): Client('','b','c')
    def test_history_cursor(self):
        f=Fake([{'transactionList':[{'a':1}], 'cursor':'next'}, {'transactionList':[{'a':2}], 'cursor':'0'}])
        self.assertEqual(history(f,MINT,0,1), ([{'a':1},{'a':2}], 'PAGINATION_ENDED'))
    def test_duplicate(self):
        f=Fake([{'transactionList':[{'a':1},{'a':1}], 'cursor':'0'}])
        self.assertEqual(history(f,MINT,0,1)[1],'DUPLICATE_AMBIGUOUS')
    def test_cap(self):
        f=Fake([{'transactionList':[{'a':i*100+j} for j in range(100)], 'cursor':str(i+1)} for i in range(10)])
        self.assertEqual(history(f,MINT,0,1)[1],'CAPPED')
    def test_features(self):
        bars=[[i*MINUTE,'1','2','.5','1','5','10','1'] for i in range(16)]
        self.assertEqual(features(bars,15*MINUTE), [.5,0.,0.,__import__('math').log1p(50),1.])
        self.assertIsNone(features(bars[1:],15*MINUTE))
        self.assertIsNone(features(bars+[bars[1]],15*MINUTE))
        bars[2][-1]='0'
        self.assertIsNone(features(bars,15*MINUTE))
    def test_episodes(self):
        def row(t,typ,amt,usd): return dict(tokenContractAddress=MINT,chainIndex='501',time=str(t),type=typ,amount=amt,valueUsd=usd)
        a=[row(1,'1','2','10'),row(2,'2','2','15'),row(3,'1','2','10')]
        closed,unknown=episodes(a,0,10)
        self.assertEqual((closed[0]['gross_return'],unknown),(.5,1))
        self.assertEqual(episodes(a+[row(4,'4','1','1')],0,10)[0],[])
        self.assertEqual(episodes(a[1:],0,10)[0],[])
    def test_wallet_features_past_only(self):
        batch=[dict(entry=0,exit=1,gross_return=.2),dict(entry=1,exit=2,gross_return=-.9),dict(entry=1,exit=3,gross_return=-.8)]
        self.assertEqual(wallet_features(batch,2)[1:3],[1.,.2])
        self.assertEqual(wallet_features(batch,0),[0.,0.,0.,0.])
    def test_training_purge(self):
        rows=[dict(entry=i,exit=i+2,gross_return=.2 if i%2 else -.1,x=[i%2,1,2,3,4]) for i in range(100)]
        r=fit(rows)
        self.assertEqual(r['status'],'EXPLORATORY_ONLY')
        self.assertEqual((r['train'],r['holdout'],r['purged']),(68,30,2))
        self.assertEqual(fit(rows[:2])['status'],'INSUFFICIENT_ROWS')

if __name__=='__main__': unittest.main()
