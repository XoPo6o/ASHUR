"""Statistical validation primitives for ASHUR strategy research.

All inputs are per-period net returns after fees/slippage. This module is
research-only: it does not approve strategies or touch the trading worker.
"""
from __future__ import annotations

from itertools import combinations
import math
import random
from statistics import NormalDist
from typing import Iterable, Sequence


_NORMAL = NormalDist()


def _clean_returns(values: Sequence[float], *, minimum: int = 2) -> list[float]:
    if not isinstance(values, (list, tuple)) or len(values) < minimum:
        raise ValueError(f"returns must be a list/tuple with at least {minimum} observations")
    result = [float(x) for x in values]
    if any(not math.isfinite(x) for x in result):
        raise ValueError("returns must all be finite")
    return result


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def _sample_std(values: Sequence[float]) -> float:
    mean = _mean(values)
    return math.sqrt(sum((x - mean) ** 2 for x in values) / (len(values) - 1))


def _moments(values: Sequence[float]) -> tuple[float, float]:
    mean = _mean(values)
    variance = sum((x - mean) ** 2 for x in values) / len(values)
    if variance <= 0:
        raise ValueError("returns have zero variance")
    sigma = math.sqrt(variance)
    skew = sum(((x - mean) / sigma) ** 3 for x in values) / len(values)
    kurtosis = sum(((x - mean) / sigma) ** 4 for x in values) / len(values)
    return skew, kurtosis


def sharpe_ratio(returns: Sequence[float]) -> float:
    """Unannualized per-period Sharpe; caller owns the sampling frequency."""
    values = _clean_returns(returns, minimum=2)
    sigma = _sample_std(values)
    if sigma == 0:
        raise ValueError("returns have zero variance")
    return _mean(values) / sigma


def probabilistic_sharpe_ratio(
    returns: Sequence[float], benchmark_sharpe: float = 0.0
) -> float:
    """Bailey/López de Prado PSR using per-period Sharpe and sample moments."""
    values = _clean_returns(returns, minimum=3)
    if not math.isfinite(benchmark_sharpe):
        raise ValueError("benchmark_sharpe must be finite")
    observed = sharpe_ratio(values)
    skew, kurtosis = _moments(values)
    denominator_sq = 1.0 - skew * observed + ((kurtosis - 1.0) / 4.0) * observed**2
    if denominator_sq <= 0:
        raise ValueError("PSR variance adjustment is non-positive")
    z = (observed - benchmark_sharpe) * math.sqrt(len(values) - 1) / math.sqrt(denominator_sq)
    return _NORMAL.cdf(z)


def expected_max_sharpe(trials: int) -> float:
    """Approximate expected maximum Sharpe under the null for N independent trials."""
    if isinstance(trials, bool) or not isinstance(trials, int) or trials < 2:
        raise ValueError("trials must be an integer >= 2")
    gamma = 0.5772156649015329
    return (
        (1.0 - gamma) * _NORMAL.inv_cdf(1.0 - 1.0 / trials)
        + gamma * _NORMAL.inv_cdf(1.0 - 1.0 / (trials * math.e))
    )


def deflated_sharpe_ratio(returns: Sequence[float], trials: int) -> float:
    """PSR against the expected-best null Sharpe across the declared trial count."""
    return probabilistic_sharpe_ratio(returns, expected_max_sharpe(trials))


def _average_rank(values: Sequence[float], selected_index: int) -> float:
    target = values[selected_index]
    less = sum(v < target for v in values)
    equal = sum(v == target for v in values)
    return less + (equal + 1) / 2.0


def cscv_pbo(candidate_returns: Sequence[Sequence[float]], partitions: int = 8) -> dict:
    """Combinatorially symmetric cross-validation estimate of PBO.

    Rows are candidate strategies; columns are chronologically ordered,
    equally spaced per-period net returns. Every split uses half the
    contiguous slices in-sample and the complementary half out-of-sample.
    """
    if not isinstance(candidate_returns, (list, tuple)) or len(candidate_returns) < 2:
        raise ValueError("at least two candidate return series are required")
    rows = [_clean_returns(row, minimum=4) for row in candidate_returns]
    width = len(rows[0])
    if any(len(row) != width for row in rows):
        raise ValueError("all candidate series must have equal length")
    if isinstance(partitions, bool) or not isinstance(partitions, int) or partitions < 4 or partitions % 2:
        raise ValueError("partitions must be an even integer >= 4")
    if width % partitions:
        raise ValueError("observation count must be divisible by partitions")

    block = width // partitions
    slice_means = [
        [_mean(row[i * block:(i + 1) * block]) for i in range(partitions)]
        for row in rows
    ]
    half = partitions // 2
    lambdas: list[float] = []
    selected_oos_percentiles: list[float] = []
    for in_slices in combinations(range(partitions), half):
        in_set = set(in_slices)
        out_slices = [i for i in range(partitions) if i not in in_set]
        in_scores = [sum(row[i] for i in in_slices) / half for row in slice_means]
        out_scores = [sum(row[i] for i in out_slices) / half for row in slice_means]
        winner = max(range(len(rows)), key=lambda i: (in_scores[i], -i))
        rank = _average_rank(out_scores, winner)
        percentile = rank / (len(rows) + 1.0)
        # Clip only to keep logit finite in exact edge cases.
        clipped = min(1.0 - 1e-12, max(1e-12, percentile))
        lambdas.append(math.log(clipped / (1.0 - clipped)))
        selected_oos_percentiles.append(percentile)

    return {
        "pbo": sum(value <= 0.0 for value in lambdas) / len(lambdas),
        "splits": len(lambdas),
        "median_lambda": sorted(lambdas)[len(lambdas) // 2],
        "selected_oos_percentiles": selected_oos_percentiles,
        "lambdas": lambdas,
        "partitions": partitions,
        "candidate_count": len(rows),
        "observations_per_candidate": width,
    }


def moving_block_bootstrap_mean_ci(
    returns: Sequence[float],
    *,
    block_size: int = 5,
    iterations: int = 2000,
    confidence: float = 0.95,
    seed: int = 20261201,
) -> dict:
    """Circular moving-block bootstrap CI for mean per-period net return."""
    values = _clean_returns(returns, minimum=2)
    if isinstance(block_size, bool) or not isinstance(block_size, int) or not 1 <= block_size <= len(values):
        raise ValueError("block_size must be an integer between 1 and sample length")
    if isinstance(iterations, bool) or not isinstance(iterations, int) or iterations < 100:
        raise ValueError("iterations must be an integer >= 100")
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be between 0 and 1")
    rng = random.Random(seed)
    n = len(values)
    estimates = []
    blocks_needed = math.ceil(n / block_size)
    for _ in range(iterations):
        sample: list[float] = []
        for _ in range(blocks_needed):
            start = rng.randrange(n)
            sample.extend(values[(start + j) % n] for j in range(block_size))
        estimates.append(_mean(sample[:n]))
    estimates.sort()

    def quantile(p: float) -> float:
        position = (len(estimates) - 1) * p
        lower = math.floor(position)
        upper = math.ceil(position)
        if lower == upper:
            return estimates[lower]
        return estimates[lower] * (upper - position) + estimates[upper] * (position - lower)

    alpha = (1.0 - confidence) / 2.0
    return {
        "mean": _mean(values),
        "lower": quantile(alpha),
        "upper": quantile(1.0 - alpha),
        "confidence": confidence,
        "iterations": iterations,
        "block_size": block_size,
        "seed": seed,
    }


def regime_summary(regimes: Sequence[str], returns: Sequence[float]) -> dict:
    """Summarize net return distribution by externally assigned market regime."""
    values = _clean_returns(returns, minimum=1)
    if not isinstance(regimes, (list, tuple)) or len(regimes) != len(values):
        raise ValueError("regimes and returns must have equal length")
    grouped: dict[str, list[float]] = {}
    for regime, value in zip(regimes, values):
        if not isinstance(regime, str) or not regime.strip():
            raise ValueError("regime labels must be non-empty strings")
        grouped.setdefault(regime, []).append(value)
    return {
        key: {
            "observations": len(group),
            "mean_return": _mean(group),
            "total_compounded_return": math.prod(1.0 + x for x in group) - 1.0,
            "win_rate": sum(x > 0 for x in group) / len(group),
        }
        for key, group in sorted(grouped.items())
    }
