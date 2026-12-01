"""Aligned return-correlation diagnostics for portfolio risk research.

Positive correlation is reported as concentration information only. This module
never nets correlated exposures or authorizes entries.
"""
from __future__ import annotations

from itertools import combinations
import math
from typing import Mapping, Sequence


DEFAULT_CORRELATION_BUCKETS = {
    # Overlapping buckets are intentional: every spot asset shares broad crypto
    # market risk, while BNB/SOL also share a higher-beta alt-L1 concentration.
    "CRYPTO_MARKET": ("BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT"),
    "MAJOR_CRYPTO": ("BTC/USDT", "ETH/USDT"),
    "ALT_L1": ("BNB/USDT", "SOL/USDT"),
}


def summarize_correlation_bucket_risk(
    snapshot: Mapping,
    *,
    buckets: Mapping[str, Sequence[str]] = DEFAULT_CORRELATION_BUCKETS,
) -> dict:
    """Report overlapping conservative bucket risk without netting or authorizing."""
    if not isinstance(snapshot, Mapping):
        raise ValueError("portfolio snapshot must be a mapping")
    if snapshot.get("complete") is not True:
        return {
            "status": "INCOMPLETE_PORTFOLIO",
            "buckets": {},
            "unmapped_symbols": [],
            "warning": "Incomplete marks prevent reliable bucket-risk aggregation.",
        }
    equity = snapshot.get("equity")
    if isinstance(equity, bool):
        raise ValueError("portfolio equity must be numeric, not boolean")
    try:
        equity = float(equity)
    except (TypeError, ValueError) as exc:
        raise ValueError("portfolio equity must be numeric") from exc
    if not math.isfinite(equity) or equity <= 0:
        raise ValueError("portfolio equity must be finite and positive")
    risk_by_symbol = snapshot.get("open_risk_by_symbol")
    if not isinstance(risk_by_symbol, Mapping):
        raise ValueError("open_risk_by_symbol must be a mapping")
    normalized_risk = {}
    for symbol, raw_risk in risk_by_symbol.items():
        if not isinstance(symbol, str) or not symbol.strip():
            raise ValueError("risk symbol must be a non-empty string")
        if isinstance(raw_risk, bool):
            raise ValueError(f"{symbol} risk must be numeric, not boolean")
        try:
            risk = float(raw_risk)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{symbol} risk must be numeric") from exc
        if not math.isfinite(risk) or risk < 0:
            raise ValueError(f"{symbol} risk must be finite and non-negative")
        normalized_risk[symbol] = risk
    output = {}
    covered = set()
    for bucket, symbols in buckets.items():
        if (not isinstance(bucket, str) or not bucket.strip()
                or not isinstance(symbols, Sequence) or isinstance(symbols, (str, bytes))
                or not symbols):
            raise ValueError("bucket names and symbol lists must be non-empty")
        if any(not isinstance(symbol, str) or not symbol.strip() for symbol in symbols):
            raise ValueError(f"invalid symbols in bucket {bucket}")
        if len(set(symbols)) != len(symbols):
            raise ValueError(f"duplicate symbols in bucket {bucket}")
        covered.update(symbols)
        risk = sum(normalized_risk.get(symbol, 0.0) for symbol in symbols)
        if not math.isfinite(risk):
            raise ValueError(f"{bucket} aggregated risk is not finite")
        output[bucket] = {
            "symbols": list(symbols),
            "open_stop_risk": risk,
            "equity_pct": risk / equity * 100,
        }
    return {
        "status": "COMPLETE",
        "buckets": output,
        "unmapped_symbols": sorted(set(normalized_risk) - covered),
        "warning": (
            "Buckets overlap intentionally and are descriptive concentration views. "
            "Do not net exposures or treat these diagnostics as entry authorization."
        ),
    }


def _finite_returns(series: Mapping[str, float], strategy_id: str) -> dict[str, float]:
    if not isinstance(series, Mapping) or not series:
        raise ValueError(f"{strategy_id} returns must be a non-empty timestamp mapping")
    normalized = {}
    for timestamp, value in series.items():
        if not isinstance(timestamp, str) or not timestamp.strip():
            raise ValueError(f"{strategy_id} contains an invalid timestamp key")
        if isinstance(value, bool):
            raise ValueError(f"{strategy_id} contains a boolean return")
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{strategy_id} contains a non-numeric return") from exc
        if not math.isfinite(number):
            raise ValueError(f"{strategy_id} contains a non-finite return")
        normalized[timestamp] = number
    return normalized


def summarize_return_correlations(
    returns_by_strategy: Mapping[str, Mapping[str, float]],
    *,
    min_observations: int = 30,
    high_correlation_threshold: float = 0.80,
) -> dict:
    """Calculate Pearson correlations on the exact common timestamp intersection.

    Missing timestamps are not filled with zero. Strategies with zero variance
    produce undefined pairs, not fabricated zero correlations.
    """
    if not isinstance(returns_by_strategy, Mapping) or len(returns_by_strategy) < 2:
        raise ValueError("at least two strategy return series are required")
    if isinstance(min_observations, bool) or not isinstance(min_observations, int) or min_observations < 3:
        raise ValueError("min_observations must be an integer >= 3")
    if isinstance(high_correlation_threshold, bool):
        raise ValueError("high_correlation_threshold must be numeric, not boolean")
    if isinstance(high_correlation_threshold, bool):
        raise ValueError("high_correlation_threshold must be numeric, not boolean")
    threshold = float(high_correlation_threshold)
    if not math.isfinite(threshold) or not 0 < threshold <= 1:
        raise ValueError("high_correlation_threshold must be finite and in (0, 1]")

    series = {}
    for strategy_id, values in returns_by_strategy.items():
        if not isinstance(strategy_id, str):
            raise ValueError("strategy IDs must be strings")
        key = strategy_id.strip()
        if not key or key in series:
            raise ValueError("strategy IDs must be unique non-empty strings")
        series[key] = _finite_returns(values, key)

    common_timestamps = sorted(set.intersection(*(set(v) for v in series.values())))
    if len(common_timestamps) < min_observations:
        raise ValueError(
            f"only {len(common_timestamps)} common observations; "
            f"need at least {min_observations}"
        )

    aligned = {
        strategy_id: [values[timestamp] for timestamp in common_timestamps]
        for strategy_id, values in series.items()
    }
    moments = {}
    for strategy_id, values in aligned.items():
        mean = sum(values) / len(values)
        centered = [value - mean for value in values]
        variance = sum(value * value for value in centered) / len(values)
        moments[strategy_id] = (mean, centered, variance)

    pairs = []
    high_positive_pairs = []
    undefined_pairs = []
    defined_correlations = []
    for left, right in combinations(sorted(series), 2):
        _, left_centered, left_variance = moments[left]
        _, right_centered, right_variance = moments[right]
        if left_variance <= 0 or right_variance <= 0:
            pair = {
                "left": left,
                "right": right,
                "correlation": None,
                "high_positive_correlation": None,
                "reason": "ZERO_VARIANCE_SERIES",
            }
            undefined_pairs.append(pair)
        else:
            covariance = sum(
                a * b for a, b in zip(left_centered, right_centered)
            ) / len(common_timestamps)
            correlation = covariance / math.sqrt(left_variance * right_variance)
            correlation = max(-1.0, min(1.0, correlation))
            high_positive = correlation >= threshold
            pair = {
                "left": left,
                "right": right,
                "correlation": correlation,
                "high_positive_correlation": high_positive,
            }
            defined_correlations.append(correlation)
            if high_positive:
                high_positive_pairs.append(pair)
        pairs.append(pair)

    return {
        "status": "COMPLETE" if not undefined_pairs else "PARTIAL_UNDEFINED_CORRELATION",
        "common_observations": len(common_timestamps),
        "period_start": common_timestamps[0],
        "period_end": common_timestamps[-1],
        "strategy_ids": sorted(series),
        "coverage_on_common_intersection": {
            strategy_id: len(common_timestamps) / len(values)
            for strategy_id, values in series.items()
        },
        "high_correlation_threshold": threshold,
        "pairs": pairs,
        "high_positive_pairs": high_positive_pairs,
        "undefined_pairs": undefined_pairs,
        "max_positive_correlation": (
            max((value for value in defined_correlations if value > 0), default=None)
        ),
        "mean_absolute_correlation": (
            sum(abs(value) for value in defined_correlations) / len(defined_correlations)
            if defined_correlations else None
        ),
        "warning": "Correlation is descriptive, regime-dependent and not a substitute for portfolio stress testing. Negative correlations are not automatically netted against open risk.",
    }
