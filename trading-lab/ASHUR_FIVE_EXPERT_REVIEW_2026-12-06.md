# ASHUR — five-expert research verdict
Date: 2026-12-06
Scope: Paper/Shadow only. Review of the exact six live strategies using the 2026-12-06 historical research artifact (1,095 days; chronological 60/20/20 train/validation/test; next-candle-open execution; 0.10% fee and 0.05% slippage each side).

## Executive decision

Do not loosen live entry filters and do not promote any strategy to real trading. The historical screen does not yet establish a robust, deployable edge. Keep the current Paper/Shadow experiment intact. The 15m EMA strategy is a clear historical reject candidate; the 1h Donchian strategy is weak and cost-sensitive. Keltner is the strongest BNB candidate but remains low-sample and regime-concentrated. ADX is mixed. SOL and daily Donchian are too sparse to conclude.

## Five independent role reviews

### 1. Quantitative researcher
- BNB 4h Keltner: test +1.506%, PF 2.024, 11 test trades; validation +0.522% on 7 trades. Rolling 60d: only 1/6 positive, median 0.000%; no signals in the last 30d and 14 in 90d. Positive result is real within this backtest but too small and intermittent to call an edge.
- BNB 4h ADX: test +1.117%, PF 1.599, 17 trades; validation -0.850% on 15 trades. Rolling 60d: 1/6 positive, median -0.114%. Mixed evidence.
- SOL 4h Donchian: test +1.098%, PF 2.351, only 6 test trades; validation -1.142% on 5 trades. Rolling 60d 3/6 positive, but sparse windows and negative validation make this exploratory only.
- BNB daily Donchian: test +0.366%, PF 1.733 on only 2 trades; validation -0.997% on 2 trades. No statistical basis for promotion.
Verdict: Keltner -> paper candidate under observation; ADX -> paper watch; SOL and daily -> low-sample research only.

### 2. Senior algorithm engineer
- The live worker has six isolated strategy accounts and strict candle/data validation. The 15m strategy generates far more raw historical signals than the slower systems; low aggregate trade count should not be “fixed” by indiscriminately weakening gates.
- The new ENTRY_BLOCKED / ENTRY_REJECTED instrumentation in PR #35 is the right diagnostic step: it distinguishes a true signal from a position, cooldown, intrabar protection, or sizing/risk rejection.
- Keep this instrumentation isolated until its checks and independent review are complete. Once deployed to Paper, reconcile every raw signal -> gate outcome -> open attempt -> created position -> close event.
Verdict: do not alter predicates until the gate-level live telemetry proves which guard is suppressing valid entries.

### 3. Independent risk auditor
- BNB 15m EMA test: -50.386%, PF 0.405, max drawdown 50.76%, 472 test trades; validation -47.928%, PF 0.425. Rolling 60d: 0/6 positive, median -16.498%. This is a strong rejection signal, not a tuning invitation.
- BNB 1h Donchian: train -3.252%, validation -3.365%, test +1.026% (PF 1.153); rolling 60d 1/6 positive, median -1.139%. Its apparent test rebound does not repair weak prior splits.
- Fees/slippage are material: 1h Donchian turns negative at 2x costs; ADX turns negative at 3x costs. Keltner remains +0.370% at 3x costs, but on just 11 test trades.
Verdict: no leverage, no live capital, no baseline reset. Treat EMA as rejected in research; consider paper quarantine only after a controlled comparison, not by silently editing the running experiment.

### 4. Execution / market-microstructure reviewer
- The backtest enters at next candle open and includes modeled fees and slippage; stop/target replay uses strategy-timeframe OHLC and assumes stop-first if both barriers are touched.
- This is safer than same-close fills, but it does not reproduce spread, order-book depth, partial fills, latency, market impact, or minute-level path for every historical stop/target.
- The 2x/3x cost stress is informative: Keltner is more resilient than ADX and 1h Donchian in this sample. It is not proof of live execution quality.
Verdict: before any promotion, replay candidate strategies with 1m execution data, adverse gap fills, and variable spread/slippage; preserve conservative stop-first handling.

### 5. News / data-science reviewer
- The current news module is a conservative title-keyword veto, not a predictive news model. It consumes free Google News RSS metadata and only severe negative terms can veto an entry.
- Latest reviewed runtime snapshot showed 20 tracked vetoes, with 19 measured at 24h; average counterfactual returns were negative at 1h/4h/24h. This is encouraging but the sample is tiny and selected; it cannot establish that news filtering makes money.
- Outcome measurement intentionally refuses to label a late observation as an exact 1h return. This protects data quality, but missed measurement windows during long worker outages remain censored observations.
- Headline-only matching can misclassify context, duplicates, unrelated entities, and syndicated stories. Do not broaden the veto vocabulary or let positive headlines trigger entries until a larger labeled sample exists.
Verdict: keep news veto conservative and separately measured; improve data completeness and entity/source validation before changing trading behavior.

## Strategy scorecard

| Strategy | Test return | Test PF | Test trades | Rolling 60d positive | Cost stress | Decision |
|---|---:|---:|---:|---:|---|---|
| BNB 4h Keltner+ADX | +1.506% | 2.024 | 11 | 1/6 | +0.370% at 3x | Paper candidate, low sample |
| BNB 4h ADX trend | +1.117% | 1.599 | 17 | 1/6 | -0.411% at 3x | Watch, mixed |
| BNB 1h Donchian+ADX25 | +1.026% | 1.153 | 24 | 1/6 | -0.666% at 2x | Weak / do not promote |
| BNB 15m EMA trend | -50.386% | 0.405 | 472 | 0/6 | -76.115% at 3x | Reject historical screen |
| SOL 4h Donchian+vol | +1.098% | 2.351 | 6 | 3/6 | +0.563% at 3x | Experimental, too few trades |
| BNB 1d Donchian55 | +0.366% | 1.733 | 2 | 1/6 | +0.268% at 3x | Experimental, too few trades |

## Next improvements — ordered and gated

1. Complete PR #35 entry-gate observability review. Do not deploy until checks are green and the diff is independently reviewed. After a separate explicit Paper deployment, collect at least 7 days of gate-level data and reconcile counts.
2. Build a signal funnel report per strategy: raw entry signals, unique candle signals, news vetoes, position/cooldown/protection blocks, risk/size rejections, open attempts, opened positions, closes, and net P&L after all costs.
3. Run a separate research-only candidate study for Keltner and ADX: regime splits, parameter stability (not optimization to one test set), walk-forward windows, and 2x/3x cost stress. Keep the original holdout sealed.
4. For SOL and daily Donchian, gather more observations; do not infer edge from 6 or 2 test trades.
5. Keep EMA 15m out of any promotion shortlist. Do not delete its historical ledger or rewrite the 30-day baseline; evaluate a separate paper quarantine only after signal-funnel telemetry is available.
6. Improve news outcome coverage as a measurement-only change: distinguish exact-horizon from delayed observations and report censored/missed windows. Do not change the veto decision rule until the sample and false-positive audit justify it.
7. Promotion gate proposed by the reviewers: at least 30 independent OOS trades; positive validation and test net returns; PF >= 1.20 at base costs and >1.0 at 2x costs; at least 4/6 positive rolling 60d windows; controlled drawdown; no lookahead/parity failures; and successful Paper forward validation. This is a research gate, not a guarantee of profit.

## Limitations and safety
- Results are historical simulation, not realized trading performance.
- Binance public candles are used as the historical mirror; live worker prefers Bybit and falls back to Binance.
- News vetoes, minute-feed outages, and live protection gates are not represented in the historical strategy simulation.
- Rolling 60d windows are independent flat-start windows, not a continuously compounded portfolio.
- This review does not authorize merging, deploying, restarting the worker, changing risk limits, or resetting the baseline.
