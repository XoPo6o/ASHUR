"""Research-only statistical validation utilities for aligned strategy return series.

All inputs are periodic net returns (fees/slippage already deducted), not trade P&L.
No exchange connectivity, order execution, worker imports, or live integration.
"""
from __future__ import annotations

from itertools import combinations
from math import ceil, isfinite, log, sqrt
from statistics import NormalDist
from typing import Iterable

import numpy as np


def _returns_1d(values: Iterable[float], *, min_size: int = 2) -> np.ndarray:
    x = np.asarray(list(values), dtype=float)
    if x.ndim != 1 or x.size < min_size:
        raise ValueError(f"returns must be a 1-D series with at least {min_size} values")
    if not np.isfinite(x).all():
        raise ValueError("returns contain NaN or infinite values")
    return x


def _returns_2d(values: Iterable[Iterable[float]]) -> np.ndarray:
    x = np.asarray(values, dtype=float)
    if x.ndim != 2 or x.shape[0] < 8 or x.shape[1] < 2:
        raise ValueError("returns matrix must have >=8 periods and >=2 strategies")
    if not np.isfinite(x).all():
        raise ValueError("returns matrix contains NaN or infinite values")
    return x


def sharpe_ratio(returns: Iterable[float], periods_per_year: int = 1) -> float:
    """Annualized arithmetic Sharpe; risk-free rate is assumed zero."""
    x = _returns_1d(returns)
    if not isinstance(periods_per_year, int) or periods_per_year < 1:
        raise ValueError("periods_per_year must be a positive integer")
    volatility = float(np.std(x, ddof=1))
    mean_return = float(np.mean(x))
    if volatility <= np.finfo(float).eps * max(1.0, abs(mean_return)):
        return 0.0 if mean_return == 0 else float(np.sign(mean_return) * np.inf)
    return float(np.mean(x) / volatility * sqrt(periods_per_year))


def circular_block_bootstrap(
    returns: Iterable[float],
    *,
    block_length: int | None = None,
    replications: int = 2000,
    confidence: float = 0.95,
    seed: int = 20261201,
    periods_per_year: int = 1,
) -> dict:
    """Circular moving-block bootstrap CI for mean return and annualized Sharpe.

    Blocks preserve short-range serial dependence better than IID resampling.
    This is a diagnostic, not a guarantee that the chosen block length is optimal.
    """
    x = _returns_1d(returns, min_size=8)
    if replications < 100:
        raise ValueError("replications must be >=100")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")
    if block_length is None:
        block_length = max(1, int(ceil(x.size ** (1 / 3))))
    if not isinstance(block_length, int) or not 1 <= block_length <= x.size:
        raise ValueError("block_length must be between 1 and sample size")
    if not isinstance(periods_per_year, int) or periods_per_year < 1:
        raise ValueError("periods_per_year must be a positive integer")

    rng = np.random.default_rng(seed)
    starts_needed = int(ceil(x.size / block_length))
    offsets = np.arange(block_length)
    means = np.empty(replications, dtype=float)
    sharpes = np.empty(replications, dtype=float)
    for i in range(replications):
        starts = rng.integers(0, x.size, size=starts_needed)
        indices = ((starts[:, None] + offsets[None, :]) % x.size).ravel()[: x.size]
        sample = x[indices]
        means[i] = np.mean(sample)
        sd = np.std(sample, ddof=1)
        sharpes[i] = (
            np.mean(sample) / sd * sqrt(periods_per_year) if sd > 0 else 0.0
        )

    alpha = (1 - confidence) / 2
    mean_ci = np.quantile(means, [alpha, 1 - alpha])
    sharpe_ci = np.quantile(sharpes, [alpha, 1 - alpha])
    return {
        "observations": int(x.size),
        "block_length": block_length,
        "replications": replications,
        "confidence": confidence,
        "seed": seed,
        "mean_return": float(np.mean(x)),
        "mean_return_ci": [float(v) for v in mean_ci],
        "annualized_sharpe": sharpe_ratio(x, periods_per_year),
        "annualized_sharpe_ci": [float(v) for v in sharpe_ci],
    }


def deflated_sharpe_ratio(
    returns: Iterable[float],
    *,
    trials: int,
    periods_per_year: int = 1,
) -> dict:
    """Bailey-López de Prado DSR probability, accounting for multiple trials.

    Uses the sample per-period Sharpe (not annualized) in the DSR formula.
    Kurtosis is Pearson kurtosis (normal distribution = 3). Assumes independent
    strategy trials for the expected-maximum approximation; correlated trials
    make the effective trial count smaller and should be documented separately.
    """
    x = _returns_1d(returns, min_size=3)
    if not isinstance(trials, int) or trials < 1:
        raise ValueError("trials must be a positive integer")
    if not isinstance(periods_per_year, int) or periods_per_year < 1:
        raise ValueError("periods_per_year must be a positive integer")

    sd = float(np.std(x, ddof=1))
    if sd <= np.finfo(float).eps * max(1.0, abs(float(np.mean(x)))):
        raise ValueError("DSR undefined for a zero-volatility return series")
    sr = float(np.mean(x) / sd)
    centered = x - np.mean(x)
    m2 = float(np.mean(centered ** 2))
    skew = float(np.mean(centered ** 3) / (m2 ** 1.5)) if m2 > 0 else 0.0
    kurtosis = float(np.mean(centered ** 4) / (m2 ** 2)) if m2 > 0 else 3.0

    sr_variance = (
        1 - skew * sr + ((kurtosis - 1) / 4) * (sr ** 2)
    ) / (x.size - 1)
    if not isfinite(sr_variance) or sr_variance <= 0:
        raise ValueError("DSR sampling variance is not positive and finite")
    sr_std = sqrt(sr_variance)

    if trials == 1:
        expected_max_sr = 0.0
    else:
        normal = NormalDist()
        euler_gamma = 0.5772156649015329
        z1 = normal.inv_cdf(1 - 1 / trials)
        z2 = normal.inv_cdf(1 - 1 / (trials * np.e))
        expected_max_sr = sr_std * (
            (1 - euler_gamma) * z1 + euler_gamma * z2
        )

    z_score = (sr - expected_max_sr) / sr_std
    probability = NormalDist().cdf(z_score)
    return {
        "observations": int(x.size),
        "trials": trials,
        "sample_sharpe_per_period": sr,
        "annualized_sharpe": sr * sqrt(periods_per_year),
        "sample_skewness": skew,
        "sample_kurtosis_pearson": kurtosis,
        "expected_max_sharpe_benchmark": expected_max_sr,
        "sharpe_sampling_std": sr_std,
        "dsr_z_score": z_score,
        "dsr_probability": probability,
        "interpretation": "model-based probability that observed Sharpe exceeds the selection-adjusted expected-maximum benchmark; not the probability that true Sharpe is positive and not a strategy approval",
    }


def cscv_pbo(returns_matrix: Iterable[Iterable[float]], *, n_splits: int = 4) -> dict:
    """Combinatorially symmetric cross-validation estimate of Probability of Backtest Overfitting.

    Matrix shape is periods x candidate strategies. Periods are split into 2S
    contiguous blocks. For each unique IS/OOS partition, choose the highest
    in-sample Sharpe and measure its relative OOS rank. PBO is the fraction of
    partitions where that rank is below the OOS median (logit < 0).
    """
    x = _returns_2d(returns_matrix)
    if not isinstance(n_splits, int) or n_splits < 2:
        raise ValueError("n_splits must be an integer >=2")
    n_blocks = 2 * n_splits
    if x.shape[0] < n_blocks:
        raise ValueError("not enough periods for requested CSCV splits")

    blocks = [b for b in np.array_split(np.arange(x.shape[0]), n_blocks) if b.size]
    if len(blocks) != n_blocks:
        raise ValueError("CSCV requires non-empty contiguous blocks")

    logits = []
    selected = []
    # Fix block zero in IS to avoid counting each partition and its complement twice.
    for chosen_tail in combinations(range(1, n_blocks), n_splits - 1):
        is_blocks = (0,) + chosen_tail
        oos_blocks = tuple(i for i in range(n_blocks) if i not in is_blocks)
        is_idx = np.concatenate([blocks[i] for i in is_blocks])
        oos_idx = np.concatenate([blocks[i] for i in oos_blocks])
        is_sharpes = np.array([sharpe_ratio(x[is_idx, j]) for j in range(x.shape[1])])
        winner = int(np.argmax(is_sharpes))
        oos_sharpes = np.array([sharpe_ratio(x[oos_idx, j]) for j in range(x.shape[1])])
        winner_oos = float(oos_sharpes[winner])
        less = int(np.sum(oos_sharpes < winner_oos))
        equal = int(np.sum(np.isclose(oos_sharpes, winner_oos, rtol=1e-10, atol=1e-12)))
        omega = (less + 0.5 * equal) / x.shape[1]
        # Clip exact endpoints to keep the logit finite.
        omega = min(1 - 1e-12, max(1e-12, omega))
        logits.append(log(omega / (1 - omega)))
        selected.append(winner)

    values = np.asarray(logits, dtype=float)
    return {
        "periods": int(x.shape[0]),
        "strategies": int(x.shape[1]),
        "n_splits": n_splits,
        "partitions": int(values.size),
        "pbo": float(np.mean(values < 0)),
        "median_logit": float(np.median(values)),
        "mean_logit": float(np.mean(values)),
        "selected_strategy_counts": {
            str(i): int(selected.count(i)) for i in range(x.shape[1])
        },
        "warning": "CSCV is only as valid as the aligned return matrix and candidate universe; overlapping/contaminated holdouts remain a research limitation.",
    }
