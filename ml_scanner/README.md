# TUYUL ML SCREENER V1 (experimental)

Separate module in the quant research repository, not the historical collector.
Manual scan only. No scheduled scan, wallet, trades, keys, paid APIs or changes to old workflows.
The separate push CI runs offline unit tests only when this module changes.

## Run from phone
Actions > TUYUL ML Screener V1 > Run workflow > main. Default 4 pools, max 6.
Optional input: comma-separated Solana **pool** addresses (not mint CA).
Download artifact tuyul-ml-screening or read Actions job summary.
Local: python -m unittest discover -s ml_scanner -p 'test_*.py' -v
Then python -m ml_scanner.scanner --limit 4

## Formula and provenance
Based on results/events.csv and signals.py at 6c85a7f693f917a040e0f6fc3e62184216d03f1d.
V2: 15m pullback >=15%; five-minute SOL turnover >90.744679;
actual quote SOL balance >75.699681; SOL netflow/turnover >-0.0934008495;
15m buy transaction count fraction >0.693372135.
V3: all V2 plus last 5m total volume / previous 5m total volume <1.
V3 is nested in V2. Output labels are exclusive.
Previous reused holdout: V2 13/19 hit +30%, 11/19 +50%;
V3 9/11 hit +30%, 7/11 +50%. Neither establishes win rate or profit.
Volume contraction is not direct seller exhaustion.
No age/market-cap filter in ML research; not a Fresh Momentum READY gate.

## Data validation and limitations
Free GeckoTerminal API only, docs https://api.geckoterminal.com/docs/index.html
Discovery page 1 each of trending 5m, top and new. Rank by provider rolling volume USD,
one pool per mint before deeper checks, not comprehensive Solana or meme-only discovery.
Manual input bypasses discovery ranking. Only base token / wrapped SOL orientation.
15 contiguous closed 1m candles, price in quote token, exact SOL amounts from swap sides.
Reject missing fields, stale or nonbracketing trade history, duplicate IDs, responses >=300.
Coverage bracketing is a provider completeness proxy; does not establish chain reconciliation.
Reserve must come from quote_token_balance, never USD/2; provider observation timestamp unknown.
Provider can omit balance in free response: WAIT. Closed windows lag 75-134s at selection to allow
provider cache; expire after 240s. Reserve snapshot and signal candle are not synchronized.
Provider bars and trade classification can differ from historical source (domain shift).
Every match WATCH_PROVISIONAL; safety, migration, holders, LP lock, quotes, execution,
wallet quality and all parent gates NOT_CHECKED. No READY and no executable entry.
HTTP 403/429 stops all further calls, no retry. Budget <=21, pace one call per 7 seconds.
Output candidates.csv/json (unique CA), audit.csv/json (all evaluated), report.json, SUMMARY.md.
No result means no matches in checked scope, not a market-wide absence.
