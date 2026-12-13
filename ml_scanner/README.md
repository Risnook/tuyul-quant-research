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


## V1.7 OKX diagnostic overlay (manual opt-in)
Run the existing ml-scanner.yml workflow with okx=on only after checking remaining free quota and disabling paid overage in the provider portal; default off, no payment logic or monthly quota counter. Existing three repository secrets used only in manual scan step. No credential print, redirects, signing transactions, or trade endpoints. GET allowlist: hot-token, leaderboard/list, historical-candles, trades. Max 12 extra requests per GitHub run, 1s minimum start spacing, 10s timeout, no retry, stop on any HTTP/API/network failure. This is a workflow budget, not a change to chat handoff or Fresh L1/L2/L3. Reserve 75s within existing global deadline when credentials present; actual coverage may be lower, and no guarantee of 100 charts/30 full checks.
Two hot-token volume-ranked seed groups (5m and 1h), interleaved with existing sources and existing cap/dedup; no additional age/MC/liquidity hard gates. Manual pools bypass discovery. OKX diagnostics for at most three distinct WAIT mints, legacy priority order; one historical candle lookup and up to two 500-record trade pages per mint. Uses documented earlier-ID pagination, dedup trade IDs, checks identity, chain, ordered time, exact mint/WSOL legs, filtered flags. Reports observed boundary, cap, cursor/partial/schema status; never asserts complete exact-pool window. Candle diagnostic requires 15 closed contiguous bars; price numeraire and pool equivalence unproven. Current 30d smart-tagged leaderboard overlap with sampled buyers is only separate evidence, not historical skill. No raw wallet addresses or trades in artifacts. Empty values unknown, not inferred zero. OKX fields nested under okx_diagnostic and do not affect legacy gate, rank, entry status, anchor, or risk. Existing 300-cap rule retained for Gecko. No substitute for skill_buy[9], parent gates NOT_CHECKED, PAPER SIGNAL 0. Existing artifacts and legacy modes remain; new report/provider keys are additive. Existing push CI still runs offline tests and legacy public connectivity probe, not OKX or market scan.
Docs: https://web3.okx.com/onchainos/dev-docs/market/market-token-hot-token ; https://web3.okx.com/onchainos/dev-docs/market/market-trades ; https://web3.okx.com/onchainos/dev-docs/market/market-candlesticks-history ; https://web3.okx.com/onchainos/dev-docs/market/market-signal-leaderboard-list


## OKX Diagnostic V1.1
Both clients stop on provider rejection, unchanged endpoint allowlists, budgets, credentials, host and no retry/redirect policy. The report stores only response kind, HTTP status, a bounded numeric API code, strictly formatted correlation ID (allowlisted headers or JSON keys), numeric Retry-After seconds, endpoint without query, and classification. No raw body/message/headers/credentials are logged. HTML vs JSON 403 is evidence of response type only, not proof of WAF, IP restrictions or permission failures. Unknown or unparseable fields stay null. Use the request ID with OKX support if available. Existing reports and gates unchanged; no billing or provider bypass. Do not re-run a blocked endpoint until the operator has addressed the restriction.


## V1.8 free-source overlay
OKX OFF (no workflow secret injection or CLI opt-in); legacy code retained. Run wallet-intelligence.yml mode=probe first to test both new keys. Then manually run ml-scanner.yml with free_sources=on after verifying remaining free quota; default off. MadeOnSol GET /kol/feed buy sample adds delayed KOL discovery seeds under existing cap/interleave/dedup. No use of paid token candles/trade history or x402. Helius standard RPC only (getSlot, getSignaturesForAddress, getTransaction, getAccountInfo allowlist). At most 3 MadeOnSol + 9 Helius requests per scan, max 3 distinct WAIT mints for diagnostics, within existing global deadline (75s reserved). No automatic retry/redirect/provider bypass. Any HTTP error stops that provider. Pool signature activity and sample transaction/account/token delta are diagnostic only, not complete swap flow, candle data or exact pool proof. All ML formulas, canonical checks, anchor, freshness, risk, parent gates, legacy handoff budgets, artifacts unchanged; nested free_diagnostic/report additions. Free tier 200 requests/day MadeOnSol, delayed KOL feed; Helius 1M credits/month, standard RPC usually 1 credit/call. No cross-run quota ledger; operator checks quotas, no payment. Docs https://madeonsol.com/api-docs and https://www.helius.dev/pricing .
