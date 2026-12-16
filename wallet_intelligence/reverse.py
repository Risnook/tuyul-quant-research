"""Collector SOL price-only pullback cohort import; retrospective, not live signals."""
import csv
from datetime import datetime
from collections import Counter
from pathlib import Path
from ml_scanner import canonical_pool as cp
from ml_scanner import free_sources as fs

MAX_FILE=4*1024*1024
MAX_WINDOWS=2000
ENTRY_SECONDS=300
REVERSE_PAGES_PER_RUN=18
POLICY="COLLECTOR_SOL_PRICE_ONLY_15_CLOSED_MINUTES_THEN_5M_BUYS; NO_EXIT_FILTER"

def timestamp(value):
    t=datetime.fromisoformat(value.replace("Z","+00:00"))
    if t.tzinfo is None or t.microsecond or t.utcoffset().total_seconds()!=0:raise ValueError("utc")
    return int(t.timestamp())

def reverse_state(state):
    return state.setdefault("reverse",dict(queue=[],done=[],active=None,pages=0,
        duplicates=0,import_status="NOT_IMPORTED",import_counts={}))

def ingest(state,path,cutoff,source_status="NOT_CONFIGURED"):
    """Read only feature-derived status, never minutes30, future prices or returns."""
    rs=reverse_state(state)
    if not path:
        rs["import_status"]=source_status;return
    counts=Counter();candidates={};bad=set()
    try:
        if Path(path).stat().st_size>MAX_FILE:raise ValueError("size")
        with open(path,newline="",encoding="utf-8-sig") as f:
            reader=csv.DictReader(f)
            if not {"mint","start_utc","minutes15","status"}.issubset(reader.fieldnames or []):
                raise ValueError("schema")
            records={}
            for row in reader:
                counts["rows"]+=1
                try:
                    mint=row["mint"];start=timestamp(row["start_utc"]);status=row["status"]
                    n=int(row["minutes15"])
                    if not fs.address(mint) or mint==cp.SOL or start%60 or not 0<=n<=15 or status not in ("PRICE_ONLY","FILTERED_PRICE","GAP_15"):
                        raise ValueError("row")
                    if (status=="GAP_15")!=(n<15):raise ValueError("inconsistent")
                    key=mint+":"+str(start)
                    if key in records and records[key]!=(status,n):bad.add(key)
                    records[key]=(status,n)
                    counts[status]+=1
                    if status!="PRICE_ONLY":continue
                    decision=start+900
                    if decision+ENTRY_SECONDS>cutoff:counts["not_yet_observable"]+=1;continue
                    pool=cp.pool(mint)
                    if state["pool"] and pool!=state["pool"]:counts["outside_pool"]+=1;continue
                    candidates[key]=dict(key=key,mint=mint,pool=pool,start=decision,end=decision+ENTRY_SECONDS)
                except (ValueError,TypeError,KeyError,OverflowError,AttributeError):counts["invalid_rows"]+=1
    except (OSError,ValueError,csv.Error,UnicodeError):
        rs["import_status"]="COLLECTOR_CSV_INVALID";rs["import_counts"]=dict(counts);return
    # Fail closed on conflicting duplicate or malformed rows rather than silently cherry-pick.
    if bad or counts["invalid_rows"]:
        rs["import_status"]="COLLECTOR_ROWS_INVALID";rs["import_counts"]=dict(counts,conflicting_keys=len(bad));return
    seen=set(rs["done"])|{x["key"] for x in rs["queue"]}
    if rs["active"]:seen.add(rs["active"]["candidate"]["key"])
    fresh=sorted((x for k,x in candidates.items() if k not in seen),key=lambda x:(x["start"],x["mint"]))
    room=max(0,MAX_WINDOWS-len(seen))
    rs["queue"].extend(fresh[:room]);counts["already_seen"]=len(candidates)-len(fresh)
    counts["queued_new"]=min(room,len(fresh));counts["capacity_unqueued"]=max(0,len(fresh)-room)
    rs["import_status"]="IMPORTED_RETROSPECTIVE_PRICE_ONLY";rs["import_counts"]=dict(counts)

def audit(state):
    rs=reverse_state(state)
    ps=[p for p in state["positions"] if p.get("source")=="PULLBACK"]
    cs=[c for c in state["cohorts"] if c.get("source")=="PULLBACK"]
    return dict(import_status=rs["import_status"],import_counts=rs["import_counts"],
        queued=len(rs["queue"]),active=rs["active"] is not None,windows=len(rs["done"]),pages=rs["pages"],
        duplicate_seeds_skipped=rs["duplicates"],positions=len(ps),wallets=len({p["seed"]["wallet"] for p in ps}),
        outcomes=dict(Counter(p["status"] for p in ps)),window_coverage=dict(Counter(c["coverage"] for c in cs)),
        policy="LEGACY_COLLECTOR_OR_HELIUS_STANDALONE; SEE_DISCOVERY_RULE",limitations="PRICE_PROXY; HISTORICAL_ONLY; NO_RECOVERY_OR_PNL_SELECTION; NOT_UNBIASED")
