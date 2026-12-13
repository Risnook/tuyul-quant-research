"""V1.6 research-only timing overlay. Never authorizes an entry."""
from ml_scanner import scanner as core

PHASE_ORDER={"CONFIRMED_REVERSAL":3,"ACCUMULATION":2,"EARLY_REVERSAL":1,
             "OBSERVING":0,"NOT_CHECKED":0}

def observed_flow(trades,end,now,mint):
    """Diagnostics only, including capped data. Never infer completeness from cap."""
    if not trades:raise core.Invalid("empty trades")
    seen=set()
    times=[]
    buy=sell=previous=0.
    for row in trades:
        a=row["attributes"]
        ident=row.get("id")
        if not ident or ident in seen:raise core.Invalid("missing/duplicate trade ID")
        seen.add(ident)
        t=core.timestamp(a["block_timestamp"])
        if t>now+5:raise core.Invalid("future trade timestamp")
        times.append(t)
        if not end-600<=t<end:continue
        if a.get("is_anomalous") is True:raise core.Invalid("anomalous trade")
        pair=(a.get("from_token_address"),a.get("to_token_address"))
        if pair==(core.SOL,mint) and a.get("kind")=="buy":
            amount=core.num(a.get("from_token_amount"))
            if amount<=0:raise core.Invalid("invalid amount")
            if t>=end-300:buy+=amount
        elif pair==(mint,core.SOL) and a.get("kind")=="sell":
            amount=core.num(a.get("to_token_amount"))
            if amount<=0:raise core.Invalid("invalid amount")
            if t>=end-300:sell+=amount
            else:previous+=amount
        else:raise core.Invalid("unexpected trade side or direction")
    if min(times)>=end-600 or max(times)<end or now-max(times)>120:
        raise core.Invalid("observed flow does not bracket 10m or stale")
    return {"timing_observed_buy_sol5m":buy,"timing_observed_sell_sol5m":sell,
            "timing_observed_prior_sell_sol5m":previous,
            "timing_observed_netflow_sol5m":buy-sell,
            "timing_observed_seller_ratio":sell/previous if previous>0 else None,
            "timing_observed_flow_status":"CAPPED_PARTIAL" if len(trades)>=300 else "DIAGNOSTIC_ONLY"}

def timing(bars,trades,end,now,mint):
    out={"timing_phase":"OBSERVING","timing_status":"WAIT",
         "timing_asof_utc":core.utc(end),"timing_retrieved_utc":core.utc(now),
         "timing_smart_flag":None,"timing_smart_status":"SMART_PROXY_UNAVAILABLE",
         "timing_seller_flag":None,"timing_coverage":"UNVERIFIED",
         "timing_reason":"DATA_INCOMPLETE","timing_score":0}
    if trades is not None:
        try:out.update(observed_flow(trades,end,now,mint))
        except (ValueError,TypeError,KeyError,IndexError) as e:
            out["timing_observed_flow_status"]="UNAVAILABLE"
            out["timing_observed_flow_reason"]=str(e)
    # Use only exact closed bars; never fill missing candles.
    try:
        dd=core.candle_features(bars,end,now)
        b={int(x[0]):list(map(core.num,x[1:])) for x in bars if end-900<=x[0]<end}
        current=b[end-60][3]
        rising=current>b[end-120][3]
        floor=min(b[t][2] for t in range(end-300,end,60))
        prior_low=min(b[t][2] for t in range(end-600,end-300,60))
        resistance=max(b[t][1] for t in range(end-900,end-600,60))
        # Non-overlapping windows; breakout precedes retest, no future candles.
        breakout=next((t for t in range(end-600,end-60,60) if b[t][3]>resistance),None)
        retest=(breakout is not None and any(b[t][2]<=resistance<=b[t][3]
                and b[t][3]>=b[t][0] for t in range(breakout+60,end,60))
                and all(b[t][3]>=resistance for t in range(breakout+60,end,60)))
        out.update(timing_close_sol=current,timing_support_sol=floor,
                   timing_resistance_sol=resistance,timing_higher_low=floor>prior_low,
                   timing_breakout=breakout is not None,timing_retest=bool(retest),
                   timing_rising=rising,timing_dd15=dd,timing_candle_status="CONTIGUOUS")
    except (ValueError,TypeError,KeyError,IndexError) as e:
        out.update(timing_candle_status="INCOMPLETE",timing_reason=str(e))
        return out
    if trades is None:
        out["timing_reason"]="TRADES_NOT_CHECKED"
        return out
    try:
        # Use the legacy validator, including the conservative 300-trade cap rule.
        flow=core.features(bars,trades,end,now,mint,0)
        prev_sell=0.
        for row in trades:
            a=row["attributes"]
            t=core.timestamp(a["block_timestamp"])
            if end-900<=t<end and a.get("is_anomalous") is True:
                raise core.Invalid("anomalous trade in timing window")
            if end-600<=t<end-300 and a["kind"]=="sell":
                prev_sell+=core.num(a["to_token_amount"])
        ratio=flow["sell_sol5m"]/prev_sell if prev_sell>0 else None
        net=flow["netflow_sol5m"]
        seller=ratio<.75 and rising and net>0 if ratio is not None else None
        out.update(timing_coverage="VERIFIED_WINDOW",timing_buy_sol5m=flow["buy_sol5m"],
                   timing_sell_sol5m=flow["sell_sol5m"],timing_prior_sell_sol5m=prev_sell,
                   timing_volume_sol5m=flow["volume_sol5m"],timing_netflow_sol5m=net,
                   timing_seller_ratio=ratio,timing_seller_flag=seller,
                   timing_buy_count15m=flow["buys15m"],timing_sell_count15m=flow["sells15m"])
        # Heuristic observation labels only. Never replace legacy entry flags.
        if seller:
            phase="EARLY_REVERSAL"
            if out["timing_higher_low"]:phase="ACCUMULATION"
            if out["timing_breakout"] and out["timing_retest"]:phase="CONFIRMED_REVERSAL"
            out["timing_phase"]=phase
        # No score is a probability; missing evidence earns no points.
        out["timing_score"]=sum((30 if seller else 0,20 if net>0 else 0,
            10 if rising else 0,15 if out["timing_higher_low"] else 0,
            15 if out["timing_breakout"] else 0,10 if out["timing_retest"] else 0))
        out["timing_reason"]="SMART_PROXY_UNAVAILABLE" if seller else "SELLER_FLAG_NOT_CONFIRMED"
    except (ValueError,TypeError,KeyError,IndexError) as e:
        out["timing_reason"]=str(e)
    return out

def refresh_priority(row):
    # Keep ML matches first, then observed phases, then active-volume/ranking proxies.
    # No additional hard ML threshold for the research watchlist.
    def num(k):
        try:return core.num(row.get(k))
        except core.Invalid:return 0.
    return (row.get("status")=="WATCH_PROVISIONAL",
            PHASE_ORDER.get(row.get("timing_phase"),0),
            row.get("activity_state")=="ACTIVE_PROXY",
            row.get("reason")!="reserve",
            num("discovery_volume5m_usd"),num("rank_score"))

def mark_freshness(row,now):
    try:age=now-core.timestamp(row["timing_asof_utc"])
    except (ValueError,KeyError,TypeError):age=None
    row["timing_age_at_finish_sec"]=round(age,1) if age is not None else None
    row["timing_freshness"]="WITHIN_240S" if age is not None and 0<=age<=240 else "STALE_OR_UNKNOWN"
    row["timing_status"]="WAIT"
    if row["timing_freshness"]!="WITHIN_240S":
        row["timing_reason"]="STALE_OR_UNKNOWN; "+row.get("timing_reason","NOT_CHECKED")
    return row

def anchor_evidence(row,bars,end):
    if row.get("status")!="WATCH_PROVISIONAL":return
    row["anchor_utc"]=core.utc(end-60)
    row["anchor_floor_sol"]=min(core.num(x[3]) for x in bars if end-300<=x[0]<end)
    row["anchor_status"]="PATH_NOT_CHECKED"
    row["entry_formula_status"]="WAIT_SMART_PROXY_UNAVAILABLE"

def check_anchor(row,bars,end):
    if "anchor_utc" not in row:return
    a=core.timestamp(row["anchor_utc"])
    need=set(range(int(a),end,60))
    seen={}
    for x in bars:
        if len(x)!=6 or x[0] not in need:continue
        if x[0] in seen:return
        try:
            o,h,l,c,v=map(core.num,x[1:])
            if min(o,h,l,c)<=0 or l>min(o,c) or h<max(o,c) or v<0:return
            seen[x[0]]=c
        except core.Invalid:return
    # A demonstrated floor violation invalidates even when other bars are missing.
    if any(c<row["anchor_floor_sol"] for c in seen.values()):
        row["anchor_status"]="ANCHOR_INVALIDATED"
        row["entry_formula_status"]="WAIT_ANCHOR_INVALIDATED"
    elif set(seen)==need and need:
        row["anchor_status"]="FLOOR_HELD_OBSERVED_PATH"
    else:row["anchor_status"]="PATH_NOT_CHECKED"
