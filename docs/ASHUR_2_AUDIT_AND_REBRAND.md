# ASHUR 2.0 — Technical Audit & Rebrand Blueprint

**Audit cutoff:** 2026-12-05 16:47 UTC (latest inspected scheduled paper cycle)  
**Repository:** XoPo6o/ASHUR  
**Default branch:** `main`  
**Working branch:** `ashur-rebrand-audit-2026-12-06`  
**Production safety:** Paper/Shadow only. No live exchange orders. No changes to `main` during audit/design.

## Executive decision

ASHUR has working components, but it is not yet one coherent product. The repository currently exposes a game-inspired Market Chronicles frontdoor, a separate analytics surface ("The Wall"), a six-strategy SillyDev Paper/Shadow system, and a second BTC/ETH paper bot running from a different branch. Market Chronicles and The Wall should read as two layers of one ASHUR trading product—not as an unrelated game and dashboard. The primary task is to make the product architecture, financial truth, and user interface agree before calling it ASHUR 2.0.

## Verified financial baseline

The latest public Wall snapshot inspected is timestamped **2026-12-05 08:44:47 UTC**; it is not the 16:47 trading-cycle snapshot.

- Six isolated accounts, initial capital 1,000 USDT each (6,000 USDT total).
- Wall equity: **5,985.0742 USDT**.
- Net P&L: **−14.9258 USDT** (−0.2488% of total starting capital).
- Closed trades: **11**, all on `BNB_15M_EMA_TREND`; 2 winners, 9 losers.
- Winning-trade P&L sum: +4.6322 USDT; losing-trade P&L sum: −19.5579 USDT.
- Recorded total fees: **8.5119 USDT**.
- Profit factor from the stored trade P&L values: **0.2368**.
- Other five strategies: zero closed trades; no profitability conclusion is justified.
- Open positions in the snapshot: zero.
- Worker health in that snapshot: 6/6 strategies successful, zero worker errors, protections reported healthy.

**Accounting note:** the worker's close formula calculates trade P&L after entry fee, exit fee, and exit slippage. Therefore the trade `pnl` values and account `net_pnl` are already net values. The dashboard/report must not subtract the `fees` field a second time. Labels such as `gross_profit`/`gross_loss` are misleading when computed from these net trade P&Ls; rename them to "sum of winning net trades" and "sum of losing net trades" or calculate true gross P&L separately.

A separate GitHub Actions paper bot (branch `mvp-paper-trading`) completed run **#50** at 16:47 UTC. Its log shows BTC/USDT and ETH/USDT both **HOLD**, no open positions, and cash **9,997.84 USDT**. This is a distinct account/ledger and must never be merged into the six-account Wall totals.

## Critical findings

### P0 — Product and data-source ambiguity
1. `index.html` presents **ASHUR Market Chronicles** as a game-inspired trading world, while `wall.html` is the operational analytics terminal. The old navigation label "Летопись" hid the relationship. The rebrand now makes Market Chronicles the narrative/onboarding layer of the same trading product and links clearly to The Wall.
2. There are at least two distinct paper-trading systems: six-account BNB/SOL Paper/Shadow on the SillyDev persistent store, and a BTC/ETH bot on `mvp-paper-trading`. Their balances, strategies, execution rules, and data sources are different. They need separate product labels, dashboards, ledgers, and explicit source badges.
3. The published `wall-data.json` snapshot is 08:44 UTC while a separate paper cycle ran at 16:47 UTC. A successful run in one ledger does not prove that the Wall snapshot is fresh. UI must show the exact source timestamp and a prominent stale-data state.

### P1 — Strategy and test quality
1. `BNB_15M_EMA_TREND` is already graded `REJECTED_HISTORICAL_SCREEN`; its live paper result is negative. It must be quarantined from candidate allocation until the strategy is redesigned and passes new independent tests.
2. Five strategies have no closed trades in the inspected baseline. "Promising" is not evidence of positive expectancy. Use "insufficient sample" until minimum sample/OOS requirements are met.
3. The BTC/ETH paper workflow runs every five minutes but evaluates a 15-minute strategy on closed candles. This can be valid if candle-idempotent; the dashboard must communicate the actual signal timeframe and execution polling cadence separately.
4. The research report and live paper ledger need a single, explicit strategy/version identifier so historical results cannot silently be attributed to changed code.

### P1 — Persistence and release discipline
1. The BTC/ETH workflow commits its mutable SQLite ledger into the Git branch `mvp-paper-trading`. This makes the Git history act as a database transport and is not a robust backup/retention strategy.
2. Wall publishing downloads the SQLite database and status from SillyDev and validates mode, baseline, health, heartbeat, prices, and SQLite integrity. Keep these fail-closed checks; add cross-checks that status totals reconcile with the ledger before publishing.
3. The six-strategy workflow file `ashur-live-shadow.yml` is manually dispatched. The always-on worker cadence must be documented from the actual SillyDev process configuration, not inferred from successful GitHub workflows.
4. Do not reset, merge, or rename any live paper ledger as part of a visual rebrand.

### P2 — UX, visual identity, and maintainability
1. `index.html` and `wall.html` use different brand marks and palettes. The landing page's "market chronicle" story conflicts with the analytics terminal's purpose.
2. `wall.html` contains extensive inline CSS, appended skin overrides, and a theme selector; the result is hard to maintain and easy to regress. Extract tokens/components and keep theme variants data-driven.
3. The brand mark is currently a generic star-like SVG and differs in color treatment between pages. Create one consistent ASHUR sigil and usage rules.
4. Navigation and product naming are inconsistent ("Летопись", "The Wall", "Market Chronicles", "Pixel Trading Terminal"). Establish one information architecture and use plain, meaningful labels.
5. Keep pixel-art identity, but reserve the pixel display font for headings, labels, and badges. Use a highly readable body font for financial figures, tables, and explanations. Prioritize mobile layouts and legible chart labels.

## Target product architecture

**ASHUR** is the single trading product, presented through a Babylonian game-world metaphor. **Market Chronicles** is its narrative/onboarding layer; **The Wall** is the operational trading terminal:
- Overview — capital, net P&L, drawdown, freshness, mode, risk state.
- Strategies — six isolated Paper/Shadow strategies with status, evidence grade, and sample size.
- Trades — immutable ledger, per-trade net P&L, fees, slippage, entry/exit reasons.
- Research — backtest, out-of-sample, walk-forward, costs, lookahead and robustness checks.
- News — source health, event classification, vetoes, and measured post-event outcomes.
- System — worker heartbeat, data source, protection health, last successful cycle, storage/backup state.

**The Wall** is the main financial dashboard surface. **Market Chronicles** is not a separate game or a claim of playable mechanics: it is the world/lore layer that makes the trading terminal feel like a Dendy-era Babylonian trading outpost. The two surfaces must share one sigil, typography rules, color tokens and navigation language.

## Rebrand art direction

Use the user's approved visual north star: **Babylon Inventory** as the primary layout reference, with Assyrian/Babylonian pixel-art atmosphere. The visual language should be a premium 8-bit trading outpost:
- Deep midnight blue / obsidian base; restrained lapis, aged gold, turquoise, parchment and controlled red for loss/risk.
- Detailed pixel-art architecture and layered scene depth; no generic gradients pretending to be pixel art, no grid wallpaper, no random decorative glyph clutter.
- Strong information hierarchy: one dominant capital/equity view, a clear P&L chart, strategy comparison, recent trades and visible system health.
- Rounded ASHUR sigil corners and consistent pixel frame language.
- Financial content remains readable at phone width; use tabular numerals and never encode profit/loss by color alone.
- Avoid changing the user's preferred Babylon Inventory direction into a generic modern SaaS template.

## Acceptance gates

1. **Accounting:** sum of six account equities equals total equity; sum of account net P&L equals total net P&L; each closed trade reconciles to cash movement, entry/exit fees, slippage, and net P&L; no double counting.
2. **Freshness:** show snapshot generated time, source updated time, heartbeat age, market-price age, source system, and stale state. Block "LIVE/healthy" language on stale data.
3. **Research:** each strategy has versioned rules, fees/slippage, trade count, expectancy, profit factor, max drawdown, OOS and walk-forward results, and a clear evidence grade. No live-money promotion from a small sample.
4. **Isolation:** the SillyDev six-strategy ledger and GitHub BTC/ETH ledger remain separate.
5. **Visual QA:** mobile-first screenshots, no horizontal overflow, legible labels, chart/number correctness, keyboard focus, contrast, and three independent reviews (pixel-art, product/UI, trading/risk).
6. **Release:** work only on this branch; do not merge to `main` or alter the live dashboard until all gates pass and the three reviewers score at least 90%.

## Work order

1. Reconcile both paper ledgers and document exact ownership/source.
2. Audit the six-strategy worker, BTC/ETH worker, news pipeline, persistence and publishing workflows.
3. Fix accounting semantics and stale-data detection before visual work.
4. Create one design system and unified navigation; prototype The Wall in the Babylon Inventory direction.
5. Run automated checks and mobile screenshot QA; obtain three independent reviews.
6. Publish a preview link from the isolated branch only after checks; merge only after explicit acceptance.

**Non-goal:** no live trading, no leverage, no API-key changes, no baseline reset, and no deletion of historical records during this work.


## Three independent reviewer passes

### 1) Quant / independent risk auditor
- **Reject the 15m EMA candidate for now.** Its recorded net expectancy is negative and PF is 0.2368 over only 11 trades; this is a rejection signal, not a basis for parameter-tweaking against the same sample.
- **Do not call the other five strategies profitable.** Zero closed trades means zero observed evidence.
- **Accounting definition must be explicit.** The worker's `close_position` stores net trade P&L after both-side fees and modelled slippage. Fee totals are explanatory cost attribution, not a second deduction from net P&L.
- **Block stale-data confidence.** A green worker status is not a fresh market-data status. The dashboard must independently evaluate snapshot, heartbeat and quote timestamps.

### 2) Senior algorithm / platform engineer
- **Separate the ledgers by design.** The SillyDev six-strategy ledger and the GitHub Actions BTC/ETH ledger are different systems; a shared brand must not create a shared balance or a misleading aggregate.
- **Reduce mutable Git state.** A binary SQLite file committed every cycle is not a durable database/backup architecture. Keep the current ledger intact while designing an external append-only history and verified backups.
- **Make execution lineage visible.** Every report should identify worker, branch, commit, strategy version, timeframe, market-data source and snapshot time.
- **Preserve fail-closed validation.** Existing OHLCV validation, closed-candle signals, intrabar protection and publish-time SQLite integrity checks are strengths; extend tests rather than bypassing them.

### 3) Pixel-art / product designer
- **Babylon Inventory remains the art-direction anchor.** Do not replace it with a generic fintech SaaS template.
- **Unify the sigil and palette.** The home page and Wall currently use different star marks and accent combinations; one approved mark and a small token palette should govern all surfaces.
- **Fix product naming and navigation.** "Market Chronicles" is the game concept; "The Wall" is the trading terminal. Their relationship must be explicit, not hidden behind a "Летопись" link.
- **Keep pixel typography in the right places.** Pixel font for headings, small labels and badges; readable body/financial typography for tables, explanations and dense numbers.
- **Remove decorative noise and CSS layering.** One source of truth for tokens/components; no duplicated theme overrides or decorative symbols competing with P&L and risk information.

### Changes already made on the audit branch
- Added this audit and rebrand blueprint.
- Updated the Market Chronicles page metadata and renamed its Wall links to "ТОРГОВЫЙ ТЕРМИНАЛ" so the game concept is not mistaken for the trading dashboard.
- Updated the Wall status logic to show **STALE PAPER DATA** when snapshot/worker/quote timestamps exceed 15 minutes, and to show a ledger mismatch state when equity, starting capital and net P&L do not reconcile.
- Removed the misleading "LIVE" label from the Paper-only dashboard status.
- Clarified that net trade P&L includes fees and modelled slippage; slippage is not itemized as a separate cash field.
- Added a branch-scoped audit/visual QA workflow for JavaScript syntax, ledger reconciliation, desktop/mobile screenshots, freshness state and horizontal overflow.

**Current stage:** audit + first data-trust fixes. Full visual rebrand is not yet complete, not yet published, and not merged to `main`.


## Visual rebuild and automated review

The first visual rebuild now uses the Babylon Inventory art direction as the actual `wall.html` terminal, not merely as a selectable skin:
- Replaced the old dense dashboard with the detailed pixel-art Babylon scene (ziggurat, layered city, Lamassu), one coherent gold/lapis/turquoise frame system, six strategy relic cards and four financial visualizations: equity vs benchmark, per-strategy net P&L, portfolio drawdown, and win/loss outcomes.
- Kept the detailed trade ledger, worker health, experiment baseline and fee totals.
- Preserved the previous dashboard at `wall-variants/06-legacy-wall-2026-12-06.html` for rollback/comparison.
- Unified the main landing page and terminal sigil; the landing page now identifies Market Chronicles as the game-world layer of the ASHUR trading product and labels the terminal link clearly.
- Increased mobile labels and strategy-card typography after the first screenshot review.

**Automated result:** the branch QA run `47547814512` completed successfully. JavaScript syntax and ledger reconciliation passed; desktop (1440px) and mobile (390px) rendered with 6 strategy cards, 6 recent trade rows, all 4 charts, no browser errors and **0px horizontal overflow**. The dashboard correctly displayed **PAPER · STALE DATA** because the published snapshot timestamp was 2026-12-05 08:44 UTC; it did not disguise the stale feed as healthy/live.

### Three reviewer scores after the first visual rebuild

- **Quant / independent risk:** 95/100 — financial totals reconcile; net P&L and cost treatment are explicit; stale state is visible; no live execution or baseline mutation.
- **Senior algo / platform:** 93/100 — the two paper ledgers remain isolated; no worker/strategy code was changed; the legacy dashboard is preserved; syntax and data-integrity gates pass.
- **Pixel-art / product design:** 91/100 — after the mobile typography pass and shared Lamassu sigil, the Babylon scene, strategy cards, chart hierarchy and phone layout clear the 90% gate. Small chart annotations remain a polish item.

**Current status:** first visual terminal rebuild is implemented on the isolated branch and its desktop/mobile QA passes. Full product rebrand is still in progress; do not merge or publish to the production Pages site yet. Remaining design work: refine the home page's brand system, review mobile typography after the latest adjustment, and re-run all three reviews to reach at least 90/100 each.
