# ASHUR News Profit Engineering — Research Plan
Date: 2026-12-03
Status: research plan only; no production changes authorized

## Mission

Determine whether news can add measurable, repeatable **net** trading edge to ASHUR Spot PAPER/Shadow strategies. News must earn its place through out-of-sample evidence after fees, spread and slippage. The objective is not to maximize the number of news-triggered trades; it is to improve risk-adjusted net expectancy without weakening existing risk controls.

## Safety boundary

- Research and tests only on this branch.
- No live exchange orders; no leverage.
- Do not edit or restart the running Paper Worker.
- Do not read, copy, mutate, reset, or migrate the live SQLite database without separate explicit authorization.
- No paid news/API services and no new paid infrastructure.
- No merge or deployment from this plan without review and explicit approval.
- Keep the existing technical-only strategies as the control group.

## Five expert review roles

1. **Quant Researcher** — event-study design, sample size, expectancy, confidence intervals, OOS and walk-forward validation.
2. **News/NLP Engineer** — event taxonomy, entity/symbol mapping, deduplication, source reliability, context and uncertainty.
3. **Market Microstructure Analyst** — reaction latency, spread, liquidity, volatility, realistic fills, fees and slippage.
4. **Senior Algo Engineer** — isolated strategy adapters, deterministic replay, data contracts, idempotency and observability.
5. **Independent Risk Auditor** — lookahead/survivorship leakage, multiple-testing bias, false positives, drawdown, kill switches and fail-closed behavior.

These are review disciplines, not claims that external human reviewers were contacted.

## Verified current implementation findings

Source files inspected on branch `ashur-live-shadow`:
- `trading-lab/news_intelligence.py`
- `trading-lab/live_shadow_worker.py`

1. Collection currently uses Google News RSS with four broad symbol queries: BTC, ETH, BNB and SOL.
2. Classification is title-only keyword matching. The positive vocabulary is very small; the negative vocabulary is a small fixed dictionary.
3. A high-risk event is currently defined by a negative keyword score >= 0.85. The live veto only considers recent headlines (nominally six hours).
4. The worker calls the news veto only after a strategy has already generated a technical entry. News cannot independently create an entry.
5. `news_veto_outcomes` has a uniqueness constraint on `(strategy_id, news_id)`, so it records one outcome row per strategy/headline, not every blocked candle-level opportunity. Separately, `log_news_veto_once()` records a `NEWS_VETO` event per strategy, candle and headline. The forensic report must keep these denominators separate.
6. `high_risk_news()` returns only the first qualifying recent headline from its latest 100 fetched rows. A cycle does not evaluate a ranked set of concurrent events, so event selection can hide other simultaneous catalysts.
7. Asset relevance is not validated with a structured entity match. Broad RSS queries and title keywords can allow an unrelated crypto headline to affect a symbol-level veto.
8. Veto outcome sampling currently uses narrow time windows: 60–90 minutes, 4:00–4:30, and 24:00–24:30. Missing a window can leave that horizon unmeasured.
9. The current outcome formula assumes a long entry and hardcodes fee/slippage constants. It is not a general directional event-study engine.
10. The worker status exporter includes aggregate collection/veto counters and outcome summaries, but it does not establish whether news improved total portfolio P&L.
11. No live database rows were read during this review. However, a committed public status snapshot (`wall-data.json`, generated 2026-12-02 15:20:10 UTC; source updated 15:18:12 UTC) reports ledger integrity `ok`, 11 total closed trades, and includes all 11 trade rows. All 11 were from `BNB_15M_EMA_TREND`; the other five strategies had zero closed trades in that snapshot. The 11-trade sample had 2 wins, 9 losses, 18.18% win rate, net P&L -14.9258 USDT and fees 8.5119 USDT. This is a dated published snapshot, not a fresh live-DB audit. It contains no per-trade news attribution or veto-outcome reconciliation, so it cannot establish whether news helped or hurt.

## Existing paper-trade evidence (published snapshot, not live DB access)

The repository's committed `wall-data.json` snapshot generated at `2026-12-02T15:20:10.951376+00:00` reports `ledger.integrity = ok`, `total_closed_trades = 11`, and includes 11 closed-trade records from 2026-11-25 through 2026-12-02. All 11 belong to `BNB_15M_EMA_TREND`; the other five strategies show zero trades. Reported aggregate results: 2 wins, 9 losses, 18.18% win rate, net P&L -14.9258 USDT, fees 8.5119 USDT, profit factor 0.236842. There were no open positions in that snapshot.

This confirms that paper trades were executed; it does **not** prove the current live database still has the same totals. The snapshot does not expose a join between news events and individual trades, so news contribution remains unknown.

## Research questions

- Did the current veto avoid losses, or did it block profitable entries?
- Does any event category predict direction and magnitude beyond the technical baseline?
- How quickly is the information reflected in price, and is there enough executable edge after costs?
- Does performance persist by symbol, timeframe, market regime, source and event type?
- Does adding news improve portfolio net P&L and drawdown, not merely standalone event accuracy?

## Phase 0 — Data contract and forensic audit

Before strategy development, document the existing SQLite schema and event flow using code/tests only. When separately authorized to access a read-only database snapshot:

- Reconcile every `shadow_trades` row with strategy, symbol, entry/exit timestamps, fees, realized net P&L and exit reason.
- Reconcile every `NEWS_VETO` event with its `news_veto_outcomes` row and source `news_items` record.
- Count unique strategy/headline outcome rows separately from candle-level blocked-entry events; never use them as interchangeable counts.
- Measure how often multiple high-risk headlines existed at one decision time and whether the current single-headline selector omitted relevant events.
- Identify duplicate headlines, missing joins, stale/future publication timestamps and incomplete outcome horizons.
- Report coverage: vetoes, measured outcomes per horizon, missing outcomes, actual closed trades, and the exact audited date range.
- Never label an unmeasured outcome as avoided loss or missed gain.

Deliverable: a reconciliation report with row counts and coverage denominators, not just averages.

## Phase 1 — Repair outcome measurement

Build a separate research measurement module, not a production worker change.

Required behavior:
- Persist each veto's event timestamp, reference price, symbol, strategy, event ID, event category, direction hypothesis and source metadata.
- Use scheduled due-times and update any overdue horizon on the first subsequent valid market-data observation. Do not require the worker to hit a 30-minute sampling window.
- Store actual observation timestamp and elapsed seconds for every horizon.
- Keep unavailable observations explicitly NULL with a reason; never silently convert missing data to zero.
- Make updates idempotent and safe to rerun.
- Make transaction costs configurable and sourced from the same documented assumptions as the paper execution engine.
- Support both long and short *counterfactual research calculations* without enabling shorting or leverage in the trading worker.
- Preserve raw gross return, estimated fees, estimated slippage and net return separately.

Initial horizons: 5m, 15m, 1h, 4h, 24h. Add 72h only if sample size and data retention justify it.

## Phase 2 — Event intelligence

Replace the binary keyword-only concept in research with a structured event record:

- entity and affected asset(s)
- event category and subcategory
- direction hypothesis: bullish / bearish / mixed / unknown
- severity and confidence, stored separately
- source identity and reliability tier
- first-seen, published and ingested timestamps
- duplicate/near-duplicate cluster ID
- evidence phrases and classification version
- expected impact horizon and expiry

Initial event taxonomy:
1. Security: exploit, hack, breach, funds loss, recovery.
2. Exchange/market access: listing, delisting, suspension, withdrawals, outage.
3. Regulation/legal: approval, rejection, enforcement, lawsuit, court decision.
4. Institutional/flows: ETF, treasury purchase/sale, large verified flows.
5. Protocol/product: upgrade, mainnet, outage, governance, major release.
6. Partnerships/adoption: distinguish material integrations from promotional announcements.
7. Macro: rates, inflation, central-bank decisions, major risk events.
8. Rumor/manipulation: unverified claims; default to no directional trade.

Do not infer bullishness from words such as “partnership” or “launch” without context and source validation. A hack article about a different asset must not veto the queried symbol.

## Phase 3 — Event-study and signal research

Run four independent shadow hypotheses with deterministic replay:
- **News Momentum:** enter only when a verified event has directional confirmation and price/volume continuation.
- **News Reversal:** test overreaction and reversal after extreme initial moves; never assume reversal by category alone.
- **Listing/Event Momentum:** separately evaluate confirmed listings and material access changes; account for announcement-to-effective-time ambiguity.
- **Macro Shock:** use a separate cross-asset regime/event model; do not mix macro and token-specific events.

For each event, evaluate forward returns at all horizons, realized volatility, maximum favorable/adverse excursion, spread/liquidity proxy and post-cost return. Compare event windows with matched non-event control windows for the same asset/timeframe/regime.

## Phase 4 — Validation protocol

- Freeze event definitions and thresholds before each holdout.
- Split chronologically: train, validation, untouched test; then walk-forward.
- Deduplicate syndicated copies before splitting to prevent leakage.
- Use publication time, not ingestion time, as the information-availability boundary; account for delayed or corrected articles.
- Prevent lookahead in both classification and price alignment.
- Report confidence intervals, sample counts and missingness with every metric.
- Correct for multiple hypotheses / parameter searches; reject tiny-sample winners.
- Stress fees and slippage above baseline and test delayed execution.
- Compare the same period and capital model across:
  A. technical-only control;
  B. technical + existing news veto;
  C. technical + improved risk filter;
  D. isolated news strategies;
  E. combined model.
- Measure net expectancy, total net P&L, profit factor, drawdown, turnover, exposure, trade count, tail loss and stability by symbol/category/regime.

## Phase 5 — Admission gates

A research strategy may move to isolated PAPER shadow only if:
- no known lookahead or data leakage;
- positive net expectancy on untouched out-of-sample data after conservative costs;
- enough independent events/trades for meaningful uncertainty estimates;
- no single headline/source/event cluster dominates results;
- stable walk-forward behavior across more than one market regime;
- drawdown and tail risk fit existing portfolio limits;
- deterministic replay and failure-mode tests pass.

If a strategy fails, record the rejection and reason. Do not relax thresholds simply to force admission.

## Phase 6 — Dashboard and reporting

Add research-only metrics after the data contract is validated:
- total events / unique event clusters / source coverage;
- vetoes and measured-veto coverage by horizon;
- avoided-loss estimate vs missed-gain estimate, clearly labelled counterfactual;
- event-category net expectancy and confidence interval;
- reaction curves by horizon;
- net P&L comparison against technical-only control;
- source reliability and false-positive rate;
- last update timestamp and exact data window.

Every chart must show sample count and whether values are realized, estimated or counterfactual.

## Immediate implementation backlog

1. **Done in this research branch:** add unit tests reproducing missed sampling windows and explicit horizon status.
2. **Done in this research branch:** implement pure deterministic horizon status and directional gross/net return helpers in `trading-lab/news_research.py`.
3. **Done in this research branch:** add `trading-lab/news_audit.py`, a read-only SQLite snapshot auditor. It requires an explicit `--database` path, opens SQLite with `mode=ro` and `query_only`, and reports trade totals, news/veto counts, horizon coverage, missing source-news joins, and mismatches between candle-level veto events and unique strategy/headline outcome rows.
4. **Partially done:** synthetic tests cover read-only enforcement and reconciliation denominators; broader schema-compatibility tests remain.
5. Build event taxonomy/classification evaluation fixtures from labelled synthetic examples and a small manually reviewed dataset.
6. Only after tests: build replay and OOS experiment harness.
7. Have all five expert roles review the diff and test evidence before proposing any merge.

## Work completed in this branch so far

- Added `trading-lab/news_research.py`, isolated from the worker and database. It classifies each horizon as `pending`, `ready`, `missed` or `complete`, with a configurable lateness tolerance; it also calculates long/short counterfactual returns with entry/exit fees and slippage separated from gross return. The helper does not place orders or access storage.
- Added `trading-lab/test_news_research.py`: 8 unit tests cover late/missed windows, completed horizons, UTC normalization, long/short cost drag, adverse moves, invalid inputs and round-trip costs.
- Added `trading-lab/news_audit.py` and `trading-lab/test_news_audit.py`: the auditor requires an explicit snapshot path, opens in SQLite read-only/query-only mode, and reconciles candle-level `NEWS_VETO` events against unique strategy/headline outcome rows.
- Local unit tests: 11/11 passed across both research test files, including synthetic SQLite fixtures. GitHub Actions has not reported a run for this draft PR yet, so CI status is **not verified**.
- The implementation is research-only and is not imported by `live_shadow_worker.py`.

## Definition of done for this research phase

A reproducible report answers:
- how many actual trades occurred in the audited period;
- how many news vetoes occurred and what fraction have valid horizon observations;
- whether the current veto improved or worsened net results versus the technical-only counterfactual;
- which event categories, if any, have robust post-cost predictive value;
- which hypotheses were rejected and why.

Until those questions are answered, no claim that “news makes money” is permitted.
