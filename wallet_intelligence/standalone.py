"""Retrospective 15-minute supported-swap price proxy; no future outcome selection."""
from collections import Counter
from fractions import Fraction
from wallet_intelligence import helius_first as h

POLICY="HELIUS_DIRECT_SWAP_PRICE_PROXY_15_CLOSED_MINUTES_THEN_5M_BUYS"
FEATURE_SECONDS=900
ENTRY_SECONDS=300
MAX_WINDOWS=2000

def state_for(state):
    return state.setdefault("standalone",dict(next={},active=None,last_pool=None,windows=0,pages=0,results={}))

def pool_anchors(state):
    anchors={}
    for p in state["positions"]:
        if p.get("source","MARKET")!="MARKET":continue
        t=p["seed"]
        anchors.setdefault(t["pool"],t)
    return anchors

def evaluate(q,mint):
    """Only complete returned history; every successful row must be a supported swap.
    Effective quote/base execution prices include swap fees; not reserve spot prices.
    Raw base units cancel within one mint. No synthetic candles or inferred slot order.
    """
    if q.status!="WINDOW_RETURNED":return "HISTORY_"+q.status
    if q.start%60 or q.end-q.start!=FEATURE_SECONDS:return "INVALID_WINDOW"
    bars={};slots=set();seen=set();last=None
    for tx in q.rows:
        try:
            sig,slot,ts=h.tx_identity(tx)
            if not q.start<=ts<q.end or sig in seen or (last and (slot<last[0] or ts<last[1])):
                return "IDENTITY_OR_ORDER_UNKNOWN"
            seen.add(sig);last=(slot,ts)
            if tx["meta"]["err"] is not None:continue
            if slot in slots:return "AMBIGUOUS_SLOT_ORDER"
            slots.add(slot)
            _,keys=h.message(tx)
            t=h.safe_swap(tx,keys[0]["pubkey"])
            if not t or t["pool"]!=q.addr or t["mint"]!=mint:return "UNSUPPORTED_POOL_EVENT"
            delta=abs(t["post"]-t["pre"])
            if delta<=0 or t["quote_lamports"]<=0:return "PRICE_UNKNOWN"
            price=Fraction(t["quote_lamports"],delta)
            i=(ts-q.start)//60
            if i not in bars:bars[i]=[price,price,price,price,0]
            b=bars[i];b[1]=max(b[1],price);b[2]=min(b[2],price);b[3]=price;b[4]+=t["quote_lamports"]
        except (ValueError,KeyError,TypeError,IndexError,AttributeError,OverflowError,ZeroDivisionError):
            return "UNPARSED_POOL_EVENT"
    if set(bars)!=set(range(15)):return "GAP_15"
    peak=Fraction(0);dd=Fraction(0)
    for i in range(15):
        o,hi,lo,c,v=bars[i]
        if peak:dd=max(dd,1-lo/peak)
        peak=max(peak,hi);dd=max(dd,1-c/peak)
    vol=sum(bars[i][4] for i in range(10,15))
    if dd>=Fraction(3,10) and bars[14][3]<bars[4][3] and bars[14][3]>=bars[0][0]/5 and 100*10**9<=vol<1000*10**9:
        return "PRICE_ONLY"
    return "FILTERED_PRICE"

def audit(state):
    ss=state_for(state)
    return dict(source="HELIUS_ONLY",policy=POLICY,anchored_pools=len(pool_anchors(state)),
        windows=ss["windows"],pages=ss["pages"],cursor_pending=ss["active"] is not None,
        feature_results=ss["results"],limitations="SUPPORTED_EFFECTIVE_PRICE_PROXY_ONLY; RETURNED_HISTORY_NOT_CHAIN_COMPLETENESS; NO_MIGRATION_ANCHOR; NO_LIVE_AVAILABILITY")
