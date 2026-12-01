"""Build B5 diagnostics from aligned held-out equity curves for six or 54 candidates."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from statistical_validation import (
    circular_block_bootstrap,
    cscv_pbo,
    deflated_sharpe_ratio,
    sharpe_ratio,
)


def build_report(
    payload: dict,
    *,
    trials: int = 54,
    candidate_payload: dict | None = None,
    registry_payload: dict | None = None,
) -> dict:
    results = payload.get("results")
    if not isinstance(results, list) or len(results) != 6:
        raise ValueError("exact-live-six input must contain exactly six strategy results")
    results = list(results)
    full_universe = candidate_payload is not None
    if full_universe:
        candidates = candidate_payload.get("results")
        if not isinstance(candidates, list) or len(candidates) != 48:
            raise ValueError("cross-asset candidate input must contain exactly 48 results")
        if registry_payload is None:
            raise ValueError("full-universe analysis requires the frozen research registry")
        registry = registry_payload
        protocol = registry.get("common_protocol", {})
        hypotheses = {item["name"] for item in registry.get("cross_asset_hypotheses", [])}
        symbols = set(protocol.get("symbols_cross_asset", []))
        timeframes = set(protocol.get("timeframes_cross_asset", []))
        expected_combinations = {
            (hypothesis, symbol, timeframe)
            for hypothesis in hypotheses for symbol in symbols for timeframe in timeframes
        }
        actual_combinations = [
            (item.get("candidate"), item.get("symbol"), item.get("timeframe"))
            for item in candidates
        ]
        if len(actual_combinations) != len(set(actual_combinations)):
            raise ValueError("duplicate cross-asset candidate combination")
        if set(actual_combinations) != expected_combinations:
            raise ValueError("cross-asset results do not exactly match the frozen registry")
        expected_live_ids = {item["strategy_id"] for item in registry.get("live_paper_strategies", [])}
        actual_live_ids = {item.get("strategy_id") for item in results}
        if actual_live_ids != expected_live_ids:
            raise ValueError("exact-live-six results do not match the frozen registry")
        if registry.get("status") != "FROZEN_RESEARCH_REGISTRY":
            raise ValueError("research registry is not frozen")
        if registry.get("known_trial_count") != 54 or registry.get("cross_asset_trial_count") != 48:
            raise ValueError("frozen registry trial counts must be 48 + 6 = 54")

        expected_splits = registry["common_protocol"]["chronological_splits"]
        expected_split_values = [
            expected_splits["train"],
            expected_splits["validation"],
            expected_splits["held_out_test"],
        ]
        for config in (payload.get("config", {}), candidate_payload.get("config", {})):
            if config.get("train_validation_test") != expected_split_values:
                raise ValueError("research split configuration differs from frozen registry")
            for field, registry_field in (
                ("fee_each_side", "fee_rate_each_side"),
                ("slippage_each_side", "slippage_rate_each_side"),
                ("risk_per_trade", "risk_per_trade_fraction"),
                ("max_notional_fraction", "max_notional_fraction"),
                ("stop_atr_multiple", "atr_stop_multiple"),
                ("target_r_multiple", "reward_risk_multiple"),
            ):
                if not np.isclose(float(config.get(field, np.nan)), float(protocol[registry_field])):
                    raise ValueError(f"research config {field} differs from frozen registry")
        for config, equity_key in (
            (payload["config"], "starting_equity_per_strategy_usdt"),
            (candidate_payload["config"], "starting_equity_per_candidate_usdt"),
        ):
            if not np.isclose(float(config.get(equity_key, np.nan)), float(protocol["initial_equity_usdt"])):
                raise ValueError("research starting equity differs from frozen registry")

        for candidate in candidates:
            candidate = dict(candidate)
            symbol = str(candidate.get("symbol", "")).replace("/", "")
            candidate["strategy_id"] = (
                f"{candidate.get('candidate', 'UNKNOWN')}_{symbol}_{candidate.get('timeframe', 'UNKNOWN')}"
            )
            results.append(candidate)
    if len(results) != (54 if full_universe else 6):
        raise ValueError("unexpected candidate universe size")

    daily_equities = {}
    source_ranges = {}
    for result in results:
        strategy_id = result.get("strategy_id")
        points = result.get("test_equity_curve")
        if not strategy_id or not isinstance(points, list) or len(points) < 8:
            raise ValueError(f"missing/insufficient test equity curve for {strategy_id!r}")
        frame = pd.DataFrame(points)
        if not {"timestamp", "equity_usdt"}.issubset(frame.columns):
            raise ValueError(f"malformed equity points for {strategy_id}")
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True, errors="raise")
        frame["equity_usdt"] = pd.to_numeric(frame["equity_usdt"], errors="raise")
        if frame["timestamp"].isna().any() or frame["timestamp"].duplicated().any():
            raise ValueError(f"missing or duplicate timestamps for {strategy_id}")
        if not np.isfinite(frame["equity_usdt"]).all():
            raise ValueError(f"non-finite equity for {strategy_id}")
        if (frame["equity_usdt"] <= 0).any():
            raise ValueError(f"non-positive equity for {strategy_id}")
        frame = frame.sort_values("timestamp")
        # A candle close at exactly 00:00 UTC belongs to the day that just ended.
        frame["utc_day"] = (frame["timestamp"] - pd.Timedelta(nanoseconds=1)).dt.normalize()
        daily = frame.groupby("utc_day", sort=True)["equity_usdt"].last()
        daily_equities[strategy_id] = daily
        source_ranges[strategy_id] = {
            "first_mark_utc": frame["timestamp"].iloc[0].isoformat(),
            "last_mark_utc": frame["timestamp"].iloc[-1].isoformat(),
            "daily_marks": int(daily.size),
        }

    common_start = max(series.index.min() for series in daily_equities.values())
    common_end = min(series.index.max() for series in daily_equities.values())
    if common_end <= common_start:
        raise ValueError("strategy test curves have no common daily date range")
    dates = pd.date_range(common_start, common_end, freq="D", tz="UTC")
    aligned_equity = pd.DataFrame({
        key: series.reindex(dates)
        for key, series in daily_equities.items()
    }, index=dates)
    if aligned_equity.isna().any().any():
        missing_counts = aligned_equity.isna().sum()
        affected = {key: int(value) for key, value in missing_counts.items() if value}
        raise ValueError(
            "daily equity alignment contains missing daily marks; refusing to "
            f"forward-fill returns: {affected}"
        )
    daily_returns = aligned_equity.pct_change(fill_method=None).iloc[1:]
    if len(daily_returns) < 30 or not np.isfinite(daily_returns.to_numpy()).all():
        raise ValueError("common daily return matrix must contain >=30 finite rows")

    matrix = daily_returns.to_numpy(dtype=float)
    pbo = cscv_pbo(matrix, n_splits=4)
    strategy_stats = {}
    for column, strategy_id in enumerate(daily_returns.columns):
        values = daily_returns[strategy_id].to_numpy(dtype=float)
        bootstrap = {
            str(block): circular_block_bootstrap(
                values, block_length=block, replications=1000,
                confidence=0.95, seed=20261201 + block, periods_per_year=365,
            )
            for block in (3, 5, 10)
            if block <= len(values)
        }
        dsr_sensitivity = {}
        for trial_count in sorted({1, 6, trials}):
            try:
                dsr_sensitivity[str(trial_count)] = deflated_sharpe_ratio(
                    values, trials=trial_count, periods_per_year=365
                )
            except ValueError as exc:
                dsr_sensitivity[str(trial_count)] = {"error": str(exc)}
        dsr = dsr_sensitivity[str(trials)]
        sr = sharpe_ratio(values, periods_per_year=365)
        strategy_stats[strategy_id] = {
            "observations_daily": int(len(values)),
            "mean_daily_return": float(np.mean(values)),
            "annualized_sharpe": float(sr) if np.isfinite(sr) else None,
            "net_total_return_pct": float((np.prod(1 + values) - 1) * 100),
            "bootstrap_95pct_by_block_length_days": bootstrap,
            "deflated_sharpe": dsr,
            "deflated_sharpe_sensitivity_by_trial_count": dsr_sensitivity,
        }

    return {
        "schema_version": 1,
        "historical_holdout_status": "CONTAMINATED_FOR_FINAL_SELECTION",
        "selection_eligibility": "DIAGNOSTIC_ONLY",
        "promotion_eligible": False,
        "required_next_step": (
            "Run an untouched prospective shadow observation period; this historical "
            "holdout must not be used to select or promote a strategy."
        ),
        "analysis": (
            "registered_54_candidate_held_out_test_daily_mark_to_market"
            if full_universe else "exact_live_six_held_out_test_daily_mark_to_market"
        ),
        "period_start_utc": dates[0].isoformat(),
        "period_end_utc": dates[-1].isoformat(),
        "daily_return_observations": int(len(daily_returns)),
        "periods_per_year": 365,
        "return_convention": "synchronized daily mark-to-market equity returns; fees and slippage included by source simulator",
        "strategies": strategy_stats,
        "cscv_pbo": {
            **pbo,
            "candidate_universe": (
                "48 cross-asset candidates plus six exact-live strategies (54 total)"
                if full_universe else "six exact-live strategies only"
            ),
            "limitation": (
                "Full registered 54-candidate universe, but earlier unregistered experiments may still be missing; not final approval."
                if full_universe else
                "Exploratory subset PBO; not the full 48+ candidate research universe. Do not use as final strategy approval."
            ),
        },
        "dsr_trial_assumption": {
            "trials_used": trials,
            "status": "minimum documented search count, not guaranteed exhaustive",
            "sensitivity_cases": {
                "1": "no multiple-testing adjustment",
                "6": "six exact-live strategies only",
                "54": "registered minimum candidate universe",
            },
            "effective_independent_trial_count": "unknown; correlated strategy candidates violate the independent-trial approximation",
            "known_context": "48 cross-asset candidate combinations plus six exact-live strategies were previously screened; earlier unregistered experiments may increase the true trial count.",
        },
        "source_curve_ranges": source_ranges,
        "limitations": [
            (
                "All 54 registered candidates are included; earlier unregistered experiments may still be missing."
                if full_universe else
                "Only exact-live-six strategies are included; full candidate-universe CSCV requires aligned return curves for every tried candidate."
            ),
            "The 54-trial DSR count is a documented minimum, not an exhaustive experiment registry.",
            "Bootstrap block-length sensitivity is reported for 3, 5 and 10 days; regime and sample-size sensitivity still need review.",
            "This report is research-only and does not qualify any strategy.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="research-output/live_six_research.json")
    parser.add_argument("--output", default="research-output/b5_statistical_validation.json")
    parser.add_argument("--candidate-input", default=None)
    parser.add_argument("--registry", default="research_registry.json")
    parser.add_argument("--trials", type=int, default=54)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("--trials must be >=1")
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    candidate_payload = (
        json.loads(Path(args.candidate_input).read_text(encoding="utf-8"))
        if args.candidate_input else None
    )
    registry_payload = (
        json.loads(Path(args.registry).read_text(encoding="utf-8"))
        if candidate_payload is not None else None
    )
    report = build_report(
        payload, trials=args.trials,
        candidate_payload=candidate_payload,
        registry_payload=registry_payload,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    print(json.dumps({
        "status": "B5_STATISTICAL_REPORT_COMPLETE",
        "period_start_utc": report["period_start_utc"],
        "period_end_utc": report["period_end_utc"],
        "daily_observations": report["daily_return_observations"],
        "strategies": len(report["strategies"]),
        "candidate_universe": report["cscv_pbo"]["candidate_universe"],
        "cscv_pbo": report["cscv_pbo"]["pbo"],
        "output": str(output),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
