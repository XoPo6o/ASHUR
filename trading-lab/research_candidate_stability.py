"""Train-only parameter stability study for ASHUR's two most promising BNB 4h candidates.

The original held-out test segment is deliberately not evaluated or read here.
Candidate parameters are ranked on the training segment only; validation is used
once as a confirmation screen. No live worker, exchange credentials, or ledger.
"""
import json
from pathlib import Path

import research_live_six as research
import strategy_lab_v3 as lab

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "candidate_stability_research.json"
TRAIN_FRACTION = 0.60
VALIDATION_FRACTION = 0.20
MIN_TRAIN_TRADES = 8
MIN_VALIDATION_TRADES = 4


def candidate_grid(strategy_id):
    if strategy_id == "BNB_4H_KELTNER_ADX":
        return [
            {"channel_atr": channel, "adx_min": adx}
            for channel in (1.5, 1.75, 2.0, 2.25, 2.5)
            for adx in (12, 15, 18, 20, 25)
        ]
    if strategy_id == "BNB_4H_ADX_TREND":
        return [{"adx_min": adx} for adx in (15, 18, 20, 22, 25, 28, 30)]
    raise ValueError(f"Unsupported candidate: {strategy_id}")


def rank_key(row):
    metrics = row["train"]
    pf = metrics.get("profit_factor")
    pf_value = float(pf) if isinstance(pf, (int, float)) else (99.0 if pf == "inf" else -1.0)
    return (
        metrics.get("return_pct", -999),
        pf_value,
        metrics.get("trades", 0),
    )


def run_candidate(x, strategy_id, params, train_end, validation_end):
    base_entry, base_exit = lab.STRATEGIES[
        "keltner_breakout_adx" if strategy_id == "BNB_4H_KELTNER_ADX" else "adx_trend_filter"
    ]
    if strategy_id == "BNB_4H_KELTNER_ADX":
        entry = (
            (x.close > (x.ema20 + float(params["channel_atr"]) * x.atr))
            & (x.ema50 > x.ema200)
            & (x.adx > float(params["adx_min"]))
        )
    else:
        entry = (
            (x.ema50 > x.ema200)
            & (x.adx > float(params["adx_min"]))
            & (x.close > x.ema50)
        )
    suffix = str(len(lab.STRATEGIES))
    entry_col = f"candidate_entry_{suffix}"
    x[entry_col] = entry.fillna(False)
    signal_name = f"candidate_{suffix}"
    lab.STRATEGIES[signal_name] = (entry_col, base_exit)
    try:
        train = research.simulate_detailed(x, signal_name, 205, train_end)
        validation = research.simulate_detailed(x, signal_name, train_end, validation_end)
    finally:
        lab.STRATEGIES.pop(signal_name, None)
    return {
        "parameters": params,
        "train": {k: v for k, v in train.items() if k != "trades_detail"},
        "validation": {k: v for k, v in validation.items() if k != "trades_detail"},
    }


def research_strategy(config):
    x = research.prepare_frame(config)
    x.attrs["timeframe"] = config["timeframe"]
    n = len(x)
    train_end = int(n * TRAIN_FRACTION)
    validation_end = int(n * (TRAIN_FRACTION + VALIDATION_FRACTION))
    baseline_name = config["signal"]
    baseline_train = research.simulate_detailed(x, baseline_name, 205, train_end)
    baseline_validation = research.simulate_detailed(x, baseline_name, train_end, validation_end)

    candidates = [
        run_candidate(x, config["id"], params, train_end, validation_end)
        for params in candidate_grid(config["id"])
    ]
    eligible = [
        row for row in candidates
        if row["train"]["trades"] >= MIN_TRAIN_TRADES
        and isinstance(row["train"]["profit_factor"], (int, float))
        and row["train"]["profit_factor"] > 1.0
        and row["train"]["return_pct"] > 0
    ]
    selected = sorted(eligible, key=rank_key, reverse=True)[:5]
    for row in selected:
        row["validation_gate"] = {
            "minimum_trades_met": row["validation"]["trades"] >= MIN_VALIDATION_TRADES,
            "positive_net_return": row["validation"]["return_pct"] > 0,
            "profit_factor_above_1": (
                isinstance(row["validation"]["profit_factor"], (int, float))
                and row["validation"]["profit_factor"] > 1.0
            ),
        }
        row["validation_gate"]["passed"] = all(row["validation_gate"].values())

    return {
        "strategy_id": config["id"],
        "symbol": config["symbol"],
        "timeframe": config["timeframe"],
        "candles": n,
        "period_start": x.timestamp.iloc[0].isoformat(),
        "period_end": x.timestamp.iloc[-1].isoformat(),
        "split": {
            "train_fraction": TRAIN_FRACTION,
            "validation_fraction": VALIDATION_FRACTION,
            "test_fraction": 1 - TRAIN_FRACTION - VALIDATION_FRACTION,
            "test_segment_accessed": False,
        },
        "baseline": {
            "train": {k: v for k, v in baseline_train.items() if k != "trades_detail"},
            "validation": {k: v for k, v in baseline_validation.items() if k != "trades_detail"},
        },
        "grid_size": len(candidates),
        "eligible_on_train_only": len(eligible),
        "top_candidates_ranked_on_train_only": selected,
        "research_limits": [
            "No held-out test segment is evaluated or used for candidate selection.",
            "Only entry thresholds vary; live exit, sizing, ATR stop, target, fees and slippage remain fixed.",
            "Binance public candles are a historical mirror, not Bybit execution data.",
            "A positive validation result is a research candidate, not proof of a live edge.",
        ],
    }


def main():
    configs = [
        {
            "id": "BNB_4H_KELTNER_ADX", "symbol": "BNB/USDT",
            "timeframe": "4h", "interval_ms": 14_400_000,
            "signal": "keltner_breakout_adx",
        },
        {
            "id": "BNB_4H_ADX_TREND", "symbol": "BNB/USDT",
            "timeframe": "4h", "interval_ms": 14_400_000,
            "signal": "adx_trend_filter",
        },
    ]
    results = [research_strategy(config) for config in configs]
    payload = {
        "method": "train-only parameter ranking; chronological validation confirmation",
        "lookback_days": research.LOOKBACK_DAYS,
        "execution": "closed candle signal; next candle open; existing live fees/slippage and risk model",
        "results": results,
    }
    OUTPUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    for result in results:
        passed = sum(c["validation_gate"]["passed"] for c in result["top_candidates_ranked_on_train_only"])
        print(json.dumps({
            "strategy": result["strategy_id"],
            "grid_size": result["grid_size"],
            "eligible_train": result["eligible_on_train_only"],
            "top5_validation_passed": passed,
            "baseline_validation_return_pct": result["baseline"]["validation"]["return_pct"],
        }))
    print(f"Saved {OUTPUT.name}")


if __name__ == "__main__":
    main()
