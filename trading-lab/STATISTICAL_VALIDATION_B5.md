# B5 — Statistical validation toolkit (research-only)

## Purpose

B5 adds deterministic statistical diagnostics for candidate return series. It does not approve strategies, change the live worker, access exchange APIs, or alter PAPER balances.

## Inputs and conventions

- Input is an aligned matrix: rows are chronological periods, columns are candidate strategies.
- Returns must be finite, net of fees and slippage, and use the same timestamp grid and valuation convention across candidates.
- Missing periods must be resolved before analysis; do not silently fill gaps with zero.
- Sharpe assumes zero risk-free return. Annualization is explicit through `periods_per_year`.
- CSCV requires the full candidate universe tested, not just winners. Omitting failed experiments understates selection bias.

## Implemented diagnostics

1. **Circular moving-block bootstrap** — confidence intervals for mean return and annualized Sharpe; resamples contiguous circular blocks to preserve some short-range serial dependence. The block length and seed are recorded.
2. **Deflated Sharpe Ratio (DSR)** — adjusts the observed per-period Sharpe for the number of trials and non-normal skew/kurtosis. The report shows sensitivity at 1, 6 and 54 trials: no selection adjustment, the six-strategy live subset, and the registered 54-candidate minimum. Because candidates are correlated, 54 is not a measured effective independent trial count. The DSR probability is a model-based probability that observed Sharpe exceeds the selection-adjusted expected-maximum benchmark; it is not the probability that true Sharpe is positive and not an approval threshold.
3. **Combinatorially Symmetric Cross-Validation (CSCV/PBO)** — splits the chronological series into (2S) contiguous blocks, chooses the best in-sample candidate for each unique partition, and measures how often its out-of-sample rank falls below the median.

## Important limitations

- DSR's expected-maximum approximation treats trials as independent; correlated candidates reduce the effective number of independent trials. Record both raw and defensible effective trial counts.
- CSCV depends on the complete candidate universe and correctly aligned net returns. It does not repair data snooping or a repeatedly inspected final holdout.
- Block bootstrap is sensitive to block length, regime changes, and sample size. Report sensitivity across multiple plausible block lengths before drawing conclusions.
- These routines are not substitutes for chronological walk-forward, regime analysis, realistic execution costs, or a fresh forward PAPER period.
- Do not use trade-level P&L as if it were a regular time series. Construct synchronized daily/hourly portfolio returns first, marking open positions consistently.
- No strategy is approved by this module. Existing BNB 15m EMA rejection remains rejected; low-sample candidates remain research-only.

## Run

```bash
cd trading-lab
python -m pip install "numpy<3"
python -m unittest -v test_statistical_validation.py test_statistical_validation_report.py
```

The CI workflow runs the same deterministic unit tests under Python 3.12.


## Exact-live-six integration

The historical simulator now exports timestamped, end-of-candle test equity marks. The B5 report builder:
- assigns candle-close marks to the UTC day that just ended;
- creates daily mark-to-market equity for each exact-live strategy;
- intersects the common date range and builds synchronized daily net returns;
- reports moving-block bootstrap intervals for 3/5/10-day blocks, DSR using 54 as a documented *minimum* trial count, and CSCV/PBO for the six exact-live strategies.

The six-strategy run was the first integration check. The full B5 workflow now exports held-out equity curves from both research scripts and combines the 48 cross-asset candidates with the six exact-live strategies (54 registered candidates) before calculating CSCV/PBO. The DSR trial count of 54 remains a documented minimum, not a complete history of every experiment ever tried. Earlier unregistered variants may still be missing, and correlated candidates reduce the effective independent trial count.

The workflow uploads `b5_statistical_validation.json`, the six-strategy report inputs, and the 48-candidate research outputs as artifacts. Full-universe PBO is still research evidence, not strategy approval.

