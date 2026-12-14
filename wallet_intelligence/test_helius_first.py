import copy
import time
import unittest
from unittest.mock import Mock, MagicMock
import json
from wallet_intelligence import helius_first as h
from ml_scanner import canonical_pool as cp
from ml_scanner import free_sources as fs

def addr(i):return cp.encode(bytes([i])*32)
W,M,B,Q,PB,PQ=[addr(i) for i in range(2,8)]
POOL=cp.pool(M)
def tx(i,side,pre,post,q,ts,fee=5000):
    sig=cp.encode(bytes([i])*64)
    ac=[W,B,Q,PB,PQ,POOL]
    disc=next(d for d,s in h.DISCS.items() if s==side)
    keys=[dict(pubkey=k,signer=k==W) for k in ac]
    ix=dict(programId=cp.SWAP,data=cp.encode(disc+b"\0"*16),accounts=[POOL,W,addr(8),M,cp.SOL,B,Q,PB,PQ,addr(9),addr(10),h.SPL])
    def bal(n):return dict(accountIndex=1,owner=W,mint=M,uiTokenAmount={"amount":str(n)})
    inner=dict(programId=h.SPL,parsed=dict(type="transfer",info=dict(source=Q if side=="buy" else PQ,destination=PQ if side=="buy" else Q,amount=str(q))))
    return dict(slot=i,blockTime=ts,transaction=dict(signatures=[sig],message=dict(accountKeys=keys,instructions=[ix])),
                meta=dict(err=None,fee=fee,preTokenBalances=[bal(pre)],postTokenBalances=[bal(post)],innerInstructions=[dict(index=0,instructions=[inner])]))
class Fake:
    def __init__(self,pages):self.pages=iter(pages);self.requests=[];self.calls=0;self.budget=65;self.deadline=time.monotonic()+100;self.blocked=None
    def request(self,*a):self.calls+=1;self.requests.append(a);return next(self.pages)
    def report(self):return {"calls":self.calls}

class Tests(unittest.TestCase):
    def test_direct_swap(self):
        r=h.swap(tx(1,"buy",0,10,1_000_000_000,10),W)
        self.assertEqual((r["side"],r["quote_lamports"],r["post"]),("buy",1_000_000_000,10))
    def test_fee_and_flat_to_flat(self):
        a=tx(1,"buy",0,10,1_000_000_000,10);b=tx(2,"sell",10,0,1_500_000_000,20)
        rs,c=h.reconstruct([a,b],W)
        self.assertEqual(len(rs),1);self.assertAlmostEqual(rs[0]["net_network_return"],.49999)
        self.assertEqual(rs[0]["net_lamports"],499990000)
    def test_partial_sell(self):
        a=tx(1,"buy",0,10,1000,10);b=tx(2,"sell",10,4,600,20)
        self.assertEqual(h.reconstruct([a,b],W)[1]["OPEN_AT_BOUNDARY"],1)
        self.assertEqual(h.reconstruct([a,b],W)[0],[])
    def test_preexisting_inventory(self):
        a=tx(1,"buy",5,10,1000,10);b=tx(2,"sell",10,0,1500,20)
        rs,c=h.reconstruct([a,b],W);self.assertEqual(rs,[]);self.assertGreater(c["OPENING_INVENTORY_UNKNOWN"],0)
    def test_transfer_invalidates(self):
        a=tx(1,"buy",0,10,1000,10);b=tx(2,"buy",10,12,100,15)
        b["transaction"]["message"]["instructions"]=[]
        c=tx(3,"sell",12,0,1500,20)
        rs,counts=h.reconstruct([a,b,c],W)
        self.assertEqual(rs,[]);self.assertEqual(counts["INVALIDATED_UNKNOWN"],1)
    def test_wrong_pool(self):
        a=tx(1,"buy",0,10,1000,10);a["transaction"]["message"]["instructions"][0]["accounts"][0]=addr(11)
        self.assertIsNone(h.safe_swap(a,W))
    def test_wrong_side_and_multiple(self):
        a=tx(1,"buy",10,0,1000,10);self.assertIsNone(h.safe_swap(a,W))
        b=tx(2,"buy",0,10,1000,10);b["transaction"]["message"]["instructions"]*=2
        self.assertIsNone(h.safe_swap(b,W))
    def test_history_pagination(self):
        a=tx(1,"buy",0,10,1000,10);b=tx(2,"sell",10,0,1500,20)
        f=Fake([{"data":[a],"paginationToken":"1:0"},{"data":[b],"paginationToken":None}])
        rows,status=h.history(f,W,0,30,limit=2)
        self.assertEqual((len(rows),status),(2,"WINDOW_RETURNED"))
        self.assertEqual(f.requests[1][1][1]["paginationToken"],"1:0")
        self.assertEqual(f.requests[0][1][1]["filters"]["tokenAccounts"],"balanceChanged")
    def test_cap_and_duplicate(self):
        a=tx(1,"buy",0,10,1000,10)
        self.assertEqual(h.history(Fake([{"data":[a]}]),W,0,30,limit=1)[1],"FULL_PAGE_NO_CURSOR")
        self.assertEqual(h.history(Fake([{"data":[a],"paginationToken":"1:0"},{"data":[a]}]),W,0,30)[1],"IDENTITY_OR_ORDER_UNKNOWN")
    def test_probe_helius_only(self):
        now=10*h.DAY
        t=tx(1,"buy",0,10,1000,now-120-7*h.DAY-60)
        f=Fake([123,{"data":[t],"paginationToken":"1:0"}])
        r=h.run(f,"probe",now,7)
        self.assertEqual(r["probe"],"PASS_HISTORY_SHAPE_ONLY")
        self.assertEqual(r["madeonsol"],"OFF")
        self.assertEqual(f.calls,2)
    def test_failed_tx_not_loss(self):
        a=tx(1,"buy",0,10,1000,10);a["meta"]["err"]={"bad":1}
        self.assertEqual(h.reconstruct([a],W),([],{"FAILED_TX_EXCLUDED":1,"OPEN_AT_BOUNDARY":0}))
    def test_no_future_discovery(self):
        a=tx(1,"buy",0,10,1000,10);f=Fake([{"data":[a]}])
        w,audit=h.discovery(f,0,30)
        self.assertEqual(w,[W]);self.assertEqual(f.requests[0][1][1]["filters"]["blockTime"],{"gte":0,"lt":30})

    def test_batch_seven_and_version(self):
        f=Fake([{"data":[]}])
        h.history(f,W,0,30)
        self.assertEqual(f.requests[0][1][1]["limit"],7)
        self.assertEqual(f.requests[0][1][1]["maxSupportedTransactionVersion"],1)
        with self.assertRaises(h.Bad):h.history(f,W,0,30,limit=8)
        a=tx(1,"buy",0,10,1000,10);a["version"]=1
        self.assertIsNotNone(h.safe_swap(a,W))
        a["version"]=2
        self.assertIsNone(h.safe_swap(a,W))
    def test_safe_rpc_error_diagnostic(self):
        c=fs.Client("helius",2,time.monotonic()+30,"secret");c.opener=MagicMock()
        c.opener.open.return_value.__enter__.return_value.read.return_value=json.dumps({"error":{"code":-32015,"message":"secret"}}).encode()
        with self.assertRaises(fs.Blocked):c.request("getSlot")
        self.assertEqual(c.report()["diagnostic"],{"kind":"RPC_ERROR","code":-32015})
        self.assertNotIn("secret",str(c.report()))
        with self.assertRaises(fs.Blocked):c.request("getSlot")
        self.assertEqual(c.calls,1)
    def test_history_client_cap(self):
        c=fs.Client("helius",2,time.monotonic()+30,"secret")
        with self.assertRaisesRegex(fs.Blocked,"HISTORY_QUERY_BUDGET"):c.request("getTransactionsForAddress",[W,{"limit":8,"transactionDetails":"full"}])
        self.assertEqual(c.calls,0)
    def test_standard_probe_only(self):
        a=tx(1,"buy",0,10,1000,10)
        f=Fake([123,[{"signature":a["transaction"]["signatures"][0]}],a])
        r=h.run(f,"probe_standard",10*h.DAY,7)
        self.assertEqual(r["standard_probe"]["decoded_identity"],1)
        self.assertEqual(r["feature_rows"],0)
        self.assertEqual(f.requests[1][1][1]["limit"],7)

    def test_cursor_reuses_pages_without_restarting(self):
        a=tx(1,"buy",0,10,1000,10);b=tx(2,"sell",10,0,1500,20)
        f=Fake([{"data":[a],"paginationToken":"1:0"},{"data":[b]}])
        q=h.HistoryCursor(W,0,30);q.step(f);q.step(f);q.step(f)
        self.assertEqual((q.status,len(q.rows),f.calls),("WINDOW_RETURNED",2,2))
        self.assertEqual(f.requests[1][1][1]["paginationToken"],"1:0")
    def test_invalid_page_atomic(self):
        a=tx(1,"buy",0,10,1000,10);b=tx(2,"sell",10,0,1500,20)
        f=Fake([{"data":[a],"paginationToken":"1:0"},{"data":[b,a]}])
        q=h.HistoryCursor(W,0,30);q.step(f);q.step(f)
        self.assertEqual((q.status,len(q.rows)),("IDENTITY_OR_ORDER_UNKNOWN",1))
    def test_discovery_deeper_than_two_pages(self):
        pages=[{"data":[tx(i,"buy",0,10,1000,i)],"paginationToken":str(i)+":0"} for i in range(12,0,-1)]
        f=Fake(pages);wallets,audit=h.discovery(f,0,30)
        self.assertEqual(wallets,[W]);self.assertEqual(audit["pages"],12)
        self.assertEqual(f.calls,12)
    def test_budget_reallocated_beyond_six_pages(self):
        pages=[{"data":[tx(i,"buy",0,10,1000,i)],"paginationToken":str(i)+":0"} for i in range(1,9)]
        pages.append({"data":[tx(9,"sell",10,0,1500,9)]})
        f=Fake(pages);f.budget=9
        q=h.adaptive_histories(f,[W],0,30)[0]
        self.assertEqual((q.pages,q.status,f.calls),(9,"WINDOW_RETURNED",9))
    def test_initial_round_and_completion_priority(self):
        a=tx(1,"buy",0,10,1000,10);b=tx(2,"buy",0,10,1000,20)
        c=tx(3,"buy",0,10,1000,30);d=tx(4,"buy",0,10,1000,70)
        f=Fake([{"data":[a],"paginationToken":"1:0"},{"data":[b],"paginationToken":"2:0"},
                {"data":[c],"paginationToken":"3:0"},{"data":[d],"paginationToken":"4:0"},{"data":[]}])
        f.budget=5
        q=h.adaptive_histories(f,[W,M],0,100)
        self.assertEqual([r[1][0] for r in f.requests],[W,M,W,M,M])
        self.assertEqual([x.status for x in q],["PARTIAL_BUDGET_EXHAUSTED","WINDOW_RETURNED"])
    def test_global_cap_even_with_larger_client_budget(self):
        f=Fake([{"data":[tx(i,"buy",0,10,1000,i)],"paginationToken":str(i)+":0"} for i in range(1,66)])
        f.budget=100
        q=h.adaptive_histories(f,[W],0,100)[0]
        self.assertEqual((f.calls,q.status),(65,"PARTIAL_BUDGET_EXHAUSTED"))
    def test_ambiguous_same_slot_excluded(self):
        a=tx(1,"buy",0,10,1000,10);b=tx(2,"sell",10,0,1500,10);b["slot"]=1
        rs,c=h.reconstruct([a,b],W)
        self.assertEqual(rs,[]);self.assertEqual(c["AMBIGUOUS_SLOT_ORDER"],2)
    def test_partial_history_not_training(self):
        now=10*h.DAY;start=now-120-7*h.DAY
        seed=tx(1,"buy",0,10,1000,start-1)
        a=tx(2,"buy",0,10,1000,start+1);b=tx(3,"sell",10,0,1500,start+2)
        f=Fake([123,{"data":[seed]},{"data":[a,b],"paginationToken":"3:0"}]);f.budget=3
        r=h.run(f,"pilot",now,7)
        self.assertEqual(r["observed_partial_window"]["episodes"],1)
        self.assertEqual(r["observed_complete_window"]["episodes"],0)
        self.assertEqual(r["feature_rows"],0)
        self.assertEqual(r["allocation"]["unspent_calls"],0)

if __name__=="__main__":unittest.main()
