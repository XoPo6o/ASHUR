# B5 / B10 — Internal three-lens review (2026-12-01)

Status: internal adversarial review only. These are three independent review perspectives performed in the research workflow; they are not external sign-offs or third-party approvals.

## 1. Quant Researcher

**Findings**
- The first six-strategy-only CSCV/PBO result is exploratory and must not be presented as the final 54-candidate estimate.
- The registered 54 candidates are a documented minimum, not a complete historical trial ledger. Unregistered prior experiments can make DSR's trial correction too small.
- DSR's expected-maximum approximation assumes independent trials. The 54 strategies are correlated, so the 54-trial result is a sensitivity case, not a measured effective independent trial count.
- The historical held-out period has been inspected in earlier research. It is contaminated for final selection, regardless of the numerical PBO/DSR result.
- Bootstrap confidence intervals are reported for 3/5/10-day block lengths; they do not solve regime shifts or small-sample limitations.

**Required before any strategy qualification**
- Publish the full registered 54-candidate PBO and DSR sensitivity output.
- Preserve all rejected and failed candidates in the registry.
- Run chronological walk-forward and regime-specific checks without repeatedly reusing the final period.
- Start a fresh forward PAPER observation period after the research freeze.

## 2. Senior Algo Engineer

**Findings**
- B5 code is isolated under trading-lab; it has no worker imports, exchange client, order-submission path, or live integration.
- Exact-live-six simulator exports timestamped held-out equity marks. The 48-candidate simulator exports equivalent held-out marks. The report aligns these to a common UTC daily grid before calculating periodic returns.
- Exact-live-six research retains its signal-parity check against live_shadow_worker.signals(); cross-asset candidates are experimental hypotheses and are not asserted to have live-worker parity.
- The simulator uses next-candle-open entries and conservative stop-first handling when both barriers are touched in one OHLC candle. This is a deterministic approximation, not tick-level execution.
- A common-grid forward-fill is used only after the common date intersection is selected. Missing first marks or non-finite/duplicate timestamps fail the report.

**Required before any integration**
- Keep B5 research-only.
- Do not wire a candidate into the worker from a historical metric alone.
- Complete B3 execution calibration using approved real L2 data before treating simulated fills as live-equivalent.

## 3. Independent Risk Auditor

**Findings**
- Each strategy is tested as an isolated portfolio with its own starting equity. The 54-candidate report is not a combined portfolio simulation and cannot establish aggregate exposure, correlation-adjusted drawdown, or simultaneous open-risk safety.
- B7 portfolio-risk guard remains a separate prototype; its proposed limits are not active.
- The historical six-strategy metrics do not override the fail-closed qualification gate in PR #20.
- No real orders, leverage, worker deployment, or baseline mutation are permitted by this branch.

**Required before any strategy qualification**
- Complete B7 aggregate exposure/drawdown/correlation checks and observe-only validation.
- Complete B3 execution model calibration.
- Require independent review of the final candidate, not only this internal role-based review.
- Preserve the 30-day PAPER baseline and require a fresh forward test.

## Review disposition

**No strategy approved. No worker changes authorized.**

B5 can be considered methodologically implemented only when the full 54-candidate run produces a complete artifact and its inputs are checked against the frozen registry. B10 external approvals remain outstanding.