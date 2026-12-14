"""V1.3 Helius-first. Historical, read-only, conservative PumpSwap episode research."""
import argparse
import json
import re
import statistics
import time
from collections import Counter
from pathlib import Path
from ml_scanner import free_sources as fs
from ml_scanner import canonical_pool as cp
from wallet_intelligence.engine import fit, wallet_features

DAY=86400
PAGE=7
MAX_WALLETS=10
MAX_PAGES=6  # legacy history helper default; pilot uses shared adaptive budget
DISCOVERY_MIN_PAGES=4
DISCOVERY_MAX_PAGES=12
INITIAL_WALLET_PAGES=2
RPC_BUDGET=65
SPL="TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN22="TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
ATA="ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
COMPUTE="ComputeBudget111111111111111111111111111111"
SYSTEM="11111111111111111111111111111111"
DISCS={bytes([102,6,61,18,1,218,235,234]):"buy",
       bytes([198,46,21,82,180,217,232,112]):"buy",
       bytes([51,230,133,164,1,127,131,173]):"sell"}
class Bad(ValueError):pass

def uint(v):
    if type(v) is int and v>=0:return v
    if isinstance(v,str) and re.fullmatch(r"[0-9]{1,24}",v):return int(v)
    raise Bad("INVALID_INTEGER")

def decode58(value):
    if not isinstance(value,str) or len(value)>2048:raise Bad("BAD_DATA")
    n=0
    for c in value:n=n*58+fs.BASE58.index(c)
    return b"\0"*(len(value)-len(value.lstrip("1")))+n.to_bytes((n.bit_length()+7)//8,"big")

def tx_identity(tx):
    version=tx.get("version","legacy")
    if version!="legacy" and (type(version) is not int or version not in (0,1)):raise Bad("VERSION_UNKNOWN")
    sig=tx["transaction"]["signatures"][0]
    slot=tx["slot"];ts=tx["blockTime"]
    if not fs.signature(sig) or type(slot) is not int or type(ts) is not int:raise Bad("IDENTITY_UNKNOWN")
    return sig,slot,ts

class HistoryCursor:
    """One fixed query, resumable cursor; append only completely validated pages."""
    def __init__(self,addr,start,end,limit=PAGE,include_tokens=True,descending=False):
        if not fs.address(addr) or start>=end or not 1<=limit<=PAGE:raise Bad("INVALID_QUERY")
        self.addr=addr;self.start=start;self.end=end;self.limit=limit
        self.include_tokens=include_tokens;self.descending=descending
        self.rows=[];self.seen=set();self.cursors=set();self.cursor=None
        self.last_slot=None;self.last_time=None;self.pages=0;self.status="NOT_CHECKED"
    @property
    def pending(self):return self.status in ("NOT_CHECKED","PAGE_LIMIT_PARTIAL")
    @property
    def progress(self):
        if self.last_time is None:return 0.
        elapsed=self.end-self.last_time if self.descending else self.last_time-self.start
        return max(0.,min(1.,elapsed/(self.end-self.start)))
    def step(self,client):
        if not self.pending:return
        if client.blocked:self.status="PARTIAL_"+client.blocked;return
        if client.calls>=min(RPC_BUDGET,client.budget):
            self.status="PARTIAL_BUDGET_EXHAUSTED";return
        if time.monotonic()+11>=client.deadline:
            self.status="PARTIAL_DEADLINE";return
        opts={"transactionDetails":"full","encoding":"jsonParsed","maxSupportedTransactionVersion":1,
              "sortOrder":"desc" if self.descending else "asc","commitment":"finalized","limit":self.limit,
              "filters":{"blockTime":{"gte":self.start,"lt":self.end},"status":"any",
                         "tokenAccounts":"balanceChanged" if self.include_tokens else "none"}}
        if self.cursor:opts["paginationToken"]=self.cursor
        self.pages+=1
        try:data=client.request("getTransactionsForAddress",[self.addr,opts])
        except fs.Blocked as e:self.status="PARTIAL_"+str(e);return
        if not isinstance(data,dict) or not isinstance(data.get("data"),list) or len(data["data"])>self.limit:
            self.status="SCHEMA_UNKNOWN";return
        page=data["data"];seen=set();last_slot=self.last_slot;last_time=self.last_time
        try:
            for tx in page:
                sig,slot,ts=tx_identity(tx)
                if sig in self.seen or sig in seen or not self.start<=ts<self.end or (last_slot is not None and (slot>last_slot if self.descending else slot<last_slot)) or (last_time is not None and (ts>last_time if self.descending else ts<last_time)):
                    self.status="IDENTITY_OR_ORDER_UNKNOWN";return
                if not isinstance(tx.get("meta"),dict):self.status="META_UNKNOWN";return
                seen.add(sig);last_slot=slot;last_time=ts
        except (KeyError,TypeError,IndexError,ValueError,AttributeError):
            self.status="SCHEMA_UNKNOWN";return
        cursor=data.get("paginationToken")
        if cursor is not None and (not isinstance(cursor,str) or not re.fullmatch(r"\d+:\d+",cursor) or cursor in self.cursors):
            self.status="CURSOR_STALLED_OR_UNKNOWN";return
        if cursor is not None and not page:self.status="EMPTY_PAGE_WITH_CURSOR";return
        self.rows.extend(page);self.seen.update(seen);self.last_slot=last_slot;self.last_time=last_time
        if cursor is None:
            self.status="WINDOW_RETURNED" if len(page)<self.limit else "FULL_PAGE_NO_CURSOR"
        else:
            self.cursors.add(cursor);self.cursor=cursor;self.status="PAGE_LIMIT_PARTIAL"

def history(client,addr,start,end,pages=MAX_PAGES,limit=PAGE,include_tokens=True,descending=False):
    stream=HistoryCursor(addr,start,end,limit,include_tokens,descending)
    for _ in range(pages):
        if not stream.pending:break
        stream.step(client)
    return stream.rows,stream.status

def can_request(client):
    return not client.blocked and client.calls<min(RPC_BUDGET,client.budget) and time.monotonic()+11<client.deadline


def message(tx):
    msg=tx["transaction"]["message"]
    keys=msg["accountKeys"]
    if not isinstance(keys,list) or any(not isinstance(k,dict) or not fs.address(k.get("pubkey")) for k in keys):
        raise Bad("KEYS_UNKNOWN")
    if len({k["pubkey"] for k in keys})!=len(keys):raise Bad("DUP_KEYS")
    return msg,keys

def token_balances(tx,wallet):
    """Raw amount plus owner/account/mint metadata; missing owner is ambiguous."""
    _,keys=message(tx)
    result=[]
    for side in ("preTokenBalances","postTokenBalances"):
        rows=tx["meta"][side]
        if not isinstance(rows,list):raise Bad("TOKEN_BALANCES_UNKNOWN")
        values={}
        for row in rows:
            idx=uint(row["accountIndex"])
            if idx>=len(keys):raise Bad("ACCOUNT_INDEX")
            if not fs.address(row.get("owner")) or not fs.address(row.get("mint")):raise Bad("OWNER_UNKNOWN")
            if row["owner"]!=wallet:continue
            account=keys[idx]["pubkey"]
            if account in values:raise Bad("DUP_BALANCE")
            values[account]=(row["mint"],uint(row["uiTokenAmount"]["amount"]))
        result.append(values)
    for a in result[0].keys() & result[1].keys():
        if result[0][a][0]!=result[1][a][0]:raise Bad("MINT_CHANGED")
    return result

def changes(pre,post):
    return {a for a in pre.keys()|post.keys() if pre.get(a)!=post.get(a)}

def swap(tx,wallet):
    """Only one direct canonical PumpSwap instruction; exact account token amounts and inner WSOL transfers.
    Gross quote flow includes in-swap fees; network fee separately measured. No rent/tip adjustment.
    """
    meta=tx["meta"]
    if "err" not in meta or meta["err"] is not None:return None
    msg,keys=message(tx)
    if not keys or keys[0]["pubkey"]!=wallet or keys[0].get("signer") is not True:return None
    instructions=msg["instructions"]
    if not isinstance(instructions,list):raise Bad("INSTRUCTIONS_UNKNOWN")
    hits=[(i,x) for i,x in enumerate(instructions) if x.get("programId")==cp.SWAP]
    if len(hits)!=1:return None
    idx,ix=hits[0]
    side=DISCS.get(decode58(ix["data"])[:8])
    if side is None:return None
    a=ix["accounts"]
    if len(a)<12 or any(not fs.address(x) for x in a[:9]):return None
    pool,user,_,mint,quote,base_account,quote_account,pool_base,pool_quote=a[:9]
    if user!=wallet or mint==cp.SOL or quote!=cp.SOL or pool!=cp.pool(mint) or len({base_account,quote_account,pool_base,pool_quote})!=4:return None
    # No router/multiple swaps or arbitrary extra program calls.
    if any(x.get("programId") not in (cp.SWAP,COMPUTE,ATA,SYSTEM,SPL,TOKEN22) for x in instructions):return None
    pre,post=token_balances(tx,wallet)
    if base_account not in pre and base_account not in post:return None
    b0=pre.get(base_account,(mint,0));b1=post.get(base_account,(mint,0))
    if b0[0]!=mint or b1[0]!=mint:return None
    delta=b1[1]-b0[1]
    if (side=="buy" and delta<=0) or (side=="sell" and delta>=0):return None
    if changes(pre,post)-{base_account,quote_account}:return None
    # If another touched account for same mint exists, ownership scope is ambiguous.
    if any(k!=base_account and v[0]==mint for d in (pre,post) for k,v in d.items()):return None
    groups=meta["innerInstructions"]
    if not isinstance(groups,list):return None
    inner=[g["instructions"] for g in groups if g["index"]==idx]
    if len(inner)!=1:return None
    # WSOL quote account comes from the official IDL. Sum signed SPL transfers only within swap CPI.
    q=0;pool_transfer=False
    for j in inner[0]:
        parsed=j.get("parsed")
        if j.get("programId")!=SPL or not isinstance(parsed,dict):continue
        if parsed.get("type") not in ("transfer","transferChecked"):continue
        info=parsed["info"];src,dst=info["source"],info["destination"]
        if quote_account not in (src,dst):continue
        if src==dst or ("mint" in info and info["mint"]!=cp.SOL):return None
        amount=uint(info["amount"] if "amount" in info else info["tokenAmount"]["amount"])
        q+=amount if dst==quote_account else -amount
        if {src,dst}=={quote_account,pool_quote}:pool_transfer=True
    if not pool_transfer or (side=="buy" and q>=0) or (side=="sell" and q<=0):return None
    # Reject external token transfer into/out of the base or quote account in other instructions.
    other=list(x for i,x in enumerate(instructions) if i!=idx)
    for g in groups:
        if g["index"]!=idx:other.extend(g["instructions"])
    for x in other:
        parsed=x.get("parsed")
        if x.get("programId") in (SPL,TOKEN22) and isinstance(parsed,dict) and parsed.get("type") in ("transfer","transferChecked","mintTo","mintToChecked","burn","burnChecked"):
            info=parsed.get("info",{})
            if any(info.get(k) in (base_account,quote_account) for k in ("source","destination","account")):return None
    sig,slot,ts=tx_identity(tx)
    return dict(sig=sig,slot=slot,ts=ts*1000,mint=mint,pool=pool,account=base_account,
                pre=b0[1],post=b1[1],side=side,quote_lamports=abs(q),fee_lamports=uint(meta["fee"]))

def safe_swap(tx,wallet):
    try:return swap(tx,wallet)
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError):return None

def discovery(client,start,end,pool=None):
    # Pre-window only; selection is independent of subsequent outcomes.
    stream=HistoryCursor(pool or cp.SWAP,start,end,include_tokens=False,descending=True)
    wallets={};count=0;processed=0
    # At least four pages if available, up to twelve while under target.
    while stream.pending and stream.pages<DISCOVERY_MAX_PAGES and can_request(client):
        stream.step(client)
        for tx in stream.rows[processed:]:
            try:
                _,keys=message(tx)
                w=keys[0]["pubkey"]
                t=safe_swap(tx,w)
                if t and (pool is None or t["pool"]==pool):
                    count+=1;wallets.setdefault(w,None)
            except (ValueError,TypeError,KeyError,IndexError,AttributeError):continue
        processed=len(stream.rows)
        if stream.pages>=DISCOVERY_MIN_PAGES and len(wallets)>=MAX_WALLETS:break
    return list(wallets)[:MAX_WALLETS],{"source":"PRE_WINDOW_PUMPSWAP_SAMPLE","rows":len(stream.rows),"accepted_swaps":count,"unique_wallets_observed":len(wallets),"history_status":stream.status,"pages":stream.pages,"max_pages":DISCOVERY_MAX_PAGES}

def adaptive_histories(client,wallets,start,end):
    """Two initial pages each, then completion-first using coverage, never PnL."""
    streams=[HistoryCursor(w,start,end) for w in wallets]
    for _ in range(INITIAL_WALLET_PAGES):
        for stream in streams:
            if not can_request(client):break
            if stream.pending:stream.step(client)
    while can_request(client):
        pending=[(i,stream) for i,stream in enumerate(streams) if stream.pending]
        if not pending:break
        # Prefer estimated closeness to boundary; tie-break by fewer pages, then discovery order.
        # Completion status is still cursor exhaustion, NOT this heuristic.
        _,stream=max(pending,key=lambda x:(x[1].progress,-x[1].pages,-x[0]))
        stream.step(client)
    for stream in streams:
        if stream.pending:
            if client.blocked:stream.status="PARTIAL_"+client.blocked
            elif client.calls>=min(RPC_BUDGET,client.budget):stream.status="PARTIAL_BUDGET_EXHAUSTED"
            elif time.monotonic()+11>=client.deadline:stream.status="PARTIAL_DEADLINE"
    return streams


def reconstruct(rows,wallet):
    """Conservative observed token-account flat-to-flat episodes, never full wallet PnL."""
    active={};closed=[];counts=Counter()
    def invalidate(accounts):
        for a in list(accounts):
            if a in active:
                del active[a];counts["INVALIDATED_UNKNOWN"]+=1
    slot_counts=Counter(tx.get("slot") for tx in rows if isinstance(tx,dict))
    for tx in rows:
        try:
            meta=tx["meta"]
            if "err" not in meta:raise Bad("ERR_UNKNOWN")
            if meta["err"] is not None:
                counts["FAILED_TX_EXCLUDED"]+=1;continue
            pre,post=token_balances(tx,wallet)
            if slot_counts[tx.get("slot")]>1:
                # Without transaction index, do not infer ordering for multiple successful records in a slot.
                invalidate(changes(pre,post))
                counts["AMBIGUOUS_SLOT_ORDER"]+=1;continue
            changed=changes(pre,post)
            t=safe_swap(tx,wallet)
            if not t:
                invalidate(changed)
                counts["NON_SWAP_OR_UNSUPPORTED"]+=1;continue
            counts["SUPPORTED_SWAP"]+=1
            a=t["account"]
            invalidate(changed-{a})
            p=active.get(a)
            if p and (p["mint"]!=t["mint"] or p["pool"]!=t["pool"] or p["last"]!=t["pre"] or t["ts"]<p["entry"]):
                invalidate([a]);p=None
            if p is None:
                if t["side"]!="buy" or t["pre"]!=0:
                    counts["OPENING_INVENTORY_UNKNOWN"]+=1;continue
                p=active[a]=dict(mint=t["mint"],pool=t["pool"],entry=t["ts"],last=0,buy=0,sell=0,fee=0,legs=0)
            p["last"]=t["post"];p["fee"]+=t["fee_lamports"];p["legs"]+=1
            p["buy" if t["side"]=="buy" else "sell"]+=t["quote_lamports"]
            if t["post"]==0:
                if p["buy"]>0 and p["sell"]>0 and t["ts"]>p["entry"]:
                    closed.append(dict(entry=p["entry"],exit=t["ts"],mint=p["mint"],gross_return=(p["sell"]-p["buy"])/p["buy"],
                        net_network_return=(p["sell"]-p["buy"]-p["fee"])/p["buy"],net_lamports=p["sell"]-p["buy"]-p["fee"],legs=p["legs"]))
                else:counts["AMBIGUOUS_CLOSED_UNKNOWN"]+=1
                del active[a]
        except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError):
            invalidate(list(active));counts["UNPARSED_TX"]+=1
    counts["OPEN_AT_BOUNDARY"]=len(active)
    return closed,dict(counts)

def metrics(rs):
    v=[r["net_network_return"] for r in rs]
    lost=-sum(x for x in v if x<0)
    return dict(episodes=len(v),win_rate=sum(x>0 for x in v)/len(v) if v else None,
                expectancy=sum(v)/len(v) if v else None,pf=sum(x for x in v if x>0)/lost if lost else None,
                observed_net_sol=sum(r["net_lamports"] for r in rs)/1e9 if rs else None,
                median_holding_minutes=statistics.median((r["exit"]-r["entry"])/60000 for r in rs) if rs else None)

def run(client,mode,now,days,pool=None):
    end=now-120;start=end-days*DAY;seed_start=start-DAY
    report=dict(version="1.4",page_size=PAGE,status="NOT_VALIDATED",mode=mode,live=False,paper_signals=0,okx="OFF",madeonsol="OFF",
                smart_proxy="SMART_PROXY_UNAVAILABLE",as_of_unix=now,history_start_unix=start,history_end_unix=end,
                discovery_start_unix=seed_start,discovery_end_unix=start,providers={},wallets_selected=0,wallets_checked=0)
    coverage=Counter();counts=Counter();full=[];partial=[];features=[]
    try:
        slot=client.request("getSlot",[{"commitment":"finalized"}])
        if type(slot) is not int or slot<=0:raise fs.Blocked("SLOT_SCHEMA_UNKNOWN")
        report["rpc_probe"]="PASS"
        if mode=="probe":
            rows,status=history(client,pool or cp.SWAP,seed_start,start,pages=1,limit=PAGE,include_tokens=False,descending=True)
            report["history_probe"]={"status":status,"rows":len(rows)}
            if not rows or status not in ("WINDOW_RETURNED","PAGE_LIMIT_PARTIAL","FULL_PAGE_NO_CURSOR"):raise fs.Blocked("HISTORY_PROBE_INCOMPLETE")
            report["probe"]="PASS_HISTORY_SHAPE_ONLY"
        elif mode=="probe_standard":
            # Explicit manual diagnostic only: recent address signatures, not historical window coverage.
            raw=client.request("getSignaturesForAddress",[pool or cp.SWAP,{"limit":PAGE,"commitment":"finalized"}])
            if not isinstance(raw,list) or not 0<len(raw)<=PAGE:raise fs.Blocked("STANDARD_SIGNATURES_UNAVAILABLE")
            checked=0
            for r in raw:
                if not isinstance(r,dict) or not fs.signature(r.get("signature")):raise fs.Blocked("STANDARD_SIGNATURE_SCHEMA_UNKNOWN")
                tx=client.request("getTransaction",[r["signature"],{"encoding":"jsonParsed","maxSupportedTransactionVersion":1,"commitment":"finalized"}])
                if not isinstance(tx,dict):continue
                try:
                    sig,_,_=tx_identity(tx)
                    if sig==r["signature"] and isinstance(tx.get("meta"),dict):checked+=1
                except (ValueError,TypeError,KeyError,IndexError,AttributeError):continue
            report["standard_probe"]={"signatures":len(raw),"decoded_identity":checked,"scope":"RECENT_ADDRESS_ONLY_NOT_WALLET_HISTORY"}
            if not checked:raise fs.Blocked("STANDARD_PROBE_INCOMPLETE")
        else:
            wallets,audit=discovery(client,seed_start,start,pool)
            report["discovery"]=audit;report["wallets_selected"]=len(wallets)
            streams=adaptive_histories(client,wallets,start,end)
            report["allocation"]={"policy":"INITIAL_TWO_PAGES_THEN_COMPLETION_FIRST","discovery_pages":audit["pages"],
                "wallet_pages":sum(q.pages for q in streams),"unspent_calls":max(0,min(RPC_BUDGET,client.budget)-client.calls),
                "wallets_not_checked":sum(q.pages==0 for q in streams),
                "wallet_windows":[{"ordinal":i+1,"pages":q.pages,"rows":len(q.rows),"status":q.status,
                    "first_unix":q.rows[0]["blockTime"] if q.rows else None,"last_unix":q.rows[-1]["blockTime"] if q.rows else None,
                    "boundary_progress_proxy":round(q.progress,4)} for i,q in enumerate(streams)]}
            for q in streams:
                coverage[q.status]+=1
                if not q.pages:continue
                report["wallets_checked"]+=1
                rows,status=q.rows,q.status
                batch,c=reconstruct(rows,q.addr);counts.update(c)
                # Entire bounded history returned is still provider evidence, not proof of all holdings.
                if status=="WINDOW_RETURNED" and not c.get("UNPARSED_TX") and not c.get("AMBIGUOUS_SLOT_ORDER"):
                    full.extend(batch)
                    for r in batch:
                        x=wallet_features(batch,r["entry"])
                        if x[0]>0:features.append(dict(entry=r["entry"],exit=r["exit"],gross_return=r["net_network_return"],x=x))
                else:partial.extend(batch)
            if client.blocked:report["blocker"]=client.blocked
            elif not wallets:report["blocker"]="NO_SUPPORTED_DISCOVERY_SAMPLE"
    except fs.Blocked as e:report["blocker"]=str(e)
    report.update(history_coverage=dict(coverage),event_counts=dict(counts),observed_complete_window=metrics(full),
        observed_partial_window=metrics(partial),feature_rows=len(features),research=fit(features),
        model_scope="PRIOR_WALLET_FEATURES_ONLY_NETWORK_FEE_ADJUSTED_NOT_EXECUTABLE",
        providers={"helius":client.report()},max_estimated_credits=1+10*(RPC_BUDGET-1),
        validation="NO_INDEPENDENT_HOLDOUT_NO_MTM_DD_NO_EXECUTION")
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--mode",choices=["probe","pilot","probe_standard"],default="probe")
    p.add_argument("--days",type=int,choices=[1,7,30],default=7)
    p.add_argument("--pool",default="")
    args=p.parse_args()
    if args.pool and not fs.address(args.pool):p.error("invalid pool")
    report=run(fs.Client("helius",RPC_BUDGET,time.monotonic()+660),args.mode,int(time.time()),args.days,args.pool or None)
    out=Path("wallet_intelligence_out");out.mkdir(exist_ok=True)
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,indent=2,allow_nan=False))
    if "blocker" in report:raise SystemExit(2)

if __name__=="__main__":main()
