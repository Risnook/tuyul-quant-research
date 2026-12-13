"""Research-only sizing requested by user. Not live or Fresh scanner configuration."""
from collections import Counter
import pandas as pd

CAPITAL=300.
ORDER=50.
CASH_RESERVE=1.
MAX_POSITIONS=4
DAILY_LOSS_HALT=5.
MAX_DAILY_ENTRIES=None

def portfolio(d,key,delay=0):
    cash=equity=peak=CAPITAL
    dd=0.;active=[];pnl=Counter();daily=Counter();entries=closed=unknown=0
    def settle(t):
        nonlocal cash,equity,peak,dd,closed,active
        due=sorted([a for a in active if a[0]<=t and a[2] is not None],key=lambda a:a[0])
        for end,m,r in due:
            cash+=ORDER+r;equity+=r;closed+=1;pnl[(end+420)//1440]+=r
            peak=max(peak,equity);dd=max(dd,1-equity/peak)
        active=[a for a in active if not (a[0]<=t and a[2] is not None)]
    for x in d.dropna(subset=["trigger_time"]).sort_values(["trigger_time","mint"]).to_dict("records"):
        t=int(x["trigger_time"])+delay
        settle(t);day=(t+420)//1440
        if x[key+"s"] in ("NO_TRIGGER","NO_ENTRY","INVALID_STOP") or len(active)>=MAX_POSITIONS or cash<ORDER+CASH_RESERVE or pnl[day]<=-DAILY_LOSS_HALT or any(a[1]==x["mint"] for a in active):continue
        cash-=ORDER;entries+=1;daily[day]+=1
        if pd.isna(x[key+"r"]):
            unknown+=1;active.append((10**12,x["mint"],None))
        else:active.append((int(x[key+"t"]),x["mint"],ORDER*float(x[key+"r"])))
    settle(10**11)
    return dict(paper_entries=entries,paper_closed=closed,paper_unknown=unknown,
        paper_realized_net=equity-CAPITAL,paper_realized_dd=dd,
        paper_worst_case_equity=equity-ORDER*unknown,executable_trades=0,
        paper_entries_by_wib_day={str(k):int(v) for k,v in daily.items()},
        paper_capital=CAPITAL,paper_order=ORDER)

def settings():
    return dict(capital=CAPITAL,order=ORDER,cash_reserve=CASH_RESERVE,max_positions=MAX_POSITIONS,
                max_daily_entries=MAX_DAILY_ENTRIES,daily_realized_loss_halt=DAILY_LOSS_HALT)
