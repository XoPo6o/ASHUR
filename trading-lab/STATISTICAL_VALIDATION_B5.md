# ASHUR B5 — statistical validation toolkit

Status: isolated research-only primitives. No strategy is approved by this module and no live/PAPER worker code is changed.

## Inputs and data contract

All inputs are **per-period net returns** after the same fee and slippage assumptions used by the backtest. Do not pass cumulative equity, price levels, gross returns, or annualized Sharpe values. The caller must preserve chronological order and document the bar frequency.

This toolkit deliberately does not load data, choose strategies, tune parameters, or fetch market data. It provides deterministic statistical primitives that can be tested independently before they are wired into a research pipeline.

## Implemented methods

- **Sharpe ratio:** arithmetic mean divided by sample standard deviation, unannualized. Annualization is intentionally left to the caller because bar frequency and serial dependence must be known.
- **PSR:** probabilistic Sharpe ratio against a supplied per-period benchmark, with skewness and Pearson kurtosis adjustment.
- **DSR:** PSR evaluated against an approximate expected-maximum Sharpe null derived from the declared number of independent trials. The trial count must include all materially explored configurations, not just the final shortlist. Correlated trials make this approximation imperfect; report the assumption.
- **CSCV/PBO:** contiguous observations are split into an even number of equal slices. Every half-slice combination is used in-sample, with the complement out-of-sample. For each split, the in-sample winner is ranked against all candidates out-of-sample. PBO is the fraction of splits where that selected winner lands at or below the OOS median rank.
- **Moving-block bootstrap:** circular blocks preserve some short-range serial dependence. The returned interval is for the mean per-period net return, not a guarantee of future profitability.
- **Regime summary:** groups returns by externally assigned regime labels. Regime labels must be generated without looking forward.

## Important limitations

1. These are building blocks, not a complete walk-forward pipeline. No ASHUR candidate return matrix has yet been wired into them.
2. DSR's expected-maximum approximation assumes a declared trial count and an idealized null; correlated strategy variants reduce the effective number of independent trials. Record both raw and defensible effective trial counts where available.
3. CSCV/PBO requires a complete candidate-by-time return matrix on identical timestamps. Do not fill missing returns with zero without a justified market/execution convention.
4. CSCV is a selection-bias diagnostic, not a substitute for a final untouched chronological holdout.
5. Moving-block bootstrap results depend on block size, sample length, and regime stability. Report sensitivity across multiple block sizes; a narrow interval from a short sample is not proof of edge.
6. The functions do not correct lookahead, survivorship, data snooping, overlapping positions, or execution-model misspecification.
7. Current historical candidate summaries are not sufficient to reconstruct the full synchronized return matrix. Do not infer PBO/DSR from aggregate PF, trade count, or total return alone.

## Required next research integration

- Export synchronized per-bar net returns for every tested candidate, including rejected variants, with explicit timestamp and symbol.
- Freeze a trial registry before the next broad search; record hypotheses, parameters, date range, code commit, and all attempted variants.
- Run DSR using a defensible trial count and report sensitivity to effective-trial assumptions.
- Run CSCV/PBO on the complete candidate matrix; retain split-level results.
- Run moving-block bootstrap at several block sizes and confidence levels.
- Add chronological walk-forward and a genuinely untouched final holdout.
- Break down performance by predeclared market regimes and include trade count / exposure per regime.
- Keep all conclusions research-only until execution costs are calibrated and forward PAPER validation is complete.

## Local test command

```bash
cd trading-lab
python -m unittest -v test_research_validation.py
```
