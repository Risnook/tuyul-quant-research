# TUYUL Wallet Intelligence ML V1

Status: ON DEMAND / READ ONLY / PAPER ONLY / LIVE OFF / NOT VALIDATED.
Independent research module; no changes to collector, ML screener, parent gates, dashboard, strategy, or operational risk.

## Run
GitHub Actions > TUYUL Wallet Intelligence ML V1 > Run workflow (main).
Select probe first (one signed GET, Solana chain 501 support). If successful, manually select pilot.
Repository secrets: OKX_API_KEY, OKX_SECRET_KEY, OKX_PASSPHRASE. Never paste credentials into code or chat.
No scheduled or push trigger. Offline unit tests run before credentials are supplied.
GET-only fixed host and four-endpoint allowlist; no redirects, no signing of transactions, no payment handling, no paid subscription.
Max 300 attempted calls/run, >=1 second between request starts, 10s timeout, no retries; any HTTP/API/network failure stops.
Check remaining free quota in OKX portal before pilot; no cross-run/monthly quota tracking. Do not enable paid plan or payment.
HTTP 402/403/429 stops immediately. A successful probe does not guarantee permission for all endpoints.

## Pilot and limitations
Target up to 20 distinct wallets from 30-day current leaderboard: up to 10 smart-tagged and 10 unfiltered top-PnL, with overlap removed. Both groups are ex-post selected; second cohort is NOT a losing-trader or unbiased control. Tags do not establish skill, independence, insider exclusion or meme-only universe. No proven funding/cluster, inventory, transaction fees or token classifications yet.
Retrieve 30-day DEX history with cursor pagination, 100/page and max 1,000/wallet. Refuse capped/stalled/ambiguous duplicate histories for training. API does not document unique trade IDs for these rows; ambiguous repeated timestamps for a mint, transfers and oversells invalidate that mint's reconstructed episodes. Pagination ended does not prove completeness or opening inventory. Observed flat-to-flat buys and sells are provisional, open positions separately counted, not assigned losses. No hard token-age or holding-period restriction.
Round robin sample up to five closed episodes per wallet without return ranking; only closed observations can be modeled, introducing additional censoring bias. Up to 100 candle lookups, with 15 contiguous confirmed 1m bars strictly before entry. Token-wide USD data is not pool-specific SOL flow and cannot replace ML V2/V3. Nine model features: drawdown, 15m and 5m return, log USD volume, volume ratio, prior closed wallet count, prior observed win rate after 5% cost, prior median gross return, prior median holding duration. Prior features exclude exits at or after entry.
L2-regularized logistic baseline (standard library, no dependency installation); label gross observed episode return >5%; chronological 70/30 split with training exits crossing split purged; train-only normalization, fixed threshold .5, no holdout optimization. Minimum 60 rows, 30 train, 15 holdout, two train classes. Compare selected holdout vs all observed holdout using 2/5/10% flat return deductions. Report observed win rate, expectancy and PF (undefined PF null). This is retrospective classification of observed trades, not executable backtesting: original trader entry/exit is assumed, no fills, delay simulation, mark-to-market DD or capital/risk simulator. Wallet/mint overlap and ex-post selection remain; not independent validation. No model weights promoted or operational scores.
Real independent validation still requires >=200 executable trades, PF net >=1.5, positive expectancy, independent holdout MDD <=10%, 30 days paper, point-in-time selection, fees/slippage/delay and no look-ahead. Unknown outcomes separate. Smart proxy skill_buy[9] remains unavailable; never substitute OKX tags. All parent gates unchanged.
Public repo: only aggregate report.json is uploaded (no raw wallet addresses/histories/candles or model weights). Private repo: raw private_research.json additionally retained as temporary artifact, not committed. No permanent archive yet. The output directory is ignored via module-local workflow handling; never commit raw files.
Sources:
- https://web3.okx.com/onchainos/dev-docs/market/market-api-fee
- https://web3.okx.com/onchainos/dev-docs/market/market-signal-leaderboard-list
- https://web3.okx.com/onchainos/dev-docs/market/market-portfolio-dex-history
- https://web3.okx.com/onchainos/dev-docs/market/market-candlesticks-history

Offline test command: python -m unittest discover -s wallet_intelligence -p 'test_*.py' -v


## OKX Diagnostic V1.1
Both clients stop on provider rejection, unchanged endpoint allowlists, budgets, credentials, host and no retry/redirect policy. The report stores only response kind, HTTP status, a bounded numeric API code, strictly formatted correlation ID (allowlisted headers or JSON keys), numeric Retry-After seconds, endpoint without query, and classification. No raw body/message/headers/credentials are logged. HTML vs JSON 403 is evidence of response type only, not proof of WAF, IP restrictions or permission failures. Unknown or unparseable fields stay null. Use the request ID with OKX support if available. Existing reports and gates unchanged; no billing or provider bypass. Do not re-run a blocked endpoint until the operator has addressed the restriction.


## V1.2 free provider pilot (current manual workflow)
OKX disabled in workflow. Mode probe calls MadeOnSol /kol/leaderboard and Helius getSlot once each, independently; pilot only proceeds if both PASS. Up to 10 distinct KOL plus up to 10 distinct alpha wallets from current 30d leaderboards, not point-in-time selection. Alpha-only discovery is counted, not assumed supported by KOL feed. KOL histories: at most 3 pages of 100 trades per wallet, strict timestamp cursor; only observed 30d start boundary used, not proof of full history, opening inventory or transfers. Ambiguous/capped/partial history is excluded. Observed flat-to-flat SOL returns and hold time; unknown positions counted separately. Sample first and last closed episode per wallet, verify tx inclusion, owner and mint balance delta using Helius; samples are not fully reconciled trades or execution proof. Four prior-only wallet features from existing wallet_features function, chronological baseline fit with 70/30 purge and 2/5/10% deductions. No market candle features in this pilot (paid/coverage limitations); no model when insufficient rows; no claim independent validation, exact PnL, fee reconciliation, insider exclusion or profitable strategy. Current leaderboard selection bias and closed-only censoring remain. Max 35 MadeOnSol +45 Helius calls/run, 660s deadline, no paid endpoints/billing/retries. Only aggregate report uploaded even in private repo. Existing OKX engine retained but not called. Manual probe before pilot, check quota. Docs https://madeonsol.com/api-docs and https://www.helius.dev/pricing .
