"""V1.6: outcome coverage audit and conditional, exploratory ML only."""
import math
from collections import Counter, defaultdict
from wallet_intelligence.engine import fit, wallet_features

MIN_ROWS=60
MIN_TRAIN=30
MIN_HOLD=15
MIN_COVERAGE=.50
MIN_WALLETS_PER_SPLIT=3
COSTS=(.02,.05,.10)

def rate(n,d):
    return n/d if d else None

def valid_label(p,cutoff):
    if p["status"]!="CLOSED":return None
    r=p.get("result",{})
    try:
        if r["entry"]!=p["seed"]["ts"] or not r["entry"]<r["exit"]<=cutoff:return None
        if not all(math.isfinite(r[k]) for k in ("gross_return","net_network_return","net_lamports")):return None
        return r
    except (KeyError,TypeError,ValueError,OverflowError):return None

def coverage(rows,cutoff):
    observed=[r for r in rows if r["label"] is not None and r["label"]["exit"]<=cutoff]
    n=len(rows);k=len(observed);missing=n-k
    counts=Counter(r["status"] for r in rows)
    wallets=Counter(r["wallet"] for r in observed)
    bounds={}
    for cost in COSTS:
        wins=sum(r["label"]["net_network_return"]>cost for r in observed)
        bounds[str(cost)]={"lower":rate(wins,n),"upper":rate(wins+missing,n)}
    return dict(entries=n,observed_labels=k,unobserved_labels=missing,label_coverage=rate(k,n),
        status_counts=dict(counts),unique_wallets=len({r["wallet"] for r in rows}),
        labeled_wallets=len(wallets),max_labeled_wallet_share=rate(max(wallets.values(),default=0),k),
        win_rate_bounds_all_entries=bounds)

def analyze(state,now):
    cutoff=(now-120)*1000
    positions=state["positions"]
    sigs=[p["seed"]["sig"] for p in positions]
    if len(set(sigs))!=len(sigs):
        return [],{"integrity":"DUPLICATE_SEED_SIGNATURES"},{"status":"DATA_INTEGRITY_BLOCK","trained":False}
    # Follow-up targets must have an earlier independently discovered MARKET anchor.
    by_sig={p["seed"]["sig"]:p for p in positions}
    for p in positions:
        if p.get("source")!="WALLET_FOLLOWUP":continue
        a=by_sig.get(p.get("enrollment_sig"))
        if (not a or a.get("source","MARKET") not in ("MARKET","PULLBACK") or a["seed"]["wallet"]!=p["seed"]["wallet"]
                or a["seed"]["ts"]>=p["seed"]["ts"]):
            return [],{"integrity":"INVALID_FOLLOWUP_ENROLLMENT"},{"status":"DATA_INTEGRITY_BLOCK","trained":False}
    for p in positions:
        if p.get("source")=="PULLBACK":
            decision=p.get("decision_ms")
            if type(decision) is not int or not decision<=p["seed"]["ts"]<decision+300000:
                return [],{"integrity":"INVALID_PULLBACK_ENTRY_WINDOW"},{"status":"DATA_INTEGRITY_BLOCK","trained":False}
    # Use only validated, observed exits strictly before the feature entry.
    prior=defaultdict(list)
    for p in positions:
        r=valid_label(p,cutoff)
        if r is not None:prior[p["seed"]["wallet"]].append(r)
    all_rows=[];eligible=[];features=[]
    for p in positions:
        entry=p["seed"]["ts"]
        if entry>cutoff:continue
        wallet=p["seed"]["wallet"];label=valid_label(p,cutoff)
        x=wallet_features(prior[wallet],entry)
        row=dict(entry=entry,wallet=wallet,cohort=p["cohort"],status=p["status"],label=label,x=x,source=p.get("source","MARKET"))
        all_rows.append(row)
        # Feature eligibility determined without using this entry's future outcome.
        if x[0]>0:
            eligible.append(row)
            if label is not None:
                features.append(dict(entry=entry,exit=label["exit"],gross_return=label["net_network_return"],x=x))
    eligible.sort(key=lambda r:r["entry"])
    cut=eligible[int(len(eligible)*.7)]["entry"] if eligible else None
    train=[r for r in eligible if r["entry"]<cut] if cut is not None else []
    hold=[r for r in eligible if r["entry"]>=cut] if cut is not None else []
    # Training labels must be known strictly before the split, not at the final as-of.
    tr=coverage(train,cut-1 if cut is not None else cutoff)
    ho=coverage(hold,cutoff)
    by_cohort=defaultdict(list)
    for r in all_rows:by_cohort[r["cohort"]].append(r)
    audit=dict(integrity="OK",all_entries=coverage(all_rows,cutoff),feature_eligible=coverage(eligible,cutoff),
        without_prior_closed=len(all_rows)-len(eligible),excluded_future_entries=len(positions)-len(all_rows),
        invalid_closed_labels=sum(r["status"]=="CLOSED" and r["label"] is None for r in all_rows),
        split_entry_ms=cut,train_as_of_split=tr,holdout_as_of_now=ho,
        overlapping_wallet_count=len({r["wallet"] for r in train}&{r["wallet"] for r in hold}),
        sources={source:{"all_entries":coverage([r for r in all_rows if r["source"]==source],cutoff),
                         "feature_eligible":coverage([r for r in eligible if r["source"]==source],cutoff)}
                 for source in ("MARKET","WALLET_FOLLOWUP","PULLBACK")},
        cohorts=[{"ordinal":i+1,"source":c.get("source","MARKET"),"discovery_coverage":c["coverage"],"sample_rows":c["rows"],
                  "eligible_seeds":c["eligible"],"selected":c["selected"],
                  "not_selected":c["not_selected"],"outcomes":coverage(by_cohort[i],cutoff)}
                 for i,c in enumerate(state["cohorts"])],
        coverage_definition="OBSERVED_CLOSED_LABELS / ALL_ENROLLED_FEATURE_ELIGIBLE_ENTRIES; NOT MARKET COVERAGE",
        selection_bias="COMPLETE_CASE_CONDITIONAL; UNKNOWN_AND_OPEN_MAY_BE_INFORMATIVE; NO_CAUSAL_OR_MARKET_GENERALIZATION",
        feature_scope="PRIOR_OBSERVED_SAME_WALLET_EXITS_ONLY; NOT FULL WALLET HISTORY",
        bounds_definition="HYPOTHETICAL ALL_MISSING_LOSE_OR_WIN AT COST; NOT IMPUTED LABELS",
        policy=dict(min_rows=MIN_ROWS,min_train=MIN_TRAIN,min_holdout=MIN_HOLD,min_label_coverage_each_split=MIN_COVERAGE,
                    min_labeled_wallets_each_split=MIN_WALLETS_PER_SPLIT))
    reasons=[]
    if audit["invalid_closed_labels"] or audit["excluded_future_entries"]:reasons.append("INVALID_LABEL_OR_FUTURE_ENTRY")
    if len(features)<MIN_ROWS:reasons.append("INSUFFICIENT_ROWS")
    if tr["observed_labels"]<MIN_TRAIN or ho["observed_labels"]<MIN_HOLD:reasons.append("INSUFFICIENT_SPLIT")
    if any((v["label_coverage"] or 0)<MIN_COVERAGE for v in (tr,ho)):reasons.append("LOW_LABEL_COVERAGE")
    if any(v["labeled_wallets"]<MIN_WALLETS_PER_SPLIT for v in (tr,ho)):reasons.append("LOW_WALLET_DIVERSITY")
    if reasons:
        research=dict(status="EXPLORATORY_GATE_WAIT",reasons=reasons,rows=len(features),trained=False)
    else:
        research=fit(features,cut=cut)
        research["trained"]=research["status"]=="EXPLORATORY_ONLY"
    research["interpretation"]="CONDITIONAL_ON_OBSERVED_LABELS; EXPLORATORY_NOT_VALIDATED"
    return features,audit,research
