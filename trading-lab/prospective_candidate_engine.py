"""Deterministic research-only signal and long-only spot replay engine for B8.

Signals are evaluated on fully closed candles. Entries occur at the following open.
The engine has no exchange client, worker imports, network access, or order capability.
"""
from __future__ import annotations

import math
import pandas as pd

import strategy_lab_v3 as lab

CANDIDATES = {
    "EMA20_RECLAIM_TREND": "ema20_reclaim_trend",
    "EMA_PULLBACK_RSI40": "ema_pullback_rsi40",
    "TRIPLE_HORIZON_MOMENTUM": "triple_momentum_all",
    "DONCHIAN20_ADX_VOLUME": "donchian20_adx_volume",
    "KELTNER_BREAKOUT_ADX": "keltner_breakout_adx",
    "SUPERTREND_10_3": "supertrend_10_3",
}


def prepare_candidate_frame(ohlcv: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    required = {"timestamp", "open", "high", "low", "close", "volume"}
    if not required.issubset(ohlcv.columns):
        raise ValueError(f"missing OHLCV fields: {sorted(required - set(ohlcv.columns))}")
    x = ohlcv.copy().reset_index(drop=True)
    x["timestamp"] = pd.to_datetime(x["timestamp"], utc=True, errors="raise")
    if x["timestamp"].duplicated().any() or not x["timestamp"].is_monotonic_increasing:
        raise ValueError("timestamps must be unique and increasing")
    interval_ms = {"15m": 900_000, "1h": 3_600_000}.get(timeframe)
    if interval_ms is None:
        raise ValueError("unsupported candidate timeframe")
    expected = pd.Timedelta(milliseconds=interval_ms)
    if not x["timestamp"].diff().dropna().eq(expected).all():
        raise ValueError("OHLCV candle gap or irregular interval")
    for col in ("open", "high", "low", "close", "volume"):
        x[col] = pd.to_numeric(x[col], errors="raise")
        if not x[col].map(math.isfinite).all():
            raise ValueError(f"non-finite {col}")
    x = lab.signal_columns(lab.indicators(x))
    prev = x.shift(1)
    x["volume_sma20"] = x.volume.rolling(20).mean()
    x["ema20_reclaim_trend_entry"] = (
        (x.ema50 > x.ema200) & (x.ema20 > x.ema50) &
        (prev.close <= prev.ema20) & (x.close > x.ema20) & (x.adx > 15)
    )
    x["ema20_reclaim_trend_exit"] = (x.close < x.ema50) | (x.ema20 < x.ema50)
    x["ema_pullback_rsi40_entry"] = (
        (x.ema50 > x.ema200) & (prev.rsi < 40) & (x.rsi >= 40) & (x.close > x.ema50)
    )
    x["ema_pullback_rsi40_exit"] = (x.rsi < 40) | (x.close < x.ema50)
    x["triple_momentum_all_entry"] = (
        (x.ret20 > 0) & (x.ret60 > 0) & (x.ret120 > 0) &
        (x.close > x.ema200) & (x.adx > 15)
    )
    x["triple_momentum_all_exit"] = (x.ret20 < 0) | (x.close < x.ema200)
    x["donchian20_adx_volume_entry"] = (
        (x.close > x.donchian20) & (x.close > x.ema200) &
        (x.adx > 20) & (x.volume > 1.2 * x.volume_sma20)
    )
    x["donchian20_adx_volume_exit"] = (x.close < x.donchian10low) | (x.close < x.ema200)
    lab.STRATEGIES.update({
        "ema20_reclaim_trend": ("ema20_reclaim_trend_entry", "ema20_reclaim_trend_exit"),
        "ema_pullback_rsi40": ("ema_pullback_rsi40_entry", "ema_pullback_rsi40_exit"),
        "triple_momentum_all": ("triple_momentum_all_entry", "triple_momentum_all_exit"),
        "donchian20_adx_volume": ("donchian20_adx_volume_entry", "donchian20_adx_volume_exit"),
    })
    return x


def replay_daily(x: pd.DataFrame, candidate: str, symbol: str, timeframe: str,
                 *, observation_start_utc: str, fee_rate: float = lab.FEE_RATE,
                 slippage_rate: float = lab.SLIPPAGE_RATE) -> tuple[list[dict], list[dict]]:
    if candidate not in CANDIDATES:
        raise ValueError(f"unknown candidate: {candidate}")
    if not 0 <= fee_rate < 0.1 or not 0 <= slippage_rate < 0.1:
        raise ValueError("invalid execution cost")
    signal_name = CANDIDATES[candidate]
    entry_col, exit_col = lab.STRATEGIES[signal_name]
    cash, position = float(lab.INITIAL_EQUITY), None
    day_peak = cash
    previous_daily_equity = cash
    daily = []
    trades = []
    interval_ms = {"15m": 900_000, "1h": 3_600_000}.get(timeframe)
    if interval_ms is None:
        raise ValueError("candidate engine supports only frozen 15m and 1h cross-asset timeframes")
    expected_bars_per_day = 86_400_000 // interval_ms
    current_day = None
    day_first_candle_open = None
    day_bar_count = 0
    day_start_cash = cash
    day_fee = 0.0
    day_closed_start = 0
    day_turnover = 0.0
    day_max_dd = 0.0
    day_exposure_bars = 0
    start_stamp = pd.Timestamp(observation_start_utc)
    if start_stamp.tzinfo is None or start_stamp.utcoffset() is None or start_stamp.utcoffset().total_seconds() != 0:
        raise ValueError("observation_start_utc must be timezone-aware UTC")
    warmup = int(x.timestamp.searchsorted(start_stamp, side="left"))
    if warmup < 205:
        raise ValueError("observation start lacks the required 205 closed-candle warmup")
    if warmup >= len(x):
        raise ValueError("observation start is outside available closed-candle history")
    if x.timestamp.iloc[warmup] != start_stamp:
        raise ValueError("observation start must align exactly to a closed-candle boundary")

    def close_position(i, raw_price, reason, gap=False):
        nonlocal cash, position, day_fee, day_turnover
        fill = raw_price * (1 - slippage_rate)
        proceeds = position["qty"] * fill
        exit_fee = proceeds * fee_rate
        cash += proceeds - exit_fee
        fees = position["entry_fee"] + exit_fee
        pnl = proceeds - exit_fee - position["entry_cost"]
        day_fee += exit_fee
        day_turnover += proceeds
        trades.append({
            "candidate_id": f"{candidate}_{symbol.replace('/', '')}_{timeframe}",
            "symbol": symbol, "timeframe": timeframe,
            "entry_at": position["entry_at"],
            "exit_at": x.iloc[i]["timestamp"].isoformat(),
            "entry_fill": position["entry_fill"], "exit_fill": fill,
            "qty": position["qty"], "net_pnl_usdt": pnl,
            "fees_usdt": fees, "entry_fee_usdt": position["entry_fee"],
            "exit_fee_usdt": exit_fee, "reason": reason,
            "bars_held": i - position["entry_i"] + 1,
            "entry_signal_at": position["signal_at"],
            "stop_price": position["stop"], "target_price": position["target"],
        })
        position = None

    for i in range(warmup, len(x)):
        bar, prev = x.iloc[i], x.iloc[i-1]
        was_flat_at_open = position is None
        bar_close = bar["timestamp"] + pd.Timedelta(milliseconds=interval_ms)
        bar_day = (bar_close - pd.Timedelta(nanoseconds=1)).date().isoformat()
        if current_day is None:
            current_day = bar_day
            day_first_candle_open = bar["timestamp"]
            day_start_cash = previous_daily_equity
            day_closed_start = len(trades)
        if bar_day != current_day:
            last_close = float(prev.close)
            mark = cash
            if position:
                mark += position["qty"] * last_close * (1-slippage_rate) * (1-fee_rate)
            day_pnl = mark - previous_daily_equity
            daily.append({
                "utc_date": current_day,
                "starting_equity_usdt": previous_daily_equity,
                "ending_equity_usdt": mark,
                "net_pnl_usdt": day_pnl,
                "fees_usdt": day_fee,
                "slippage_estimate_usdt": day_turnover * slippage_rate + (position["qty"] * last_close * slippage_rate if position else 0.0),
                "closed_trades": len(trades)-day_closed_start,
                "wins": sum(t["net_pnl_usdt"] > 0 for t in trades[day_closed_start:]),
                "losses": sum(t["net_pnl_usdt"] < 0 for t in trades[day_closed_start:]),
                "exposure_pct": 100.0 * day_exposure_bars / max(1, day_bar_count),
                "turnover_usdt": day_turnover,
                "max_intraday_drawdown_pct": day_max_dd,
                "mark_freshness": "FRESH",
                "reconciliation_status": "RECONCILED",
                "candle_count": day_bar_count,
                "gap_count": 0,
                "status": (
                    "VALID"
                    if day_first_candle_open == pd.Timestamp(current_day, tz="UTC")
                    and day_bar_count == expected_bars_per_day
                    else "INVALID_DATA"
                ),
                "data_quality_reason": (
                    None
                    if day_first_candle_open == pd.Timestamp(current_day, tz="UTC")
                    and day_bar_count == expected_bars_per_day
                    else "PARTIAL_UTC_DAY"
                ),
            })
            previous_daily_equity = mark
            current_day = bar_day
            day_first_candle_open = bar["timestamp"]
            day_start_cash = mark
            day_fee = 0.0
            day_closed_start = len(trades)
            day_turnover = 0.0
            day_max_dd = 0.0
            day_peak = mark
            day_exposure_bars = 0
            day_bar_count = 0

        day_bar_count += 1
        if position:
            reason, exit_price = None, None
            if float(bar.open) <= position["stop"]:
                reason, exit_price = "STOP_GAP", float(bar.open)
            elif float(bar.open) >= position["target"]:
                reason, exit_price = "TARGET_GAP", float(bar.open)
            elif float(bar.low) <= position["stop"]:
                reason, exit_price = "STOP", position["stop"]
            elif float(bar.high) >= position["target"]:
                reason, exit_price = "TARGET", position["target"]
            elif bool(prev[exit_col]):
                reason, exit_price = "SIGNAL", float(bar.open)
            if reason:
                close_position(i, exit_price, reason)
        # Entries are decided at this bar's open. If an existing position is
        # stopped/targeted intrabar, do not retroactively re-enter at that same open.
        if was_flat_at_open and position is None and bool(prev[entry_col]):
            atr = float(prev.atr) if pd.notna(prev.atr) else float("nan")
            raw_entry = float(bar.open)
            entry_fill = raw_entry * (1 + slippage_rate)
            stop_distance = lab.ATR_STOP_MULTIPLE * atr
            if math.isfinite(stop_distance) and 0 < stop_distance < entry_fill:
                stop = entry_fill - stop_distance
                stop_fill = stop * (1-slippage_rate)
                risk_per_unit = entry_fill*(1+fee_rate)-stop_fill*(1-fee_rate)
                risk_qty = cash*lab.RISK_PER_TRADE/risk_per_unit if risk_per_unit > 0 else 0
                cap_qty = cash*lab.MAX_NOTIONAL_FRACTION/(entry_fill*(1+fee_rate))
                qty = max(0.0, min(risk_qty, cap_qty))
                entry_notional = qty*entry_fill
                entry_fee = entry_notional*fee_rate
                entry_cost = entry_notional+entry_fee
                if qty > 0 and entry_cost <= cash:
                    cash -= entry_cost
                    position = {
                        "qty":qty,"entry_fill":entry_fill,"entry_fee":entry_fee,
                        "entry_cost":entry_cost,"entry_i":i,"entry_at":bar.timestamp.isoformat(),
                        "signal_at":bar.timestamp.isoformat(),"stop":stop,
                        "target":entry_fill+lab.REWARD_RISK*stop_distance,
                    }
                    day_fee += entry_fee
                    day_turnover += entry_notional
                    # Entry candle is conservative: stop wins if both barriers are touched.
                    if float(bar.low) <= position["stop"]:
                        close_position(i, position["stop"], "ENTRY_BAR_STOP")
                    elif float(bar.high) >= position["target"]:
                        close_position(i, position["target"], "ENTRY_BAR_TARGET")

        if position:
            day_exposure_bars += 1
        mark = cash + (position["qty"]*float(bar.close)*(1-slippage_rate)*(1-fee_rate) if position else 0.0)
        day_peak = max(day_peak, mark)
        day_max_dd = max(day_max_dd, (day_peak-mark)/day_peak*100 if day_peak else 0.0)

    # Flush the final UTC date without forcing an artificial period-end trade.
    if current_day is not None:
        last = x.iloc[-1]
        mark = cash + (position["qty"]*float(last.close)*(1-slippage_rate)*(1-fee_rate) if position else 0.0)
        daily.append({
            "utc_date": current_day,
            "starting_equity_usdt": previous_daily_equity,
            "ending_equity_usdt": mark,
            "net_pnl_usdt": mark-previous_daily_equity,
            "fees_usdt": day_fee,
            "slippage_estimate_usdt": day_turnover*slippage_rate,
            "closed_trades": len(trades)-day_closed_start,
            "wins": sum(t["net_pnl_usdt"]>0 for t in trades[day_closed_start:]),
            "losses": sum(t["net_pnl_usdt"]<0 for t in trades[day_closed_start:]),
            "exposure_pct": 100.0*day_exposure_bars/max(1,day_bar_count),
            "turnover_usdt": day_turnover,
            "max_intraday_drawdown_pct": day_max_dd,
            "mark_freshness":"FRESH","reconciliation_status":"RECONCILED",
            "candle_count":day_bar_count,
            "gap_count":0,
            "status": (
                "VALID"
                if day_first_candle_open == pd.Timestamp(current_day, tz="UTC")
                and day_bar_count == expected_bars_per_day
                else "INVALID_DATA"
            ),
            "data_quality_reason": (
                None
                if day_first_candle_open == pd.Timestamp(current_day, tz="UTC")
                and day_bar_count == expected_bars_per_day
                else "PARTIAL_UTC_DAY"
            ),
        })
    return daily, trades
