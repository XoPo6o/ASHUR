# ASHUR candidate parameter stability — 2026-12-06

## Scope
Research-only comparison of BNB 4h Keltner and ADX entry thresholds. The 1,095-day dataset was split chronologically 60/20/20. Parameter ranking used only the first 60% training segment; the next 20% was used as a confirmation screen. The final 20% holdout was not accessed by this study. Live exits, ATR stop, reward/risk, position sizing, fees (0.10% each side), and slippage (0.05% each side) were held fixed.

## Results

### BNB 4h Keltner
Baseline validation: +0.522%, PF 1.329, 7 trades.

Top train-ranked candidates and validation:
- Channel 1.75 ATR, ADX >18: +0.120%, PF 1.061, 8 trades.
- Channel 1.75 ATR, ADX >20: +0.503%, PF 1.313, 7 trades.
- Channel 2.00 ATR, ADX >15 (baseline): +0.522%, PF 1.329, 7 trades.
- Channel 1.50 ATR, ADX >20: +0.503%, PF 1.313, 7 trades.
- Channel 2.50 ATR, ADX >15: +0.984%, PF 2.119, 4 trades.

Interpretation: several nearby parameter settings remain mildly positive in validation, which is preferable to a single isolated optimum. However, validation samples are only 4–8 trades. The apparent +0.984% result is just four trades and is not a robust improvement. No change to the live Keltner parameters is justified.

### BNB 4h ADX trend
Baseline validation: -0.850%, PF 0.740, 15 trades.

Increasing the ADX threshold improved the training segment but did not produce a positive validation result:
- ADX >28: -0.040%, PF 0.983, 10 trades.
- ADX >30: -0.066%, PF 0.966, 7 trades.
- ADX >25: -0.031%, PF 0.987, 10 trades.

Interpretation: higher thresholds reduce the validation loss but do not establish a positive edge. Do not change the live ADX threshold.

## Five-reviewer synthesis
1. Quant: Keltner has a mild parameter plateau, not enough validation trades to establish statistical robustness.
2. Algorithm engineering: no evidence that changing entry thresholds fixes live trade frequency; use the gate telemetry first.
3. Risk: no candidate meets the previously proposed promotion standard of at least 30 independent OOS trades and PF >1.2 after costs.
4. Execution: the study uses next-candle-open fills and fixed costs; it still omits spread, depth, partial fills, latency and 1m stop-path replay.
5. News/data: this study excludes news vetoes and does not attribute any improvement to news filtering.

## Decision
- Keep Keltner parameters unchanged in Paper/Shadow.
- Keep ADX parameters unchanged; a reduced loss is not a profitable strategy.
- Do not inspect or tune against the final 20% holdout.
- Continue Paper forward observation and complete entry-gate telemetry.
- No production deployment, worker restart, risk-limit change, real order, or baseline reset is authorized by this research.
