"""V1.9 research ranking only; not a gate, trigger, or probability."""
from datetime import datetime
from math import isfinite


def number(value, nonnegative=False):
    if isinstance(value, bool):
        return None
    try:
        x = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return x if isfinite(x) and (not nonnegative or x >= 0) else None


def clamp(x):
    return min(1., max(0., x))


DISCOVERY_ORDER = {"ACTIVE_CORRECTION_PROXY": 3, "CORRECTION_CONTEXT_PROXY": 2,
                   "UNKNOWN_OR_FLAT": 1, "PUMP_OR_RECOVERY_PROXY": 0}


def discovery_rank(p, reserve_threshold):
    m5, h1 = (number(p.get(k)) for k in ("discovery_change5m", "discovery_change1h"))
    vol, reserve, buys, sells = (number(p.get(k), True) for k in (
        "discovery_volume5m_usd", "discovery_quote_reserve_proxy", "discovery_buy5m", "discovery_sell5m"))
    tx = buys + sells if buys is not None and sells is not None else None
    share = buys / tx if tx else None
    # Endpoint returns are not the actual 15m peak drawdown or seller SOL flow.
    prior55 = (100 * ((1 + h1 / 100) / (1 + m5 / 100) - 1)
               if h1 is not None and m5 is not None and h1 > -100 and m5 > -100 else None)
    if m5 is not None and m5 <= -100:
        m5 = None
    if m5 is not None and m5 < 0:
        stage = "ACTIVE_CORRECTION_PROXY"
    elif prior55 is not None and prior55 < 0:
        stage = "CORRECTION_CONTEXT_PROXY"
    elif m5 is not None and m5 > 0:
        stage = "PUMP_OR_RECOVERY_PROXY"
    else:
        stage = "UNKNOWN_OR_FLAT"
    # Experimental soft weights, not new ML thresholds. No recovery reward.
    parts = {"correction": 30 * clamp(-prior55 / 15) if prior55 is not None else 0.,
             "active_correction": 30 * clamp(-m5 / 15) if m5 is not None else 0.,
             "recovery": 0.,
             "anti_fomo": -45 * clamp(m5 / 15) if m5 is not None else 0.,
             "buyer_count_share": 15 * clamp((share - .45) / .25) if share is not None else 0.,
             "volume_usd": 15 * clamp(vol / 15000) if vol is not None else 0.,
             "quote_reserve_proxy": 10 * clamp(reserve / reserve_threshold) if reserve is not None else 0.,
             "activity": 5 * clamp(tx / 25) if tx is not None else 0.,
             "flow_coverage_proxy": 5. if tx is not None and 0 < tx < 100 else 0.}
    missing = [k for k, v in (("m5", m5), ("h1", h1), ("volume5m", vol),
               ("quote_reserve", reserve), ("buys5m", buys), ("sells5m", sells)) if v is None]
    return {"rank_score": round(sum(parts.values()), 6),
            "rank_components": {k: round(v, 6) for k, v in parts.items()},
            "rank_prior55m_return_pct": prior55, "rank_buy_count_share5m": share,
            "rank_tx5m": tx, "rank_missing": missing, "rank_type": "HEURISTIC_NOT_ML",
            "rank_stage": stage, "rank_stage_priority": DISCOVERY_ORDER[stage]}


def fresh(row, now):
    try:
        stamp = datetime.fromisoformat(row["timing_asof_utc"].replace("Z", "+00:00"))
        return stamp.tzinfo is not None and 0 <= now - stamp.timestamp() <= 240
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return False


def watch_stage(row, now):
    """Latest chart overrides old discovery/anchor DD; stale is recheck only."""
    if row.get("anchor_status") == "ANCHOR_INVALIDATED" or row.get("reason") == "reserve":
        return "INVALID_OR_RESERVE_FAIL", 0
    if "unsupported pool program/layout" in str(row.get("reason", "")):
        return "UNSUPPORTED_POOL", 0
    dd = number(row.get("timing_dd15"), True)
    contiguous = row.get("timing_candle_status") == "CONTIGUOUS" and dd is not None and dd < 1
    if contiguous and dd < .15:
        # Anchor validity remains independent of the watchlist ranking.
        return "RECOVERED_OR_SHALLOW", 1
    if contiguous and dd >= .15:
        if not fresh(row, now):
            return "STALE_CORRECTION_RECHECK", 3
        ratio = number(row.get("timing_seller_ratio"), True)
        net = number(row.get("timing_netflow_sol5m"))
        seller = (row.get("timing_coverage") == "VERIFIED_WINDOW" and
                  row.get("timing_observed_flow_status") != "CAPPED_PARTIAL" and
                  row.get("timing_seller_flag") is True and ratio is not None and ratio < .75 and
                  row.get("timing_rising") is True and net is not None and net > 0)
        return ("SELLER_WEAKENING_OBSERVED", 5) if seller else ("ACTIVE_CORRECTION_OBSERVED", 4)
    if row.get("rank_stage") == "ACTIVE_CORRECTION_PROXY":
        return "CORRECTION_PROXY_RECHECK", 3
    return "NO_CURRENT_CORRECTION_EVIDENCE", 1


def watch_priority(row, now):
    stage, priority = watch_stage(row, now)
    return (priority, row.get("timing_breakout") is not True,
            row.get("activity_state") == "ACTIVE_PROXY", number(row.get("rank_score")) or 0.)


def refresh_priority(row, now):
    # Preserve an independent recheck path for valid/provisional ML anchors.
    if row.get("status") == "WATCH_PROVISIONAL" and row.get("anchor_status") != "ANCHOR_INVALIDATED":
        return (6, *watch_priority(row, now)[1:])
    return watch_priority(row, now)
