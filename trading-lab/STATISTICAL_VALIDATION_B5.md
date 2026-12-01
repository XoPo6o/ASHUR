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
2. **Deflated Sharpe Ratio (DSR)** — adjusts the observed per-period Sharpe for the number of trials and non-normal skew/kurtosis. The returned probability is a statistical diagnostic, not an approval threshold.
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
python -m unittest -v test_statistical_validation.py
```

The CI workflow runs the same deterministic unit tests under Python 3.12.


## Exact-live-six integration

The historical simulator now exports timestamped, end-of-candle test equity marks. The B5 report builder:
- assigns candle-close marks to the UTC day that just ended;
- creates daily mark-to-market equity for each exact-live strategy;
- intersects the common date range and builds synchronized daily net returns;
- reports moving-block bootstrap intervals for 3/5/10-day blocks, DSR using 54 as a documented *minimum* trial count, and CSCV/PBO for the six exact-live strategies.

The six-strategy PBO is explicitly an exploratory subset, not the full 48+ research universe. The DSR trial count is also a minimum known count, not exhaustive. Neither statistic can approve a strategy until every tested candidate is registered and aligned return series are available. The historical workflow uploads `b5_statistical_validation.json` as an artifact.

