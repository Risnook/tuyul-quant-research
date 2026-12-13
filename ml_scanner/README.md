# TUYUL ML SCREENER V1.4
Manual experimental watchlist only. Run Actions > TUYUL ML Screener V1.4.
No collector change, no automated market scans, no trading or paid service.
V2/V3 formula unchanged in scanner.py. New entry point multisource.py.
Default 1000 unique seed mint addresses, 20 shortlist, 6 full validations, 12-minute internal deadline.
DexScreener profiles and boosts (promotional bias) plus bounded search and optional user mint list;
plus PumpData's last three UTC graduation days (complete pages only), batch tokens/v1/solana in groups of 30. No full-market coverage or guaranteed 1000 unique pools. No token-age eligibility gate; seed scope is limited. Rank likely uncapped flow higher (rolling tx count proxy only).
Rolling USD volume and quote liquidity are soft rank only. No actual flow inferred from buy counts.
Only SOL quoted pools. RPC getAccountInfo reads program-owned PumpSwap/CPMM pool state and
WSOL SPL vault balance with mint/discriminator/slot checks. Gross vault balance may include fees;
not synchronized to candle; unsupported layout WAIT. No USD liquidity proxy for reserve gate.
GeckoTerminal 16 seconds between calls (~3.75/min), 60 candle limit, candle and trades only; capped trade responses
or incomplete 15m coverage WAIT. No alternate flow provider implemented. PumpData mint-wide candles only diagnostic on canonical PumpSwap and post-pair window; never substitute as pool-equivalent. WAIT reasons exposed in summary.
Provider-specific request budgets, no retry or endpoint rotation after 403/429.
In-process TTL cache only, no cross-run cache; reserve observation timestamp unknown.
CI runs unit tests and a small network connectivity probe when code changes, not a market scan.
Probe PASS means endpoint returned expected nonempty shape, not full-window validation.
All matches WATCH_PROVISIONAL, stale matches require recheck, parent gates NOT_CHECKED.
References: https://docs.dexscreener.com/api/reference ; https://solana.com/docs/rpc/http/getaccountinfo ;
https://github.com/pump-fun/pump-public-docs/blob/main/docs/PUMP_SWAP_README.md ;
https://github.com/raydium-io/raydium-cp-swap/blob/master/programs/cp-swap/src/states/pool.rs

## V1.4 reversal prioritization
All unique discovered mints receive a soft 0–100 heuristic score before shortlist selection.
Components: prior 55m compounded return correction (30), 5m recovery (20), buyer count share (15),
rolling USD volume (15), quote reserve proxy (10), activity (5), uncapped-flow likelihood proxy (5).
No age gate, no new hard filter. Missing fields contribute no points and are logged. Not a probability,
not learned ML, not proof of seller exhaustion or order flow. Snapshot timestamps are retrieval only.
80% of shortlist uses reversal rank, 20% old ranking control (remaining distinct mints), interleaved.
Manual pool mode bypasses control allocation. Full ranking in report.json ranking_audit; lane counts in Summary.
V2/V3 hard formulas unchanged, 300-trade cap and missing candle rules unchanged.
The ranking is unvalidated and control lanes are not randomized; no causal performance claim.
