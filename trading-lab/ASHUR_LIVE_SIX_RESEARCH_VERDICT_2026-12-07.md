# ASHUR exact-live-six historical research verdict — 2026-12-07

## Scope and reproducibility

- Six strategies currently configured in Paper/Shadow were tested over 1,095 days (2023-12-08 through 2026-12-07 where available).
- Chronological split: 60% train / 20% validation / 20% final test.
- Every historical candle row was compared against `live_shadow_worker.signals()`. The run completed with no parity assertion failures: 6,569 rows for each 4h series, 26,279 for 1h, 105,119 for 15m, and 1,094 for 1d.
- Signals use closed candles; entries execute at the next candle open.
- Costs: 0.10% fee per side and 0.05% slippage per side.
- Position sizing starts at 10,000 USDT per isolated strategy, risk 0.5% per trade, stop 3 ATR, target 4R, maximum notional 95%.

## Exact strategy results

Final test split results are after modeled fees and slippage. These are independent strategy simulations, not a combined portfolio.

| Strategy | Raw signals, last 30d | Test trades | Test net P&L | Test PF | Positive rolling 60d windows |
|---|---:|---:|---:|---:|---:|
| BNB 4h Keltner + ADX | 0 | 11 | +150.60 USDT (+1.506%) | 2.024 | 1 / 6 |
| BNB 4h ADX trend | 0 | 17 | +111.69 USDT (+1.117%) | 1.599 | 1 / 6 |
| BNB 1h Donchian + ADX25 | 1 | 24 | +102.61 USDT (+1.026%) | 1.153 | 1 / 6 |
| BNB 15m EMA trend | 756 | 471 | -5,016.44 USDT (-50.164%) | 0.408 | 0 / 6 |
| SOL 4h Donchian + volatility | 0 | 6 | +109.80 USDT (+1.098%) | 2.351 | 3 / 6 |
| BNB 1d Donchian55 | 0 | 2 | +36.63 USDT (+0.366%) | 1.733 | 1 / 6 |

### Cost stress test

- BNB 4h Keltner remains positive at 3x modeled costs: +37.02 USDT, PF 1.204, but only 11 final-test trades.
- BNB 4h ADX falls negative at 3x costs: -41.06 USDT, PF 0.837.
- BNB 1h Donchian is already negative at 2x costs: -66.55 USDT, PF 0.904.
- BNB 15m EMA degrades from -5,016.44 USDT at 1x costs to -6,741.49 at 2x and -7,593.23 at 3x.
- SOL 4h and BNB 1d remain positive in the small final-test samples, but six and two trades respectively are not enough to establish an edge.

## Diagnosis of low trade frequency

The historical mirror shows very few recent raw entry conditions for four of the slow strategies:
- Keltner 4h: zero in 30 days, 14 in 90 days.
- ADX trend 4h: zero in 30 days, 69 in 90 days.
- SOL Donchian 4h: zero in 30 days, one in 90 days.
- Donchian55 1d: zero in 30 days, one in 90 days.
- Donchian + ADX25 1h: one in 30 days, 18 in 90 days.

For these strategies, low activity is consistent with genuinely rare entry conditions in the tested market period. The single recent 1h signal still needs live gate telemetry to determine whether it was blocked before execution.

The 15m EMA is different: its historical formula produced 756 raw signals in the last 30 days. Therefore, its low live trade count cannot be explained by a lack of historical raw conditions alone. We need the new live funnel to separate position/cooldown/protection/news blocks from execution rejections. Its historical profitability is decisively poor regardless of that operational question.

## Rolling stability

Across six independent 60-day flat-start windows:
- Keltner 4h: one positive window; median return 0.000%.
- ADX trend 4h: one positive window; median return -0.114%.
- Donchian + ADX25 1h: one positive window; median return -1.139%.
- EMA 15m: zero positive windows; median return -17.225%.
- SOL Donchian 4h: three positive windows; median return +0.158%.
- Donchian55 1d: one positive window; median return 0.000%.

A positive final split alone is not enough: rolling consistency and trade count remain weak for every candidate other than the negative EMA result, which is clearly rejected.

## Five-reviewer synthesis

1. **Quant Research:** no strategy meets a robust promotion standard. Keltner and SOL are the least weak candidates, but their final-test samples are only 11 and 6 trades.
2. **Algorithm Engineering:** the slow strategies' recent low signal counts are consistent with their restrictive timeframes/conditions. Do not loosen thresholds until live blocker counts are available.
3. **Risk Audit:** the 15m EMA has severe negative OOS expectancy and drawdown; do not promote it or increase its allocation. Keep all strategies Paper/Shadow.
4. **Execution Engineering:** simulation uses next-candle-open fills and fixed costs. It does not model spread, depth, partial fills, latency, or 1m stop-path execution.
5. **Data Engineering:** historical candles use Binance public data while live uses Bybit primary with Binance fallback. News vetoes and intrabar protection outages are not modeled. The parity test validates signal formulas against the worker code, not identical exchange feeds.

## Decisions

- **BNB 15m EMA:** retain rejected status; no parameter tuning to rescue it from this sample and no promotion.
- **BNB 4h Keltner:** retain as low-sample research candidate; unchanged in Paper/Shadow.
- **BNB 4h ADX:** do not promote; validation and rolling consistency are weak.
- **BNB 1h Donchian ADX25:** do not promote; validation is negative and 2x cost stress is negative.
- **SOL 4h Donchian:** retain as experimental low-sample candidate; unchanged.
- **BNB 1d Donchian55:** retain as experimental low-sample candidate; unchanged.
- Do not alter thresholds, risk, position sizing, baseline, or live execution from this research.
- Next operational step: merge and deploy the entry-funnel telemetry to the Paper worker only after explicit approval; then compare actual raw signals, news outcomes, protection blocks, attempts, opens, closes, and ledger results over 24h/7d/30d.

## Limitations

- Historical data source: Binance public market-data mirror; live worker prefers Bybit and falls back to Binance.
- Stop/target replay uses strategy-timeframe OHLC and assumes stop-first when both barriers are touched.
- News veto, intrabar minute-feed outages, and live protection gates are excluded from historical results.
- Rolling 60-day windows are independent flat-start tests, not a continuously compounded portfolio.
- Research results do not authorize production deployment, real orders, a risk-limit change, or a Paper baseline reset.
