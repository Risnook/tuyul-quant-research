# TUYUL ML SCREENER V1.2
Manual experimental watchlist only. Run Actions > TUYUL ML Screener V1.2.
No collector change, no automated market scans, no trading or paid service.
V2/V3 formula unchanged in scanner.py. New entry point multisource.py.
Default 500 raw discovery rows, 20 shortlist, 6 full validations, 12-minute internal deadline.
DexScreener profiles and boosts (promotional bias) plus bounded search and optional user mint list;
batch tokens/v1/solana in groups of 30. No comprehensive new-pair feed or guaranteed 500 rows.
Rolling USD volume and quote liquidity are soft rank only. No actual flow inferred from buy counts.
Only SOL quoted pools. RPC getAccountInfo reads program-owned PumpSwap/CPMM pool state and
WSOL SPL vault balance with mint/discriminator/slot checks. Gross vault balance may include fees;
not synchronized to candle; unsupported layout WAIT. No USD liquidity proxy for reserve gate.
GeckoTerminal 16 seconds between calls (~3.75/min), candle and trades only; capped trade responses
or incomplete 15m coverage WAIT. No alternate flow provider implemented.
Provider-specific request budgets, no retry or endpoint rotation after 403/429.
In-process TTL cache only, no cross-run cache; reserve observation timestamp unknown.
CI runs unit tests and a small network connectivity probe when code changes, not a market scan.
Probe PASS means endpoint returned expected nonempty shape, not full-window validation.
All matches WATCH_PROVISIONAL, stale matches require recheck, parent gates NOT_CHECKED.
References: https://docs.dexscreener.com/api/reference ; https://solana.com/docs/rpc/http/getaccountinfo ;
https://github.com/pump-fun/pump-public-docs/blob/main/docs/PUMP_SWAP_README.md ;
https://github.com/raydium-io/raydium-cp-swap/blob/master/programs/cp-swap/src/states/pool.rs
