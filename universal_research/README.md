# Universal Pullback Research V1
Separate offline research module. No live trading, no collector/scanner edits.
Five ex-ante families × five frames, completed contiguous bars, five-bar minimum.
No token-age condition or time-based exit. Entry at next observed contiguous minute open.
Targets 30/50/100/200/300%; research stop 10%; cost sensitivity 2/5/10% assumed round trip.
Unknown (gap, censoring, both barriers in one minute) is not loss and is not assumed profit.
Observed maximum upside until first gap/split boundary is not a trading win rate.
Smart-money decile9 source is proxy, not verified independent wallet quality.
Decision tree max depth 3, min leaf 20, learned on known train outcomes, thresholds
chosen on validation with unresolved outcome penalty, holdout evaluated separately.
Old split reused: no claim of virgin holdout. Data selection biases toward early tokens
even with age filter removed. No fabricated candle or higher-frame result.
Portfolio proxy $10/$1, reserve $1, max4 positions, max6 entries/day, $5 daily realized halt,
unknown position locks capital, realized equity drawdown is not mark-to-market.
No quotes or executable trades; actual fee/impact unverified. NOT_VALIDATED.
Input pinned public fly-trader-seed archive via existing ingestion, no modifications to it.
Run once on module changes (offline only) or manually in Actions. No schedule.
Outputs: coverage.csv, events.csv, comparison.csv, selected_holdout.csv, audit.json.
A new independent mature-token dataset is required for robust 4H/Daily results.
