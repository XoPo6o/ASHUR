# B6 — ASHUR vs «Федя» (Freqtrade): fair-comparison protocol

Status: protocol drafted; six-strategy candle-level signal parity harness implemented. Matched P&L/backtests are not yet complete.

## 1. What is being compared

- **ASHUR**: the current PAPER/SHADOW strategy and simulation stack.
- **«Федя»**: Freqtrade, used as an independent execution/backtesting engine.
- Strategy logic must be held constant. A result from a different Freqtrade sample strategy is not a valid ASHUR comparison.

Official Freqtrade references:
- Backtesting command and options: https://www.freqtrade.io/en/stable/backtesting/
- Backtesting assumptions in the current development documentation: https://github.com/freqtrade/freqtrade/blob/develop/docs/backtesting.md
- Hyperopt and Optuna: https://www.freqtrade.io/en/stable/hyperopt/
- Bot/backtest callback execution model: https://www.freqtrade.io/en/stable/bot-basics/

## 2. Known engine differences that must be controlled

| Dimension | ASHUR research simulator | Freqtrade native backtest | Fair-comparison requirement |
|---|---|---|---|
| Signal timing | Closed candle; enter no earlier than next candle open | Vectorized entry/exit signals are evaluated in candle simulation | Candle-by-candle signal parity first |
| Fees | Explicit 0.10% per side assumption | Exchange default fee or explicit `--fee`; custom fee applies to entry and exit | Set `--fee 0.001` |
| Slippage | Explicit 0.05% per side in current research | Native OHLCV assumptions generally fill at requested price when inside candle range; no slippage by default | Run a native baseline and a separately calibrated slippage case |
| Intrabar stop/target | Conservative stop-first if both barriers are touched | Freqtrade documents its own exit/stop/ROI/trailing-stop evaluation order and candle assumptions | Disable unmatched ROI/trailing features; document any remaining difference |
| Capital/risk | 0.5% risk budget, 3×ATR stop, 4R target, 95% notional cap | Stake and stop sizing are strategy/config driven | Implement equivalent stake sizing; verify trade-by-trade |
| Portfolio | Existing research mostly evaluates one strategy independently | Supports multiple pairs and max-open-trade constraints | First compare one pair/one position; portfolio comparison is a later separate test |
| Protections | ASHUR gates and risk controls are separate | Freqtrade protections can be enabled in backtests | Compare strategy-only first, then protections as a separate experiment |
| Hyperparameter search | Registered candidate registry and manual research | Hyperopt uses Optuna to search parameters | Do not tune on the held-out period; count every tested configuration |

Freqtrade's official documentation notes that backtesting fills and callbacks are simulations and that callback frequency can differ from live operation. Native backtest results must therefore not be treated as proof of live execution equivalence.

## 3. Frozen parity protocol

1. Use the same closed OHLCV dataset, exact UTC timestamps, symbols, timeframes and 1095-day lookback.
2. Export ASHUR entry/exit boolean columns and recreate the same formulas in a Freqtrade strategy class.
3. Compare every candle's entry and exit flags. Any mismatch must be explained and fixed before comparing P&L.
4. Use chronological 60/20/20 train/validation/test boundaries. The previously inspected historical test is contaminated for final selection; it is for engine parity and diagnostic comparison only.
5. Match initial capital (10,000 USDT per isolated candidate), fee (0.10% each side), 0.5% risk budget, 3×ATR stop, 4R target, 95% notional cap and no leverage.
6. Run two execution tracks:
   - **Track A — native Freqtrade**: engine defaults, explicitly record its fill assumptions and fee.
   - **Track B — matched execution**: model 0.05% adverse slippage per side and ASHUR's conservative stop-first assumption, without double-counting fees/slippage.
7. Run one pair and one open trade first. Do not enable position stacking.
8. Export Freqtrade trades and compare entry/exit timestamps, quantity/stake, fee, stop/target reason, net P&L and equity curve against ASHUR.
9. Report differences; do not average the two engines or silently pick the better result.

## 4. Required output

- Signal parity: candles checked, entry mismatches, exit mismatches.
- Trade parity: matched entries/exits, unmatched events, timing and fill-price differences.
- Net return, realized P&L, profit factor, trade count, expectancy, max drawdown, daily Sharpe and fee total.
- Execution sensitivity: native fills vs matched 0.05% adverse slippage; 1×/2×/3× cost stress.
- Explicit explanation for any difference caused by Freqtrade's intrabar fill assumptions, callbacks, protections or stake sizing.

## 5. Safety and decision rules

- PAPER/research only. No API keys, live trading, leverage or worker integration.
- Freqtrade is an independent engine, not a profitability oracle.
- Hyperopt is prohibited on the held-out historical period. If used later, all parameter trials must be recorded in the registry and included in multiple-testing corrections.
- No strategy is approved from a cross-engine match alone. B3 execution calibration, B5 statistical validation, B7 portfolio risk and fresh forward PAPER validation remain mandatory.
- The 30-day PAPER baseline must remain untouched.

## 6. Current disposition

**B6 protocol drafted; six exact-live signal adapters implemented.** The adapter covers all six live PAPER strategy IDs and has a regression harness that compares every synthetic candle's entry/exit flags directly with live_shadow_worker.signal_diagnostics(). The matched P&L/execution comparison is still blocked on matching stake sizing, ATR stop, 4R target, fees, slippage and intrabar behavior. The 48 experimental hypotheses are not yet ported.
