"""V1.5: fixed historical entry cohorts and resumable token-account lifecycle research.
No orders, no wallet ranking by subsequent outcomes, no smart proxy substitution.
"""
import argparse
import hashlib
import hmac
import json
import os
import secrets
import statistics
import subprocess
import time
from collections import Counter
from pathlib import Path
from ml_scanner import free_sources as fs
from ml_scanner import canonical_pool as cp
from wallet_intelligence import helius_first as h
from wallet_intelligence.engine import fit, wallet_features

SCHEMA=1
DISCOVERY_PAGES=12
COHORT_SECONDS=3600
MAX_ENTRIES=10
MAX_PENDING=60
MAX_POSITIONS=2000
MAX_BYTES=32*1024*1024
MAGIC=b"TUYUL-WALLET-V15\x00"
TERMINAL={"CLOSED","UNKNOWN"}

def keys(secret):
    if not secret:raise h.Bad("CHECKPOINT_KEY_MISSING")
    root=hmac.digest(b"TUYUL-v15-checkpoint-2026",secret.encode(),"sha256")
    return hmac.digest(root,b"encryption","sha256"),hmac.digest(root,b"authentication","sha256")

def crypt(data,key,nonce):
    # OpenSSL AES-256-CTR; independent HMAC key authenticates the entire envelope.
    # Key is never printed; isolated ephemeral runner only.
    try:
        p=subprocess.run(["openssl","enc","-aes-256-ctr","-K",key.hex(),"-iv",nonce.hex()],
                         input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,timeout=30)
    except (OSError,subprocess.SubprocessError):raise h.Bad("CHECKPOINT_CRYPTO_FAILED") from None
    return p.stdout

def save(state,path,secret):
    raw=json.dumps(state,separators=(",",":"),allow_nan=False).encode()
    if len(raw)>MAX_BYTES:raise h.Bad("CHECKPOINT_CAPACITY_EXHAUSTED")
    ek,mk=keys(secret);nonce=secrets.token_bytes(16)
    body=MAGIC+nonce+crypt(raw,ek,nonce)
    blob=body+hmac.digest(mk,body,"sha256")
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp");tmp.write_bytes(blob);os.replace(tmp,path)

def load(path,secret):
    path=Path(path)
    if path.stat().st_size>MAX_BYTES+len(MAGIC)+48:raise h.Bad("CHECKPOINT_TOO_LARGE")
    blob=path.read_bytes()
    if not blob.startswith(MAGIC) or len(blob)<len(MAGIC)+48:raise h.Bad("CHECKPOINT_FORMAT")
    ek,mk=keys(secret);body,tag=blob[:-32],blob[-32:]
    if not hmac.compare_digest(hmac.digest(mk,body,"sha256"),tag):raise h.Bad("CHECKPOINT_AUTH_FAILED")
    n=len(MAGIC);raw=crypt(body[n+16:],ek,body[n:n+16])
    try:state=json.loads(raw)
    except (ValueError,UnicodeError):raise h.Bad("CHECKPOINT_JSON") from None
    if not isinstance(state,dict) or state.get("schema")!=SCHEMA:raise h.Bad("CHECKPOINT_SCHEMA")
    return state

def pack(q):
    return {k:v for k,v in vars(q).items() if k not in ("seen","cursors")} | {"cursors":sorted(q.cursors)}

def unpack(s):
    q=h.HistoryCursor(s["addr"],s["start"],s["end"],s["limit"],s["include_tokens"],s["descending"])
    if q.limit!=h.PAGE:raise h.Bad("CHECKPOINT_BATCH")
    q.rows=s["rows"];q.seen={h.tx_identity(tx)[0] for tx in q.rows}
    if len(q.rows)!=len(q.seen):raise h.Bad("CHECKPOINT_DUPLICATE")
    q.cursors=set(s["cursors"]);q.cursor=s["cursor"]
    q.last_slot=s["last_slot"];q.last_time=s["last_time"];q.pages=s["pages"];q.status=s["status"]
    return q

def resumeable(q):
    # A manual later run may continue a provider-stopped cursor, never retry within same run.
    if q.status.startswith("PARTIAL_"):
        q.status="PAGE_LIMIT_PARTIAL" if q.cursor else "NOT_CHECKED"
    return q

def seed(tx,pool=None):
    try:
        _,ks=h.message(tx);w=ks[0]["pubkey"]
        t=h.safe_swap(tx,w)
        if not t or t["side"]!="buy" or t["pre"]!=0 or (pool and t["pool"]!=pool):return None
        # Zero must be explicit, or the token account must have no pre-existing lamports
        # and a post owner/mint balance. Absence of token metadata alone is not zero.
        pre,post=h.token_balances(tx,w);a=t["account"]
        if a not in post:return None
        if a not in pre:
            idx=next(i for i,k in enumerate(ks) if k["pubkey"]==a)
            if h.uint(tx["meta"]["preBalances"][idx])!=0:return None
        return dict(t,wallet=w)
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,StopIteration):return None

def new_state(now,days,pool):
    # Fixed disjoint entry hour; days is historical offset, not holding period.
    end=((now-120)//COHORT_SECONDS)*COHORT_SECONDS-days*h.DAY
    return dict(schema=SCHEMA,pool=pool,days=days,next_start=end-COHORT_SECONDS,
                discovery=None,cohorts=[],positions=[],rr=0,runs=0)

def position(t,cohort):
    return dict(seed=t,cohort=cohort,status="PENDING",reason="AWAIT_ACCOUNT_HISTORY",
                cursor=None,next_start=t["ts"]//1000,started=False,last=t["pre"],
                buy=0,sell=0,fee=0,legs=0,entry=t["ts"],last_slot=None,pages=0)

def advance_discovery(state,client,cutoff):
    pending=sum(p["status"] not in TERMINAL for p in state["positions"])
    if state["discovery"] is None:
        start=state["next_start"];end=start+COHORT_SECONDS
        if pending>=MAX_PENDING or len(state["positions"])>=MAX_POSITIONS-MAX_ENTRIES or end>cutoff:return
        q=h.HistoryCursor(state["pool"] or cp.SWAP,start,end,include_tokens=False,descending=False)
    else:q=resumeable(unpack(state["discovery"]))
    while q.pending and q.pages<DISCOVERY_PAGES and h.can_request(client):
        q.step(client)
    if q.status.startswith("PARTIAL_") or (q.pending and q.pages<DISCOVERY_PAGES):
        state["discovery"]=pack(q);return
    # No malformed pages become a cohort. Keep failure visible, require operator review.
    if q.status not in ("WINDOW_RETURNED","PAGE_LIMIT_PARTIAL","FULL_PAGE_NO_CURSOR"):
        state["discovery"]=pack(q);return
    all_seeds=[];seen={p["seed"]["sig"] for p in state["positions"]}
    for tx in q.rows:
        t=seed(tx,state["pool"])
        if t and t["sig"] not in seen:
            all_seeds.append(t);seen.add(t["sig"])
    cid=len(state["cohorts"])
    chosen=all_seeds[:MAX_ENTRIES]
    state["positions"].extend(position(t,cid) for t in chosen)
    state["cohorts"].append(dict(start=q.start,end=q.end,rows=len(q.rows),pages=q.pages,
        eligible=len(all_seeds),selected=len(chosen),not_selected=len(all_seeds)-len(chosen),coverage=q.status))
    state["next_start"]=q.end;state["discovery"]=None

def unknown(p,why):
    p["status"]="UNKNOWN";p["reason"]=why;p["cursor"]=None

def apply_segment(p,q):
    """Process only a fully returned chronological account segment.
    Do not infer order within a slot or pretend a missing seed/inventory is zero.
    """
    if q.status!="WINDOW_RETURNED":raise h.Bad("SEGMENT_NOT_COMPLETE")
    t0=p["seed"];a=t0["account"];w=t0["wallet"]
    rows=q.rows;slots=Counter(tx["slot"] for tx in rows)
    for tx in rows:
        try:
            sig,slot,ts=h.tx_identity(tx)
            if not p["started"] and slot<t0["slot"]:continue
            if slots[slot]>1:
                unknown(p,"AMBIGUOUS_SLOT_ORDER");return
            if p["last_slot"] is not None and slot<=p["last_slot"]:
                unknown(p,"NON_MONOTONE_SEGMENT");return
            p["last_slot"]=slot
            if tx["meta"]["err"] is not None:
                if not p["started"]:unknown(p,"SEED_NOT_RECONCILED");return
                continue
            if not p["started"]:
                t=seed(tx)
                if sig!=t0["sig"] or t!=t0:
                    unknown(p,"SEED_NOT_RECONCILED");return
                p["started"]=True
            else:t=h.safe_swap(tx,w)
            pre,post=h.token_balances(tx,w)
            if t and t["account"]==a and t["mint"]==t0["mint"] and t["pool"]==t0["pool"]:
                if t["pre"]!=p["last"]:
                    unknown(p,"INVENTORY_DISCONTINUITY");return
                # Missing post balance only accepted if account is demonstrably closed.
                if a not in post:
                    _,ks=h.message(tx);idx=next(i for i,k in enumerate(ks) if k["pubkey"]==a)
                    if h.uint(tx["meta"]["postBalances"][idx])!=0:
                        unknown(p,"POST_BALANCE_UNKNOWN");return
                p["last"]=t["post"];p["fee"]+=t["fee_lamports"];p["legs"]+=1
                p["buy" if t["side"]=="buy" else "sell"]+=t["quote_lamports"]
                if p["last"]==0:
                    if p["buy"]<=0 or p["sell"]<=0 or ts*1000<=p["entry"]:
                        unknown(p,"AMBIGUOUS_CLOSE");return
                    p["status"]="CLOSED";p["reason"]="ACCOUNT_FLAT_TO_FLAT"
                    p["result"]=dict(entry=p["entry"],exit=ts*1000,mint=t0["mint"],
                        gross_return=(p["sell"]-p["buy"])/p["buy"],
                        net_network_return=(p["sell"]-p["buy"]-p["fee"])/p["buy"],
                        net_lamports=p["sell"]-p["buy"]-p["fee"],legs=p["legs"])
                    p["cursor"]=None;return
            else:
                # Account is the RPC query subject. Any uncertain balance/ownership or
                # non-supported mutation invalidates its cost basis.
                expected=(t0["mint"],p["last"])
                if pre.get(a)!=expected or post.get(a)!=expected:
                    unknown(p,"NON_SWAP_OR_ACCOUNT_CHANGE");return
        except (KeyError,TypeError,ValueError,IndexError,AttributeError,StopIteration,OverflowError):
            unknown(p,"UNPARSED_ACCOUNT_EVENT");return
    if not p["started"]:
        unknown(p,"SEED_NOT_FOUND");return
    p["next_start"]=q.end;p["cursor"]=None;p["status"]="OPEN";p["reason"]="OPEN_AT_OBSERVATION_BOUNDARY"

def next_page(p,client,cutoff):
    if p["status"] in TERMINAL:return
    if p["cursor"] is None:
        if p["next_start"]>=cutoff:return
        q=h.HistoryCursor(p["seed"]["account"],p["next_start"],cutoff,include_tokens=False,descending=False)
    else:q=resumeable(unpack(p["cursor"]))
    q.step(client);p["pages"]+=1
    if q.status=="WINDOW_RETURNED":apply_segment(p,q)
    elif q.status=="PAGE_LIMIT_PARTIAL" or q.status.startswith("PARTIAL_"):
        p["cursor"]=pack(q);p["reason"]="HISTORY_PENDING"
    else:unknown(p,"HISTORY_"+q.status)

def work_positions(state,client,cutoff):
    positions=state["positions"];n=len(positions)
    if not n:return
    while h.can_request(client):
        eligible=[i for i in range(n) if positions[i]["status"] not in TERMINAL and
                  (positions[i]["cursor"] is not None or positions[i]["next_start"]<cutoff)]
        if not eligible:break
        i=min(eligible,key=lambda j:(j-state["rr"])%n)
        before=client.calls;next_page(positions[i],client,cutoff);state["rr"]=(i+1)%n
        if client.calls==before:break

def summarize(state,client,now):
    ps=state["positions"];counts=Counter(p["status"] for p in ps)
    closed=[p for p in ps if p["status"]=="CLOSED"]
    # No winner-only discovery, outcomes remain in denominator; prior completed
    # observations strictly before entry, using only same-wallet cohort evidence.
    by_wallet={}
    for p in closed:by_wallet.setdefault(p["seed"]["wallet"],[]).append(p["result"])
    features=[]
    for batch in by_wallet.values():
        for r in batch:
            x=wallet_features(batch,r["entry"])
            if x[0]>0:features.append(dict(entry=r["entry"],exit=r["exit"],gross_return=r["net_network_return"],x=x))
    # Training is deliberately gated while follow-up is censored or unknown.
    # A model on closed-only outcomes could learn easy-to-close positions instead of edge.
    if counts["OPEN"] or counts["PENDING"] or counts["UNKNOWN"]:
        research={"status":"CENSORED_OR_UNKNOWN_COHORTS","rows":len(features),"trained":False}
    else:research=fit(features)
    return dict(version="1.5",status="NOT_VALIDATED",live=False,paper_signals=0,smart_proxy="SMART_PROXY_UNAVAILABLE",
        okx="OFF",madeonsol="OFF",page_size=h.PAGE,budget=h.RPC_BUDGET,as_of_unix=now,
        checkpoint_runs=state["runs"],cohorts=len(state["cohorts"]),cohort_audit=state["cohorts"],
        discovery_pending=state["discovery"] is not None,
        discovery_status=state["discovery"]["status"] if state["discovery"] else None,
        selected_positions=len(ps),unique_wallets=len({p["seed"]["wallet"] for p in ps}),
        outcomes=dict(counts),reasons=dict(Counter(p["reason"] for p in ps)),
        account_history_pages=sum(p["pages"] for p in ps),observed_closed=h.metrics([p["result"] for p in closed]),
        feature_rows=len(features),research=research,providers={"helius":client.report()},
        model_scope="SAMPLED_ACCOUNT_LIFECYCLES_PRIOR_CLOSED_WALLET_FEATURES_ONLY",
        validation="NO_INDEPENDENT_HOLDOUT_NO_EXECUTABLE_FILLS_NO_MTM_DD",
        selection_limits="FIXED_HOUR_ASCENDING_FIRST_10_SUPPORTED_ZERO_BALANCE_BUYS; NOT_WHOLE_MARKET",
        max_estimated_credits=641)

def run(state,client,now):
    cutoff=now-120
    try:
        slot=client.request("getSlot",[{"commitment":"finalized"}])
        if type(slot) is not int or slot<=0:raise fs.Blocked("SLOT_SCHEMA_UNKNOWN")
        advance_discovery(state,client,cutoff)
        work_positions(state,client,cutoff)
        blocker=client.blocked
    except fs.Blocked as e:blocker=str(e)
    state["runs"]+=1;report=summarize(state,client,now)
    if blocker:report["blocker"]=blocker
    if state["discovery"] and not (state["discovery"]["status"].startswith("PARTIAL_") or state["discovery"]["status"] in ("NOT_CHECKED","PAGE_LIMIT_PARTIAL")):
        report["blocker"]="DISCOVERY_"+state["discovery"]["status"]
    if len(state["positions"])>=MAX_POSITIONS-MAX_ENTRIES:report["capacity_notice"]="CHECKPOINT_POSITION_CAP_NEAR"
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--days",type=int,choices=[1,7,30],default=1)
    p.add_argument("--pool",default="")
    p.add_argument("--restore",default="")
    p.add_argument("--checkpoint",default="wallet_checkpoint/state.enc")
    args=p.parse_args()
    if args.pool and not fs.address(args.pool):p.error("invalid pool")
    secret=os.environ.get("HELIUS_API_KEY","")
    now=int(time.time())
    try:
        if not secret:raise h.Bad("MISSING_CREDENTIALS")
        state=load(args.restore,secret) if args.restore else new_state(now,args.days,args.pool or None)
        if state["pool"]!=(args.pool or None) or state["days"]!=args.days:raise h.Bad("CHECKPOINT_QUERY_MISMATCH")
        report=run(state,fs.Client("helius",h.RPC_BUDGET,time.monotonic()+660),now)
        save(state,args.checkpoint,secret)
        report["checkpoint"]="SAVED_ENCRYPTED"
        report["resumed"]=bool(args.restore)
    except (h.Bad,OSError,KeyError,TypeError,ValueError):
        # Do not emit exception text that might contain raw checkpoint data or secrets.
        report=dict(version="1.5",status="NOT_VALIDATED",live=False,checkpoint="NOT_SAVED",blocker="CHECKPOINT_OR_STATE_ERROR")
    out=Path("wallet_intelligence_out");out.mkdir(exist_ok=True)
    (out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,indent=2,allow_nan=False))
    if "blocker" in report:raise SystemExit(2)

if __name__=="__main__":main()
