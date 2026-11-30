# ASHUR Strategy Qualification Protocol

Status: research protocol, not a profitability claim.
Applies to the 48-combination cross-asset screen and the six strategies in Paper/Shadow.

## 1. Interpret the existing historical results correctly

The 48-combination screen compared 4 assets x 2 timeframes x 6 candidate families. Its chronological 60/20/20 split is useful for exploration, but the 20% test segment was inspected across many candidates. It is therefore **not an untouched final out-of-sample confirmation**: selecting or discussing the best result after seeing many test results introduces multiple-comparison and selection bias.

The previously reported BTC/USDT 1h EMA_PULLBACK_RSI40 result (+0.614% on the screening test, 12 trades, PF 1.212; negative under 2x costs) remains research-only. The small sample and cost fragility are disqualifying for promotion. SOL/USDT 1h KELTNER_BREAKOUT_ADX remains rejected because validation was negative despite a positive screening test.

Do not relabel these screening results as proof of edge.

## 2. Freeze before prospective validation

For any candidate entering forward validation, record and freeze:
- exact entry/exit formulas and parameter values;
- symbol, timeframe, candle source and candle-close rule;
- position sizing, stop/target, fee and slippage assumptions;
- eligibility/risk gates and data-quality requirements;
- start timestamp and version/commit SHA.

No parameter tuning, candidate substitution, or retrospective rule edits during the prospective window. A material rule change creates a new candidate and restarts its forward-validation clock.

## 2.1 Frozen candidate registry

The canonical prospective candidate ledger is `trading-lab/FORWARD_VALIDATION_REGISTRY.json`.

- Every candidate must have a stable ID/version, source commit, exact formula, symbol/timeframe, execution assumptions, and explicit forward status.
- A historical screening candidate must remain `NOT_STARTED` until runtime event capture, paper execution parity, and portfolio-risk observation are verified.
- Record the exact start timestamp and deployed PAPER/SHADOW commit before counting any prospective evidence.
- Do not overwrite prior candidate versions; material changes create a new version and a new forward-validation clock.

## 3. Forward PAPER/SHADOW protocol

- Run only in PAPER/SHADOW; no exchange live orders, leverage, or live capital.
- Use the real worker's closed-candle decisions, execution checks, intrabar protection, fees, slippage, news vetoes and risk controls.
- Keep the existing 30-day PAPER operational baseline separate. A 30-day smoke run verifies plumbing and safety; it does not establish strategy profitability.
- Accumulate at least 180 calendar days for regime coverage, then extend if the sample is still too small or concentrated in one regime. Do not force a pass at day 180.
- Preserve every signal, rejected entry, fill simulation, fee, veto, stop, exit, data outage and equity mark with timestamps and candidate SHA.
- Report both per-strategy and combined portfolio results. Never add isolated strategy returns as if they were a compounded portfolio.

## 4. Promotion evidence (all required; no single metric is sufficient)

A candidate remains research-only unless:
1. There are enough independent closed trades to estimate expectancy with useful uncertainty; 12 trades is plainly insufficient. Report trade count and a block-bootstrap confidence interval for net expectancy, not just a point estimate.
2. Net expectancy and cumulative return are positive after realistic base fees/slippage; show 2x and 3x cost stress.
3. Profit factor, drawdown, and tail loss are acceptable under pre-registered limits; disclose exact limits before the run.
4. Performance is not carried by one isolated trade, one asset regime, or one short window. Report BULL/BEAR/MIXED, rolling 60-day windows, and trade concentration.
5. The combined portfolio passes correlation, overlapping exposure, aggregate risk, and portfolio drawdown limits.
6. Independent risk review and reproducible research/CI evidence pass.

If trade count or regime coverage is inadequate, extend the observation period. Do not lower the bar after seeing results.

## 5. Current decision

- No strategy from the 48-candidate screen is approved for promotion.
- BTC 1h EMA_PULLBACK_RSI40 is a frozen research candidate only, not an approved live strategy.
- SOL 1h KELTNER_BREAKOUT_ADX is not eligible based on failed validation.
- Rejected historical strategies remain blocked from new entries; existing positions must still be managed safely.
- PR #20 remains draft and must not be merged/deployed until CI is green, the latest regression assertions pass, and an independent review is complete.

## 6. Required next work

1. Confirm CI on the latest PR head, including compilation of both research modules and the full offline daemon regression suite.
2. Re-run exact-live-six and 48-candidate research only as reproducibility checks; label outputs exploratory.
3. Add a frozen-candidate registry and prospective PAPER/SHADOW report keyed by commit SHA.
4. Implement portfolio-level risk aggregation and confidence/robustness reporting before any promotion decision.
