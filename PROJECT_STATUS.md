# TradingProject Status

Last updated: July 14, 2026

## Version 0.2.0 — No-scroll workstation release

- Crypto and NSE interfaces were rebuilt as fixed-viewport, tab-driven workstations.
- Every primary route, local tab, and Strategy Studio step passes desktop and mobile Playwright no-scroll checks.
- Backend verification passes 488 tests with 2 skips and 84.28% coverage under Python 3.13.
- Crypto verification passes 18 focused unit tests, 7 browser tests, a production build, and an npm audit with zero vulnerabilities.
- NSE verification passes 10 focused unit tests, 2 browser tests, a production build, and an npm audit with zero vulnerabilities.
- The real UI-to-backend journey passes and confirms the paper-only fail-closed boundary.
- Missing or corrupt kill-switch state is engaged.
- Local API mutation requests are origin restricted and optionally token protected.
- Operational backups include consistent SQLite snapshots, integrity checks, and a hash manifest.
- Credential examples contain placeholders only.
- CI now tests Python 3.11 through 3.13 with an 80% coverage floor.

The historical implementation record follows.

---

Last updated: July 13, 2026

## June 28 Delta Strategy Builder Revamp Implementation Plan

The `delta_strategy_builder_revamp_plan.md` direction is now adapted into
`architecture.md` as the target Delta Strategy Builder architecture. Implement
it incrementally. Do not replace the working `strategy_builder.v1` path in one
large rewrite, and do not enable live trading from this work.

Implementation progress:

- Split the React frontend into independently runnable market apps: `dashboard`
  is Crypto/Delta-only on port 5173 and `nse-dashboard` is NSE/Kotak-only on
  port 5174. NSE data generators now target the NSE app, and full project
  startup launches and health-checks both frontends. Both Vitest suites passed
  with 31 tests each, both production builds passed, Crypto Playwright passed
  5 tests, and NSE Playwright passed its single-market isolation test.
- Kotak service CORS now accepts the separate NSE dashboard origin on port 5174
  (plus localhost aliases), preventing the healthy unauthenticated service from
  appearing offline after the frontend split.
- The separate NSE app retains its Overview and Positions tabs; Overview shows
  Risk, Kotak Session, and Kotak Market Data. The Crypto app opens Strategy by
  default, and its removed overview quote polling remains eliminated.
- Strategy paper monitoring now carries marked per-position MTM rows from the
  backend into the dashboard monitor, so open strategy positions show
  unrealized PnL and mark errors instead of only raw position metadata.
- Paper position monitor verification passed:
  `cmd /c python -m pytest tests\test_delta_stream_service.py::test_delta_stream_manager_exposes_paper_only_runner_controls -q`
  returned `1 passed`; `npm test -- StrategyWorkspaceTabs` returned `3
  passed`; `npm run build` passed.
- Dashboard validation now renders the Strategy Builder go-live quality
  checklist from validation reports, giving operators a direct pass/block view
  of schema, product, warmup, stale-data, evidence, backtest, OOS,
  walk-forward, paper, testnet, reconciliation, kill-switch, approval, and live
  adapter gates.
- Dashboard quality-checklist verification passed:
  `npm test -- StrategyValidationPanel` returned `1 passed`; `npm run build`
  passed.
- Strategy Builder rule-operator coverage now exercises every declared v1 rule
  operator through the public `preview_strategy` path, with passing and blocking
  cases plus a guard that the test list matches `RULE_OPERATORS`.
- Rule-operator verification passed:
  `cmd /c python -m pytest tests\test_strategy_builder_rule_operators.py tests\test_strategy_builder_schema.py tests\test_strategy_builder_backtest.py -q`
  returned `77 passed`.
- The dynamic condition-group editor now exposes target-value inputs for
  numeric indicator comparison rules, so registry-driven indicators such as ADX
  can edit both comparison thresholds and default indicator parameters.
- Indicator target-value UI verification passed:
  `npm test -- StrategyConditionGroupsEditor` returned `2 passed`; `npm run
  build` passed.
- Strategy Builder validation reports now include a go-live quality checklist
  matching the revamp plan, with local evidence for schema, rule evidence,
  stale data, warmup, fee/slippage backtests, OOS, walk-forward, and
  forward-paper status, plus explicit blocked states for external live gates.
- Quality-checklist verification passed:
  `cmd /c python -m pytest tests\test_strategy_builder_backtest.py tests\test_delta_stream_service.py::test_delta_strategy_builder_backtests_stored_completed_candles -q`
  returned `11 passed`.
- Builder Canvas stage mapping now preserves explicit `risk`, `exit`, and
  `safety` condition-group stages instead of folding them into entry, so the
  advanced/simple canvas and inspector show full staged architecture counts.
- Canvas-stage verification passed:
  `npm test -- StrategyCanvasOverview` returned `1 passed`; `npm run build`
  passed.
- Backend strategy templates now include the Funding Filter template from the
  Phase 3/UI catalog, keeping backend template drafts aligned with all visible
  Builder Library templates.
- Funding-template verification passed:
  `cmd /c python -m pytest tests\test_strategy_builder_templates.py tests\test_delta_stream_service.py::test_delta_strategy_builder_endpoint_contract_is_paper_only -q`
  returned `5 passed`.
- Rule evidence now has the revamp-plan typed boundary:
  `RuleEvidence` is exported from `trading_ai.strategy_engine`, normalizes
  candle/source/timestamp/warmup/latency metadata, and preserves the existing
  dict evidence API for current preview callers.
- Evidence-model verification passed:
  `cmd /c python -m pytest tests\test_strategy_builder_schema.py tests\test_dynamic_indicators.py tests\test_strategy_builder_backtest.py -q`
  returned `40 passed`.
- The live preview stream contract now uses one shared payload builder for the
  FastAPI gateway WebSocket/SSE path and the lightweight HTTP SSE path. Stream
  frames include the revamp-plan fields (`strategy_id`, `symbol`, `score`,
  `direction`, `rules`) while preserving the existing preview payload.
- Preview-stream verification passed:
  `cmd /c python -m pytest tests\test_strategy_builder_fastapi_gateway.py tests\test_strategy_builder_schema.py -q`
  returned `33 passed, 2 skipped`.
- Delta product catalog persistence now includes the revamp-plan cache aliases
  (`min_order_size`, `trading_status`) while keeping backward-compatible loads
  for existing `minimum_order_size`/`state` cache files.
- Product-catalog verification passed:
  `cmd /c python -m pytest tests\test_live_trade_guard.py -q` returned `8
  passed`; `cmd /c python -m pytest tests\test_delta_stream_service.py -k
  live_guard -q` returned `2 passed, 37 deselected`.
- Strategy templates are now a backend Strategy Builder catalog as well as a
  UI feature: the runtime can list templates and materialize paper-only drafts
  for Trend Pullback, Breakout Retest, Orderbook Scalper, and Avoid Bad Market,
  and the FastAPI/lightweight HTTP gateways expose template list/apply routes.
- Strategy-template verification passed:
  `cmd /c python -m pytest tests\test_strategy_builder_templates.py tests\test_strategy_builder_fastapi_gateway.py tests\test_delta_stream_service.py::test_delta_strategy_builder_endpoint_contract_is_paper_only -q`
  returned `15 passed, 2 skipped`; adjacent schema/template checks returned
  `26 passed`.
- Dashboard template selection now loads the backend strategy-template catalog
  when available and falls back to the local template list, keeping the visible
  Library UI aligned with the backend runtime contract.
- Dashboard-template verification passed:
  `npm test -- strategyBuilderApi StrategyBuilderWorkbench` returned `5
  passed`; `npm run build` passed.
- IndicatorEngine now exposes the standardized completed-candle `evaluate`
  entrypoint from the revamp plan: it can read from a candle store, resample by
  rule timeframe, attach candle/source/warmup metadata, and mark unsupported
  candle indicators for the existing live-feature fallback path.
- Indicator-engine verification passed:
  `cmd /c python -m pytest tests\test_dynamic_indicators.py tests\test_strategy_builder_schema.py -q`
  returned `30 passed`; adjacent dynamic/schema/backtest checks returned `39
  passed`.
- Historical replay now builds the scrubber timeline around the selected candle
  frame, ending at the selected index instead of always showing the latest
  frames, so operators do not see future decisions while inspecting an older
  historical point.
- Replay verification passed:
  `cmd /c python -m pytest tests\test_strategy_builder_backtest.py -q`
  returned `9 passed`; adjacent Strategy Builder backtest/HTTP/FastAPI checks
  returned `31 passed, 1 skipped`.
- v1-to-v2 migration now preserves existing staged condition groups
  (`filter`, `entry`, `avoid`, `risk`, `exit`, `safety`) and orders migrated
  groups by the target canvas flow instead of collapsing all v1 groups into
  entry conditions.
- Migration verification passed:
  `cmd /c python -m pytest tests\test_strategy_builder_schema.py -q`
  returned `22 passed`; adjacent schema/backtest/decision-evidence checks
  returned `31 passed`.
- Strategy Builder v2 deployment validation now requires the complete live
  guard gate set (`backtest`, `oos`, `walk_forward`, `paper`, `testnet`,
  `operator`) and the canvas compiler rejects live-enabled deployment intent
  instead of silently coercing it to paper mode.
- v2 deployment safety verification passed:
  `cmd /c python -m pytest tests\test_strategy_builder_schema.py -q`
  returned `21 passed`; adjacent Strategy Builder HTTP/FastAPI/schema checks
  returned `43 passed, 1 skipped`.
- Builder Canvas now includes a selectable canvas-stage inspector for both the
  React Flow advanced view and the simple fallback, showing stage status,
  group/rule counts, active rules, details, and preview evidence without
  changing the existing rule editor.
- Canvas UI verification passed:
  `npm test -- StrategyCanvasOverview` returned `1 passed`; dashboard Vitest
  returned `29 passed`; `npm run build` passed; and `npm run test:e2e`
  returned `5 passed`.
- DeltaStreamManager now builds its public websocket subscription through the
  extracted `DeltaPublicWebSocketConfig` market-data boundary while preserving
  the compact ticker, ob_l1, funding, ob_l2, trades, and symbol-less
  system-status channel contract.
- Market-data boundary verification passed:
  `cmd /c python -m pytest tests\test_market_data_boundary.py tests\test_delta_stream_service.py::test_delta_stream_manager_subscribes_public_compact_channels -q`
  returned `6 passed`.
- Phase 0 updated with explicit backend/API/UI/browser inspection gates.
- Phase 1 started: v1 preview now normalizes rule evidence with rule id,
  indicator, symbol, timeframe, source, closed-candle status, warmup, latency,
  expected condition, pass/fail, score contribution, and reason while
  preserving existing payload fields.
- Phase 2 started: added `strategy_builder.v2` validation, v1-to-v2 migration,
  canvas-to-v2 compiler, and side-by-side v1/v2 store validation.
- Focused verification passed:
  `cmd /c python -m pytest tests\test_strategy_builder_schema.py tests\test_dynamic_indicators.py -q`
  returned `16 passed`.
- Broader adjacent verification initially exposed an obsolete Delta runner
  fixture:
  `tests\test_delta_stream_service.py::test_delta_continuous_runner_tracks_and_applies_isolated_crypto_pnl`
  opened a bearish/SELL crypto paper position and then moved price higher
  while expecting positive realized PnL. The fixture now moves price lower
  after entry, matching the current short direction and ATR-based crypto exit
  behavior.
- Adjacent verification passed:
  `cmd /c python -m pytest tests\test_strategy_builder_schema.py tests\test_strategy_builder_backtest.py tests\test_dynamic_indicators.py tests\test_decision_evidence.py tests\test_delta_stream_service.py -q`
  returned `58 passed`.
- Phase 3 started: extracted Strategy Builder service/API calls into
  `dashboard/src/features/strategy-builder/api.js`, added API contract tests,
  and cleaned visible Strategy Builder encoding artifacts without changing the
  current layout.
- Dashboard verification passed:
  `npm test` returned `11 passed`; `npm run build` passed; `npm run test:e2e`
  returned `5 passed`, including desktop and narrow-width Strategy Builder
  checks. Browser plugin control was not exposed in this session, so project
  Playwright was used as the UI inspection tool.
- Paper Monitor now exposes the same live-approval blockers that lock the
  deployment gate, including trade-only API proof and IP whitelist proof, so
  operators can diagnose paper/testnet readiness without jumping tabs.
- Focused UI verification passed:
  `npm test -- StrategyWorkspaceTabs` returned `3 passed`; broader dashboard
  verification returned `29 passed`; `npm run build` passed.
- Operator approval API now fails closed on the full pre-approval guard set
  before recording approval, preventing direct API calls from bypassing UI
  blockers for product IDs, API safety, testnet, reconciliation, kill switch,
  or stream health.
- Focused live-guard verification passed:
  `python -m pytest tests\test_live_control.py tests\test_delta_stream_service.py::test_delta_operator_approval_api_requires_all_preapproval_guards tests\test_delta_stream_service.py::test_delta_live_guard_endpoint_remains_unavailable_and_persists_kill_switch -q`
  returned `4 passed`.
- Live Guard now includes explicit stream data freshness and risk-limit
  configuration checks in both backend approval readiness and the dashboard
  checklist, matching the production hardening requirement that fresh data and
  risk limits pass before approval.
- Verification passed:
  focused Strategy Builder/live-guard backend suites returned `80 passed, 1
  skipped`; dashboard Vitest returned `29 passed`; `npm run build` passed; and
  `npm run test:e2e` returned `5 passed`.
- Real-time preview SSE/WebSocket frames now include explicit stream metadata
  (`read_only=true`, `live_execution=blocked`, source, symbol) across the
  legacy HTTP gateway and FastAPI gateway, proving streamed preview updates are
  not an execution path.
- Focused stream contract verification passed:
  `python -m pytest tests\test_strategy_builder_http.py tests\test_strategy_builder_fastapi_gateway.py -q`
  returned `22 passed, 1 skipped`.
- Strategy paper status now includes a read-only monitor block with scoped
  latest decisions, accepted/rejected counts, open paper positions, MTM paper
  PnL, PnL attribution, reconciliation evidence, recent execution alerts, and
  validation/paper/testnet report links. The Paper/Testnet Monitor surfaces
  those fields without adding any execution affordance.
- Focused monitor verification passed:
  `python -m pytest tests\test_delta_stream_service.py::test_delta_stream_manager_exposes_paper_only_runner_controls -q`
  returned `1 passed`; `npm test -- StrategyWorkspaceTabs` returned `3
  passed`.
- Broader monitor verification passed:
  `python -m pytest tests\test_delta_stream_service.py::test_delta_stream_manager_exposes_paper_only_runner_controls tests\test_strategy_builder_http.py tests\test_strategy_builder_fastapi_gateway.py -q`
  returned `23 passed, 1 skipped`; dashboard Vitest returned `29 passed`;
  `npm run build` passed; and `npm run test:e2e` returned `5 passed`.
- Backtest Lab now accepts and persists a funding/carry-cost assumption
  (`funding_bps`) through direct backtests, parameter compare, validation
  reports, and walk-forward segments. The dashboard exposes a funding-bps input
  beside fill mode and displays the active funding assumption in the Backtest
  Lab summary.
- Focused funding-cost verification passed:
  `python -m pytest tests\test_strategy_builder_backtest.py -q` returned `8
  passed`; `npm test -- strategyBuilderApi StrategyValidationPanel` returned
  `4 passed`.
- Broader funding-cost verification passed:
  `python -m pytest tests\test_strategy_builder_schema.py tests\test_strategy_builder_backtest.py tests\test_strategy_builder_http.py tests\test_strategy_builder_fastapi_gateway.py -q`
  returned `49 passed, 1 skipped`; dashboard Vitest returned `29 passed`;
  `npm run build` passed; and `npm run test:e2e` returned `5 passed`.
- Testnet readiness now renders a lifecycle checklist for required checks
  including placement, cancellation, partial fill, duplicate prevention,
  restart recovery, bracket behavior, and reconciliation, with per-check
  missing/failed/passed status and evidence timestamps.
- Focused lifecycle checklist verification passed:
  `npm test -- StrategyValidationPanel` returned `1 passed`.
- Broader lifecycle checklist verification passed:
  dashboard Vitest returned `29 passed`; `npm run build` passed; and `npm run
  test:e2e` returned `5 passed`.
- Real-time preview status is now visible in the read-only preview card:
  `idle`, `connecting`, `live`, `error`, or `unavailable`, while manual Preview
  remains available as a fallback.
- Focused stream-status verification passed:
  `npm test -- StrategyValidationPanel` returned `1 passed`.
- Broader stream-status verification passed:
  dashboard Vitest returned `29 passed`; `npm run build` passed; and `npm run
  test:e2e` returned `5 passed`.
- Indicator Lab now includes an Evidence Health summary for the selected
  symbol/timeframe, showing latest candle/source timestamp, live-candle count,
  stale row count, and warmup pass coverage from streamed preview evidence.
- Focused Indicator Lab verification passed:
  `npm test -- StrategyWorkspaceTabs` returned `3 passed`.
- Broader Indicator Lab verification passed:
  dashboard Vitest returned `29 passed`; `npm run build` passed; and `npm run
  test:e2e` returned `5 passed`.
- Backtest Lab now renders promotion-gate failed requirements as explicit
  checklist rows with threshold details, so operators see the exact blocker
  instead of only the summary reason.
- Promotion blocker UI verification passed:
  `npm test -- StrategyValidationPanel` returned `1 passed`; dashboard Vitest
  returned `29 passed`; `npm run build` passed; and `npm run test:e2e`
  returned `5 passed`.
- Paper Monitor now renders the latest strategy-scoped journal decisions as a
  timeline with status, journal id, symbol, and first rejection/acceptance
  reason beside the existing paper PnL, positions, alerts, and report links.
- Paper decision timeline verification passed:
  `npm test -- StrategyWorkspaceTabs` returned `3 passed`; dashboard Vitest
  returned `29 passed`; `npm run build` passed; and `npm run test:e2e`
  returned `5 passed`.
- Operator approval is now blocked by the global live switch and missing
  production-adapter evidence, and approvals written through the Delta manager
  are tied to a guard-evidence digest covering validation, testnet,
  reconciliation, product resolution, API safety, data freshness, risk limits,
  kill-switch, stream health, and adapter attachment.
- Live-approval safety verification passed:
  `cmd /c python -m pytest tests\test_live_control.py
  tests\test_live_trade_guard.py tests\test_delta_execution_adapter_testnet.py
  tests\test_delta_stream_service.py::test_delta_live_guard_endpoint_remains_unavailable_and_persists_kill_switch
  tests\test_delta_stream_service.py::test_delta_operator_approval_api_requires_all_preapproval_guards
  tests\test_delta_stream_service.py::test_delta_live_guard_heartbeat_engages_kill_switch_and_alerts
  -q` returned `31 passed`.
- Strategy Builder live guard now has a fail-closed production-adapter
  readiness probe. It only reports attached when production environment,
  global live switch, Delta credentials, HTTPS non-testnet production base URL,
  product catalog, LiveTradeGuard, local order-intent store, and an order-risk
  evaluator can be constructed without sending an order.
- Live Guard UI now shows production-adapter blocker details instead of only
  `Missing`, and `.env.example` documents the required production-readiness
  variables.
- Production-adapter readiness verification passed:
  focused live-guard backend checks returned `2 passed`; the broader live
  safety suite returned `31 passed`; `npm test -- StrategyValidationPanel`
  returned `1 passed`; dashboard Vitest returned `29 passed`; `npm run build`
  passed; and `npm run test:e2e` returned `5 passed`.
- Final Delta Strategy Builder completion audit fixed lazy local-route dispatch,
  aligned the shipped Trend Pullback, Breakout Retest, and Avoid Bad Market
  templates with their specified exits and safety evidence, propagated Delta
  system status into rule evidence, and corrected undefined Strategy Builder
  theme tokens that reduced light-mode contrast.
- The final audit also replaced direction-dependent Delta paper PnL test data,
  restored Indian runner exit-config precedence, and made the Zerodha tool test
  use its isolated contract fixture instead of a missing repository file.
- Final verification passed: `python -m pytest -q` returned `456 passed, 2
  skipped`; dashboard Vitest returned `31 passed`; `npm run build` passed; and
  `npm run test:e2e` returned `5 passed`. Desktop and 430px Playwright
  screenshots were inspected with no overlap or unreadable Strategy Builder
  controls.
- Phases 0 through 8 are implemented. Production activation remains
  intentionally locked until operator-supplied credentials and current
  validation, testnet lifecycle, reconciliation, API-safety, product-catalog,
  stream-health, risk-limit, kill-switch, and approval evidence all pass.

### Phase 0 - Baseline And Guardrails

- Keep Strategy Builder v1 paper-only and read-only for preview/backtest.
- Preserve existing endpoints until v2 has equivalent backend, dashboard, and
  paper-runner coverage.
- Treat `delta_stream_service.py` as the current gateway while extracting
  tested seams gradually.
- Use the cheapest inspection tool that proves the result:
  - backend contracts: targeted `rg`, focused file reads, and focused pytest;
  - service/API behavior: focused service tests or narrow local runner command;
  - UI structure: component tests and source inspection first;
  - visual quality: Playwright/browser screenshots on desktop and mobile after
    UI changes;
  - runtime UI behavior: browser/Playwright interaction against the local
    dashboard only after build/tests pass.
- Verify every phase with focused backend tests, dashboard tests, production
  build, and Playwright/browser inspection when UI behavior or layout changes.

Acceptance:

- `architecture.md` names the v2 target architecture and coexistence rule.
- No live adapter, live switch, or production order path is relaxed.
- Each phase records which backend/API/UI/browser inspections were used, so UI
  mistakes are caught before moving to the next phase.

### Phase 1 - v1 Evidence Upgrade

- Add a normalized rule-evidence shape for current v1 evaluations.
- Include source, symbol, timeframe, candle open/close time, closed-candle
  status, freshness/staleness, latency, warmup, actual values, expected
  condition, pass/fail, score contribution, and reason.
- Keep completed candles as the default execution source; intrabar values are
  preview-only unless explicitly marked non-executing.
- Surface these fields in Strategy Builder preview and Decision Report where
  useful.

Acceptance:

- Existing v1 strategies still validate and preview.
- Focused tests cover every supported rule operator and evidence metadata.
- Decision evidence snapshots remain backward compatible for older journal
  rows.

### Phase 2 - v2 Schema, Compiler, And Migration

- Add `strategy_builder.v2` beside v1, not as a replacement.
- Model market filters, entry groups, avoid groups, entry plan, exit plan, risk
  policy, deployment state, symbols, timeframes, and live guard requirements.
- Add a compiler from visual/canvas blocks into deterministic executable rule
  groups.
- Add v1-to-v2 migration that maps existing trend rules into v2 entry/trend
  groups.
- Expose schema/registry metadata for dynamic UI forms.

Acceptance:

- v1 and v2 strategies can coexist in storage.
- Migration is deterministic and round-trip safe enough for preview/backtest.
- v2 validation rejects live-enabled definitions unless all existing live
  guard requirements remain satisfied.

### Phase 3 - Dashboard Extraction And Simple Mode

- Extract Strategy Builder code from `dashboard/src/main.jsx` into
  `dashboard/src/features/strategy-builder/`.
- Keep the current table/form editor as simple mode.
- Add reusable components for library, rule groups, rule cards, inspector,
  preview, backtest summary, live guard, and API access.
- Keep UI registry-driven: indicator registry and schema metadata decide
  parameters, operators, and form controls.

Acceptance:

- Current Strategy Builder UI still renders and saves existing v1 definitions.
- Component tests cover the extracted feature surface.
- Production build passes.
- Browser inspection confirms the extracted UI preserves current desktop and
  mobile layout before adding canvas features.

### Phase 4 - Visual Canvas And Templates

- Add a visual canvas mode for Market Filters, Entry Conditions, Entry Planner,
  Risk Sizing, Exit Manager, Avoid Rules, and Safety Gates.
- Add a right-side inspector for selected nodes.
- Add initial templates: EMA trend pullback, breakout retest, orderbook
  scalper, funding filter, and avoid-bad-market.
- Keep advanced JSON visible only as an inspection/debug drawer, not the main
  workflow.

Acceptance:

- Canvas definitions compile to v2 strategy JSON.
- Simple mode remains usable.
- Desktop and mobile Playwright/browser coverage verifies no overlap, readable
  text, stable controls, and the main canvas/inspector/preview workflow.

### Phase 5 - Indicator Lab And Real-Time Preview

- Add an Indicator Lab for BTCUSD/ETHUSD, timeframe selection, latest candles,
  generated indicator values, warmup, staleness, and source timestamps.
- Add live preview updates through SSE/WebSocket or the narrowest reliable
  streaming layer.
- Stream pass/fail state, strategy score, blockers, and latest evidence without
  requiring a manual Preview click.
- Add replay/scrub mode later only after live preview is stable.

Acceptance:

- Preview updates never create journal rows, positions, or orders.
- Closed-candle evidence is clearly separated from intrabar preview.
- Focused service tests cover stream payloads and stale/missing data behavior.

### Phase 6 - Backtest Lab And Promotion Evidence

- Expand Backtest Lab with equity curve, drawdown, trade distribution, win
  rate, profit factor, expectancy, average R, fees, slippage, funding/cost
  assumptions, OOS split, and walk-forward stability.
- Ensure backtest uses the same compiled rule engine as preview/paper.
- Persist validation reports for promotion gates.

Acceptance:

- Same strategy definition produces consistent preview/backtest rule evidence.
- Promotion gate reports the exact failed requirement.
- Backtest tests cover fees, slippage, fill assumptions, OOS, and
  walk-forward segments.

### Phase 7 - Strategy-Specific Paper And Testnet Monitor

- Add strategy-specific paper runner controls and monitor rows.
- Show latest decisions, accepted/rejected signals, rule timeline, paper PnL,
  open positions, reconciliation status, runtime exceptions, and report links.
- Extend testnet readiness to require lifecycle evidence: placement,
  cancellation, rejection, partial fill, restart recovery, duplicate
  prevention, bracket behavior, and reconciliation.

Acceptance:

- Paper/testnet monitor cannot bypass existing live guard.
- Reconciliation failures remain fail-closed.
- Testnet status alone is never treated as production readiness.

### Phase 8 - Production Hardening Only After Evidence

- Keep global `LIVE_TRADING_ENABLED=true` as a required production precondition.
- Require current validation report, testnet lifecycle report, operator approval
  tied to current evidence, clean reconciliation, kill switch off, fresh data,
  risk limits, product catalog resolution, and attached production adapter.
- Require idempotent client order ids and reduce-only exits where applicable.
- Add heartbeat and automatic kill-switch on unhealthy state.

Acceptance:

- Production remains disabled until every live guard item passes.
- Any validation/testnet/report change invalidates prior operator approval.
- No strategy can place an order by symbol alone; product metadata must resolve
  the order contract.

## June 21 Strategy Builder Exit Protection

- Added durable favorable-PnL high-water marks to paper positions.
- Implemented configurable move-to-breakeven after R and ATR trailing exits;
  both survive runner restarts and remain paper-only.
- Added Builder controls for ATR stop multiple, breakeven R, and trailing-arm R.
- Verification: new exit tests passed (`3 passed`), adjacent strategy/execution
  suites passed (`37 passed`), dashboard Vitest passed (`14 passed`), production
  build passed, and `git diff --check` passed. The known missing Zerodha fixture
  failure remains unrelated.

## June 21 Delta Reconciliation Gate

- Added authoritative account reconciliation for restart/live readiness. It
  compares durable local order intents with Delta open orders and compares
  expected positions with exchange positions.
- Reconciliation now fails closed on unknown exchange orders, missing exchange
  orders, position drift, API failure, absent evidence, or unreadable evidence.
  Reports are persisted atomically and exposed in the dashboard live gate.
- Added authenticated open-order retrieval to the signed Delta client. No
  production adapter is attached and Strategy Builder v1 remains paper-only.
- Verification: focused execution/guard suites passed (`22 passed`), focused
  reconciliation/service suite passed (`13 passed`), dashboard Vitest passed
  (`14 passed`), and production build passed. Full suite: `379 passed`,
  `5 failed`; all five are the previously documented legacy Delta-runner,
  Indian exit, scalar brain-timeframe, and missing Zerodha fixture failures.
- External acceptance remains blocked on operator-supplied Delta testnet
  credentials/base URL and real lifecycle evidence. No testnet or live order
  was sent during this work.

## June 21 Decision Report Enhancement Plan

- Audited Decision Report against Strategy Profile, Brain Config, journal, and
  rendered UI contracts. Historical rows currently retain consensus signals
  but not full event-time indicator/config/brain evidence; the report replays
  them with current settings, which can create misleading mismatches.
- Added a phased event-time evidence, drift classification, UI, and Playwright
  plan to `BRAIN_TIMEFRAME_SCORING_UI_PLAN.md`.
- Existing Playwright baseline: narrow Strategy Builder test passed; desktop
  failed only because an unscoped `Bollinger Bands` locator matches the
  registry label and three select options. The Decision Report has no E2E
  coverage yet.

## June 21 Decision Report Evidence Implementation

- Added versioned `decision_evidence.v1` snapshots to new Delta paper journal
  rows before position mutation. Snapshots retain Strategy Builder definition
  and fingerprint, evaluated indicator rules, Brain Config and fingerprint,
  complete Brain outputs/timeframe rows, collaboration math, source timestamp,
  and final gate results.
- Decision Report now treats journal evidence as recorded truth and separates
  current-configuration replay. It labels rows `PASS`, `CONFIG_DRIFT`, or
  `EVIDENCE_GAP`; legacy rows are no longer presented as complete event-time
  evidence.
- Upgraded the UI with evidence/config timestamps and fingerprints, indicator
  rule/status/source columns, configured brain timeframes, weights,
  contributions, data status, and expandable per-timeframe formula evidence.
- Added Decision Report Playwright coverage at desktop and 430px widths and
  fixed the pre-existing ambiguous Strategy Builder locator.
- Verification: focused Python evidence/report/journal tests `4 passed`, Delta
  pipeline regressions `3 passed`, React/Vitest `15 passed`, production build
  passed, and Playwright `4 passed`. Live execution remains disabled.

## June 21 Brain Config Timeframe Display Fix

- Brain Scores now receives canonical configured timeframe arrays directly from
  the backend and uses them for every brain card, even when a cached runtime
  output contains only its previous single timeframe.
- Brain evaluation exceptions are isolated per timeframe. One failed timeframe
  becomes explicit `missing_data` evidence without discarding the other
  configured timeframe labels or results.
- Verification: backend/UI focused tests `14 passed` and `16 passed`, production
  build passed, and Playwright `5 passed`, including FlowBrain configured as
  `4h / 1m / 5m / 15m` while its stale runtime output contained only `1m`.

## June 21 Decision Report Per-Timeframe Validation

- Corrected the scope from Brain Scores display to the Decision Report itself.
  The report now emits one validation row for every timeframe selected in
  Configure Brains, including status, direction, score, confidence, formula
  components, evidence, and recorded/current validation.
- Legacy journal rows use clearly labeled `current_replay_only` evidence;
  future `decision_evidence.v1` rows compare event-time and current replay per
  timeframe. Missing inputs are `missing_data` abstentions and cannot borrow
  another timeframe's values.
- Added Decision Report summary coverage and a read-only `Test latest data`
  action backed by `POST /decision-report/refresh`; it regenerates both JSON
  and Markdown reports without changing positions or placing orders.
- Regenerated the current report: `6` decisions, `126` configured/tested Brain
  timeframe rows, `48` explicit missing-data rows, and `0` timeframe
  mismatches. Overall status remains `evidence_gap` because these six historical
  journal rows predate event-time evidence snapshots.
- Verification: focused Python `16 passed`, service regression `1 passed`,
  React/Vitest `16 passed`, production build passed, and Playwright `5 passed`.

## June 20 Delta Strategy Builder Foundation

- Added paper-only `strategy_builder.v1` contracts and legacy profile migration.
- Added grouped rule preview with explicit independent Brain confirmation;
  strategy-derived TrendBrain is excluded to prevent double counting.
- Added `GET /strategy-builder` and `POST /strategy-builder/preview` to the
  Delta service. Preview is read-only and cannot produce an executable order.
- Upgraded the Strategy Profile surface into a visual Strategy Builder with a
  permanent PAPER ONLY banner, decision flow, profile metrics, and preview card.
- UI work now requires browser-automated visual and interaction verification.
- Verification: focused Python tests passed (`4 passed`), dashboard Vitest
  passed (`14 passed`), production build passed, and Playwright desktop/mobile
  Strategy Builder checks passed (`2 passed`). The pre-existing Delta runner
  test expecting a legacy second-iteration order remains unrelated and failing.

## June 20 Delta Strategy Builder Phase Expansion

- Phase 0: added fail-closed `LIVE_TRADING_ENABLED=false` configuration and
  secret-free `.env.example`; production Delta clients require the global flag
  and a complete live guard.
- Phase 1: added durable `strategy_builder.v1` storage, profile migration,
  validation, import/export round trips, and active strategy selection.
- Phase 2: added a registry for current indicators plus ATR, funding, OI, and
  orderbook evidence; Bollinger/ADX remain explicitly planned. Direction-aware
  groups now support bullish and bearish strategies without double counting
  TrendBrain.
- Phase 3: expanded the visual Builder with strategy library, indicator
  registry, group logic, deployment gates, and a disabled live control.
- Phase 4: added next-frame cost-aware backtesting, chronological OOS split,
  walk-forward segments, promotion gates, and Delta paper-runner DSL gating.
  Direct Delta-candle ingestion and forward-paper duration tracking remain.
- Phase 5: added injectable signed REST client, durable order intents,
  idempotency, restart recovery, rejection/network handling, partial fills,
  cancellation, bracket endpoint support, private update handling, and
  reconciliation. Real testnet verification is blocked on credentials and
  authoritative API-contract access.
- Phase 6: added production-only live guard checks, persistent kill switch,
  emergency cancellation, and a local guard-status endpoint. Live remains
  unavailable and cannot be enabled from the dashboard.
- Verification: focused backend suite passed (`24 passed`), dashboard Vitest
  passed (`14 passed`), and production build passed. Full suite: `356 passed`,
  `5 failed`; the failures are legacy Delta-runner, Indian exit, old scalar
  brain-timeframe expectations, and missing Zerodha sample-data regressions.
- Current blockers: Delta testnet credentials, verification of current official
  signing/base-URL contracts (official docs returned access challenges), and a
  temporary browser-automation approval usage limit.

## June 20 Delta Strategy Builder Continuation

- Completed direct backtesting from stored completed Delta candles using
  point-in-time indicator evidence, next-candle-open execution, conservative
  intrabar stop/target ordering, fees, slippage, chronological OOS, and
  walk-forward segmentation.
- Added durable per-strategy validation reports and forward-paper duration,
  decision, closed-trade, exception, and reconciliation tracking. The automatic
  Delta paper CLI now records forward evidence.
- Added explicit testnet evidence governance: authenticated testnet status alone
  is insufficient; place, cancel, partial fill, rejection, network failure,
  duplicate, restart, bracket, and reconciliation checks must all pass.
- Added product catalog validation, tick/quantity constraints, deterministic
  strategy-to-order intents, signed HTTP transport/error handling, Delta margin/
  leverage/liquidation/cost risk previews, and critical execution alerts.
- Added evidence-bound operator approval. Any validation or testnet report
  change automatically invalidates previous live approval.
- Expanded the Strategy Builder library with clone/import/export/archive,
  nested condition groups, stateful rule operators, stored-candle backtests,
  promotion metrics, and manual live-approval phrase controls.
- Verification: focused backend suites passed (`31 passed`, then additional
  execution/risk suites passed); dashboard Vitest `14 passed` and production
  build passed. Playwright remains blocked because the execution access token
  must be refreshed by signing in again.

## Current Design References

- `architecture.md`: stable architecture, evidence-engine direction, safety
  gates, and learning governance.
- `SIGNAL_ENGINE_REFACTOR_PLAN.md`: active implementation plan for
  candle-based multi-timeframe signal generation, signal-aware exits,
  cost-aware PnL, explainability, backtesting, and final brain consolidation.
- `BRAIN_TIMEFRAME_SCORING_UI_PLAN.md`: focused active plan for Configure
  Brains multi-timeframes, percentage-based weighted brain scoring, Summary,
  and Brain Scores UI alignment.
- `SEMANTIC_PROJECT_INDEX.md`: compact code-navigation index for future
  conversations.

Historical strategy notes from June 17 are archived under
`docs/archive/2026-06-17-strategy-dump/`. They are useful background, but not
active implementation guidance.

## Current System Status

| Area | Component | Status | Runtime / blocker |
|---|---|---|---|
| Kotak/NSE | Session and live market data | Ready, login required | Credentials are configured; each new service session needs runtime TOTP before live ticks, option chain, depth, IV, OI, and breadth are available. |
| Kotak/NSE | Unified brain | Live paper testing | Ten configurable brains now produce the paper decision; MacroBrain and ContextBrain disabled by default (always abstain). |
| Kotak/NSE | Brain config UI | Working | Users can enable/disable brains and adjust weights live from the Brain → ⚙️ Configure tab. Changes take effect on the next runner iteration. |
| Kotak/NSE | Index paper worker | Automatic | Starts with the application and waits for authenticated, fresh Kotak data. |
| Kotak/NSE | NIFTY 50 shares below INR 1,000 | Automatic | Starts with the application, waits for Kotak readiness, and caps each entry at INR 10,000. |
| Kotak/NSE | BANKNIFTY options | Implemented, validation pending | One-lot OTM option selling uses 30 shares. A legacy bear-call paper position must be retired using live option prices before clean forward validation. |
| Crypto/Delta | Public market data | Working | BTCUSD and ETHUSD stream, candles, funding/OI, depth, trade flow, and advisory context are collected without credentials. |
| Crypto/Delta | Dashboard loading | Working | Live dashboard requests use incremental journal reads and cached background intelligence/performance. Typical local response is below 0.6 seconds instead of 2-6 seconds. |
| Crypto/Delta | Unified brain | Live paper testing | Ten configurable brains, weighted collaboration, and divergence are visible in the live dashboard and feed the paper-only worker. |
| Crypto/Delta | Brain config UI | Working | Same ⚙️ Configure tab wired to Delta service on port 8766. |
| Crypto/Delta | Paper worker | Automatic | Starts with the application; quantity is 1 per entry with one permitted EMA44 average re-entry. |
| Shared | MA strategy | Working | EMA 9/21/44 trend, MACD crossover, RSI reversal, EMA44 re-entry, fixed stop 1,000 and target 2,000. |
| Shared | PnL engine | Fixed, tested | Crypto paper quantity is normalized BTC/ETH exposure, so PnL is price change multiplied by signed quantity and position size without a second exchange-contract multiplier. Dashboard amounts are shown in USD. |
| Shared | Dashboard | Working | Kotak/NSE and Crypto/Delta remain separate tabs in one viewport-only responsive UI. Kotak login/session details appear only on Overview; Market Data does not duplicate them. |
| Shared | Historical/research pipeline | Working, research-only | Official NSE/BSE acquisition and evaluation run at startup; the current model failed promotion and has no trading influence. |
| Shared | External AI model | Not connected | Current agents are deterministic Python logic. Any future LLM is advisory/explanatory only and never an order authority. |
| Shared | Unified agent-brain strategy | Active in paper mode | Unified outputs, runtime weights, explainable contributions, and paper-only recommendations are active; live broker execution remains disabled. |
| Shared | Strategy profile composer | Foundation complete | Dashboard can edit timeframe/indicator mix, brain confirmation minimum, exit strategy, RR mode, and dynamic risk limits. Entry gate is score-only by default until operator enables enforcement. |
| Docs | Markdown consolidation | Complete | Active root docs are limited to README, architecture, project status, signal refactor plan, semantic index, and token protocol. Superseded plans are archived. |
| Execution | Live broker orders | Disabled / not implemented | Requires explicit approval, static-IP validation, risk gates, human approval, reconciliation, and forward paper evidence. |

## Legacy Code Removal Plan

Purpose: prevent older strategy or agent paths from being accidentally
reactivated by future agents after unified replacements are live.

Active rules:

- Prefer deletion over long-term feature flags once the unified path has tests.
- Keep temporary legacy code only when a current test, reader, or migration path
  still needs it.
- Track each temporary exception with owner, reason, and removal trigger in this
  file.
- Do not create new standalone cleanup-plan Markdown files.

Current cleanup targets:

| Target | Risk | Removal trigger |
|---|---|---|
| `DeltaContinuousConfig.strategy_mode = "legacy"` default | Direct construction can bypass unified strategy profile logic. | Crypto unified entry/rejection regression passes with explicit `unified` default or no mode switch. |
| `CryptoPaperStrategy` legacy basis/OI/depth entry path | Can create trades outside the profile and unified-brain gates if selected. | Unified crypto paper strategy has focused tests for accepted entries, rejections, exits, and position limits. |
| Unused advisory bridge helper paths in `watchlist.py` | Future agents may mistake descriptive advisory output for trade authority. | Tests confirm advisory snapshots remain journal-only and no runtime path calls the bridge. |
| Legacy signal names in journals/dashboard labels | Can hide whether a decision came from unified profile or old strategy. | Journal schema exposes explicit `decision_source` and dashboard consumes it. |

## June 20 Crypto Unified Gate Fix

- Re-enabled crypto `TrendBrain` in `data/brain_config.json` so the unified
  required-core gate can pass when trend evidence is present.
- Normalized active crypto brain weights to Trend 0.30, Volatility 0.20,
  Regime 0.15, Flow 0.20, and Depth 0.15.
- Changed `DeltaContinuousConfig.strategy_mode` default from `legacy` to
  `unified` to prevent direct runner construction from bypassing profile and
  unified-brain logic.
- Made relative `data/brain_config.json` loading fall back to the project root
  when the process CWD has no config file.
- Verification: `cmd /c python -m pytest tests\test_unified_brain_framework.py
  tests\test_delta_scaling_limits.py -q` passed with `11 passed`.

## June 20 Hardcoded MTF Gate Removal

- Removed the hardcoded unified-brain 5m/15m confirmation gate.
- Removed the hardcoded "at least one supporting brain" requirement from the
  unified entry gate.
- Entry ownership is now explicit: TrendBrain is the first gateway through the
  required-core rule, and overall unified brain score/thresholds are the second
  entry check.
- Strategy Profile and per-brain timeframe settings remain the owners of
  timeframe selection; unified brain no longer silently applies an additional
  fixed timeframe veto.
- Verification: `cmd /c python -m pytest tests\test_unified_brain_framework.py
  tests\test_crypto_decision_audit.py tests\test_crypto_real_decision_report.py
  -q` passed with `15 passed`.

## June 20 Crypto Missing Evidence Cleanup

- Current-only brains (`VolatilityBrain`, `FlowBrain`, `DepthBrain`) now
  normalize unsupported 5m/15m config back to 1m instead of abstaining with
  false "no timeframe contract" evidence.
- Delta paper pipelines now prime `FeatureEngine` from
  `data/delta_crypto_mark_candles.jsonl`, so `TrendBrain` is warm immediately
  after service restart instead of waiting for fresh live observations.
- Real decision reports no longer flag 5m/15m VWAP as missing unless the active
  strategy profile actually has VWAP rules for those timeframes.
- Position-limit rejections are reported as expected post-signal risk blocks,
  not decision-gate mismatches.
- Verification: `cmd /c python -m pytest tests\test_crypto_real_decision_report.py
  tests\test_delta_stream_service.py::test_delta_pipeline_primes_feature_engine_from_saved_crypto_candles
  tests\test_unified_brain_framework.py -q` passed with `14 passed`;
  `cmd /c python tools\crypto_real_decision_report.py` returned `status: pass`.

## June 20 Brain Timeframe And Trend Score Fix

- Brain timeframe labels now affect execution where a real timeframe contract
  exists: `RegimeBrain` uses selected 5m/15m technical features instead of
  current 1m fields.
- Current-only brains (`VolatilityBrain`, `FlowBrain`, `DepthBrain`) now
  abstain when configured for 5m/15m/session/4h because no honest scoped
  feature contract exists yet. They no longer reuse current data while being
  labeled as 15m.
- Strategy profile trend score now measures weighted directional alignment.
  EMA, MACD, RSI, VWAP, and CPR contribute full score when direction is
  present instead of shrinking scores to tiny values from small indicator
  distance.
- `min_trend_score` is enforced whenever the profile entry gate is enabled,
  including profiles with required rules.
- Verification: `cmd /c python -m pytest tests\test_unified_brain_framework.py
  tests\test_strategy_profile.py -q` passed with `26 passed`.

## June 20 Brain Multi-Timeframe Scoring UI

- Added `BRAIN_TIMEFRAME_SCORING_UI_PLAN.md` as the focused plan for Configure
  Brains, Summary, Brain Scores, and formula-based Flow/Depth/Volatility
  scoring.
- Changed brain timeframe config to normalize old single-string values into
  arrays, with Trend fixed to `["strategy_profile"]`.
- Configure Brains now uses multi-select timeframe chips for non-Trend brains
  and keeps Trend derived from Strategy Profile.
- Added canonical brain-output fields for display percentage, signed
  directional score, tradeability, weight, weighted contribution, and
  per-timeframe formula rows.
- Reworked Flow, Depth, and Volatility output formulas:
  - Flow: TFI, aggressive volume ratio, OI score, final FlowScore, bull
    probability.
  - Depth: depth imbalance, bid/ask ratio score, confidence factor, optional
    Flow agreement/disagreement adjustment.
  - Volatility: bullish/bearish vote scaled by tradeability, plus a separate
    size multiplier. Disabling it in Configure Brains removes its vote.
- Summary/Brain Scores consume the canonical fields and expanded Brain Scores
  displays per-timeframe formula/missing-data rows.
- Verification: `cmd /c python -m pytest tests\test_unified_brain_framework.py
  tests\test_delta_stream_service.py::test_delta_manager_get_brain_config_returns_all_canonical_brains
  tests\test_delta_stream_service.py::test_delta_manager_update_brain_config_writes_file_and_reloads
  tests\test_delta_stream_service.py::test_delta_manager_brain_config_does_not_change_nse
  tests\test_delta_stream_service.py::test_delta_http_brain_config_accepts_market_query
  tests\test_delta_stream_service.py::test_delta_manager_update_brain_config_rejects_unknown_brain
  -q` passed with `16 passed`; dashboard `npm test` passed with `11 passed`;
  dashboard `npm run build` passed.

## June 20 Brain Multi-Timeframe Data Availability

- Added real rolling market feature contracts for `1m`, `5m`, `15m`, `4h`,
  and `session` using persisted crypto intelligence observations plus the live
  snapshot.
- Flow timeframes now aggregate aggressive buy/sell volume, trade-flow
  imbalance, and OI change from the selected window.
- Depth timeframes now use average top-15 bid/ask depth and scoped imbalance.
- Volatility timeframes now use scoped returns, ATR proxy, candle range, and
  target-volatility scoring.
- Delta dashboard startup now primes its FeatureEngine from saved one-minute
  crypto candles, making Regime 1m/5m/15m indicators available after restart.
- Live validation confirmed every currently selected Trend, Volatility,
  Regime, Flow, and Depth timeframe reports `status=ok`; no enabled Brain Score
  evidence row reports `missing_data`.
- Verification: `tests/test_unified_brain_framework.py` passed with 12 tests
  and `tests/test_delta_stream_service.py` passed with 38 tests.

## June 20 Brain Summary Consolidation

- Merged Collaboration metrics into the Brain Scores card with explicit
  symbol, overall, bullish, bearish, neutral, consensus, and distribution bar.
- Brain Scores now renders enabled brains only; disabled/off brains are hidden.
- Removed visible Backtest Results and the duplicate Strategy Profile Scores
  panel from Summary. Strategy-profile trend scoring remains represented by
  TrendBrain and its expanded evidence.
- Delta dashboard now exposes `brain_symbol`; Crypto currently reports
  `BTCUSD` explicitly.
- Automated React interaction coverage verifies merged collaboration metrics,
  hidden disabled brains, and absence of the removed panels.
- Verification: dashboard tests passed with 13 tests, production build passed,
  and the live payload reported BTCUSD with five enabled brains.

## June 20 Timeframe VWAP Fix

- `OhlcCandleBuilder` now computes candle VWAP from positive per-tick volume
  deltas and trade prices instead of copying the latest snapshot VWAP into the
  whole candle.
- Higher-timeframe VWAP distance now returns unavailable when the completed
  candle has zero volume delta, preventing fake 5m/15m VWAP confirmation.
- Added regression coverage for volume-weighted candle VWAP and no-volume
  higher-timeframe VWAP abstention.
- Verification: `cmd /c python -m pytest tests\test_indian_market_data_engine.py
  tests\test_technical_features.py tests\test_strategy_profile.py -q` passed
  with `34 passed`.

## June 20 Real Crypto Decision Validation Report

- Added `tools/crypto_real_decision_report.py` to validate real Delta journal
  decisions against replayed candles, strategy-profile indicators, all unified
  brain outputs, current brain timeframes, VWAP availability, and rejection
  gates.
- Generated `reports/crypto_real_decision_validation.md` and matching JSON for
  the latest BTCUSD/ETHUSD decisions.
- Report marks actual-vs-recomputed direction, strategy, and order-gate
  mismatches so code/config changes after a journal row are visible.
- Verification: `cmd /c python -m pytest tests\test_crypto_real_decision_report.py
  tests\test_crypto_decision_audit.py -q` passed with `4 passed`.

## June 20 Crypto Decision Report UI

- Added the real crypto decision validation report to the Crypto dashboard as a
  `Decision Report` subtab.
- Exposed `crypto_real_decision_report` from both static React dashboard data
  and the live Delta service `/dashboard` payload.
- `tools/generate_react_dashboard_data.py` now passes the report path
  explicitly so static dashboard refreshes keep the report populated.
- Regenerated `dashboard/public/dashboard-data.json` so static dashboard mode
  includes the latest report.
- Verification: `npm run build` passed, `git diff --check` passed, and
  `cmd /c python -m pytest tests\test_dashboard_latest_decision_agents.py
  tests\test_delta_stream_service.py::test_delta_dashboard_exposes_crypto_real_decision_report
  -q` passed with `3 passed`.
- Known unrelated regression while running the whole Delta service test file:
  `test_delta_continuous_runner_tracks_and_applies_isolated_crypto_pnl` still
  expects a legacy second-iteration crypto order, but unified defaults now reject
  that setup under the new timeframe/brain gates.

## June 18 Documentation Consolidation

- Archived the June 17 strategy dump and duplicate planning documents under
  `docs/archive/2026-06-17-strategy-dump/`.
- Updated the active documentation contract so future sessions read the minimal
  root set instead of stale planning files.
- Promoted durable architecture lessons into `architecture.md`: evidence
  engines, decision gates, cost-aware expected value, and governed learning.
- Corrected the token-optimization protocol to reference files that actually
  exist in this repository.
- Active next engineering focus remains Phase 7 of
  `SIGNAL_ENGINE_REFACTOR_PLAN.md`: cost-aware PnL and execution realism.

## June 18 Strategy Profile Composer

- Added `data/strategy_profiles.json` as the operator-editable strategy profile
  store.
- Added a strategy-profile score composer for 1-minute, 5-minute, and
  15-minute indicator mixes.
- Added `GET/POST /strategy-profile` to Kotak and Delta local services.
- Added a dashboard Strategy Profile tab next to Brain Configure.
- Wired minimum brain confirmation into the runtime risk gate.
- Wired dynamic stop loss, max open positions, max positions per symbol, max
  open risk, max average re-entries, and equity max position value into the
  paper decision path.
- Wired selected exit strategy into paper exit evaluation for fixed,
  SuperTrend reversal, EMA reversal, and brain-score deterioration modes.
- Remaining work: add HH/LL and order-block feature primitives, cost-aware EV
  gating, and profile metadata on journal/position rows.

## June 15 Signal Engine Refactor — Phase 1 (Brain Config UI)

Implements the first phase of `SIGNAL_ENGINE_REFACTOR_PLAN.md`.

### Configuration clarification

Brain enablement and weights are operator-controlled through the NSE and Crypto
Brain Configure UI. MacroBrain and ContextBrain are not permanently disabled;
`data/brain_config.json` contains the current UI selection. This clarification
supersedes the original fixed-preset wording below.

### Problem addressed

All 10 brains were enabled including MacroBrain and ContextBrain which
permanently abstain (no external event feed). Their combined weight (0.07)
counted against the `active_weight >= 0.50` gate, causing the collaboration
engine to reject valid signals with "Less than half of configured brain weight
has usable data."

### Changes delivered

- **`data/brain_config.json`** — MacroBrain and ContextBrain disabled; weights
  redistributed to TrendBrain (0.28), VolatilityBrain (0.12), RegimeBrain (0.22),
  FlowBrain (0.20). Active weight from 8 remaining brains now sums to 1.00.

- **`trading_ai/agents/brains.py`** — `UnifiedBrainFramework` already had
  `reload_config()` and `get_config()` / `get_weights()`. No changes needed.

- **`trading_ai/delta_stream_service.py`** — Added `get_brain_config()` and
  `update_brain_config()` methods to `DeltaStreamManager`. Added `GET /brain-config`
  and `POST /brain-config` routes to `DeltaStreamRequestHandler`.

- **`trading_ai/kotak_session_service.py`** — Added equivalent `get_brain_config()`
  and `update_brain_config()` to `KotakSessionManager`. Added `GET /brain-config`
  and `POST /brain-config` to `KotakSessionRequestHandler`.

- **`trading_ai/indian_paper_runner.py`** — `run_iteration()` now calls
  `pipeline.unified_brain.reload_config()` at the start of each loop so
  config file changes take effect within one cycle (≤60 seconds on NSE).

- **`trading_ai/delta_paper_runner.py`** — Same reload hook added to
  `DeltaContinuousPaperRunner.run_iteration()`.

- **`dashboard/src/main.jsx`** — Added `BrainConfigEditor` React component:
  toggle switches (enable/disable per brain) + weight sliders + Save/Reload
  buttons. Wired as a new "⚙️ Configure" tab inside `BrainTabPanel`. Both
  the Kotak Brain tab (port 8765) and the Crypto Advisory tab (port 8766)
  expose the editor pointing at their respective service.

- **`tests/test_delta_stream_service.py`** — 3 new tests for
  `get_brain_config`, `update_brain_config`, and unknown-brain rejection.

- **`tests/test_kotak_session_service.py`** — 3 new tests for the same
  methods on `KotakSessionManager`.

- **`SIGNAL_ENGINE_REFACTOR_PLAN.md`** — Created. Full 10-phase plan from
  architecture audit through backtesting and cost-aware PnL.

### Verification

- `261 passed, 2 deselected` (excluding pre-existing `tzdata` failures).
- Dashboard production build passed (268 KB JS, 22 KB CSS).
- Backup: `backups/trading_agent_backup_20260615_175813.zip`.

### Next phase

Phase 2 — Collaboration gate refactor: replace `active_weight >= 0.50` with
Required Core Engines logic (TrendBrain required + at least one of
VolatilityBrain / RegimeBrain / OptionsBrain / PatternBrain).
See `SIGNAL_ENGINE_REFACTOR_PLAN.md` Phase 2 for design.

## June 15 Signal Engine Refactor - Phase 2

- Replaced the configuration-dependent `active_weight >= 0.50` rejection with
  required execution evidence.
- `TrendBrain` must produce a non-abstain output.
- At least one supporting brain must produce a non-abstain output:
  `VolatilityBrain`, `RegimeBrain`, `OptionsBrain`, or `PatternBrain`.
- FlowBrain and DepthBrain can contribute to collaboration but cannot open a
  trade without trend and supporting confirmation.
- The rule works with every operator-selected enable/weight configuration.
- Verification: 84 focused tests passed; broad suite reached 269 passed with
  only the two documented Windows `tzdata` failures.
- Next phase: candle-based FeatureEngine inputs and timeframe normalization.

## June 15 Signal Engine Refactor - Phase 3

- Technical and volatility histories now advance from completed 60-second
  candles instead of every raw market snapshot.
- NSE 60-second decisions and Crypto 5-second polling now share the same
  one-minute indicator meaning.
- In-progress candles no longer increase EMA, RSI, MACD, ATR, SuperTrend,
  pattern, realized-volatility, or IV-history counts.
- Existing stored candle history still primes indicators directly after
  restart.
- Added explicit regression coverage proving multiple five-second updates
  produce one completed one-minute observation.
- Verification: 268 broad tests passed with only corrected expectation tests
  remaining; final focused verification passed 11 tests. Dashboard build passed.
- Five-minute and 15-minute confirmation remains Phase 6.
- Next phase: signal-aware exit rules.

## June 15 Signal Engine Refactor - Phase 4

- Extended exit configuration with minimum hold bars, ATR stop/target
  multipliers, and a signal-exit toggle.
- New positions persist their completed technical-history count at entry.
- Bullish and bearish positions close after five completed bars when both
  SuperTrend and an actual EMA fast/slow crossover reverse.
- Profitable positions close when unified consensus falls below `0.35`.
- Crypto uses `2 x ATR` stops and `3 x ATR` targets scaled by paper exposure;
  NSE retains configured fixed stop and target values.
- Pricing errors still hold, and hard stops remain the highest-priority exit.
- Legacy positions without entry bar metadata do not use signal-reversal exits.
- Verification: `274 passed, 2 deselected`; dashboard build passed.
- Next phase: raise unified entry thresholds.

## June 15 Signal Engine Refactor - Phase 5

- Unified NSE and Crypto entries now require consensus of at least `0.70`,
  a directional score of at least `0.60`, and confidence of at least `70.0`.
- Recommendations that miss any threshold resolve to `no_trade` with an
  explicit rejection reason.
- Both paper markets use the same selective gate, reducing low-quality churn.
- Verification: `275 passed, 2 deselected`; dashboard build passed.
- Next phase: multi-timeframe confirmation using 5-minute and 15-minute data.

## June 15 Signal Engine Refactor - Phase 6

- FeatureEngine now maintains completed 5-minute and 15-minute candle histories
  with independent technical indicators for each symbol.
- NSE entries require the 5-minute TrendBrain and 15-minute RegimeBrain to
  align with the unified candidate direction.
- Crypto entries require both 5-minute and 15-minute TrendBrain confirmation.
- Missing, neutral, or contradictory higher-timeframe signals resolve to
  `no_trade`; exit behavior remains unchanged.
- Verification: `278 passed, 2 deselected`; dashboard build passed.
- Next phase: research and implement cost-aware PnL calculators.

- Registered all ten unified brains and added weighted collaboration,
  divergence scoring, explainable contributions, and paper-only recommendations.
- Kotak/NSE and Delta launchers now select unified mode. Existing direct pipeline
  defaults remain backward compatible for replay and regression tests.
- Removed legacy agent boards from both Brain views. Dashboard payloads now
  include unified outputs, weights, collaboration, and contribution values.
- Live verification: Kotak/NSE and Delta each expose 10 brain outputs; both paper
  workers are active. Focused Python regression passed: `27 passed`.
- Merged Kotak open-position MTM and exit evaluation into one position-management
  table with setup, entry, market, PnL limits, exit reason, errors, and actions.
- Added `PNL_REPORT_REDESIGN_PLAN.md` for a reconciled ledger, equity/drawdown,
  cost-aware net PnL, unified-brain outcomes, and separate INR/USD reporting.
- Added matching Kotak and Crypto position workspaces with Open Positions,
  Trade History, and PnL Report tabs. History and PnL reports support a dedicated
  full-screen view, separate INR/USD totals, equity curves, quality checks, and
  strategy metrics.

## June 13 Unified Agent Brain Phase 1

- Added shared advisory metadata for role, evidence family, direction, strength,
  data quality, freshness, required inputs, and evidence IDs.
- Collaboration now counts one vote per independent evidence family. Context,
  regime, health, risk, strategy, confidence, and memory agents cannot create
  directional consensus.
- Corrected crypto OI interpretation to combine price and OI as long build,
  short build, short covering, or long unwind.
- Funding, basis, correlation, positioning, liquidation, and market context
  remain non-directional context and are excluded from new directional
  performance scoring.
- Removed Crypto Market Context and MVP Brain Preview from the default Kotak
  production advisory brain; the preview remains available for explicit tests
  and research.
- Verification: `269 passed`; dashboard production build passed.
- Tested-phase backup:
  `backups/trading_agent_backup_20260613_105700.zip` (exclusions verified).
- UI parity increment: both markets now use Overview, Brain, Positions, Market
  Data, and Performance navigation labels. Agent rows show role and evidence
  family, and non-directional context no longer receives bullish/bearish UI
  coloring.
- Kotak Brain now keeps Decision Brief and Collaboration in one compact summary
  row, shows the agent table at full width, and hides Missing Data when no
  actionable gaps exist.
- Latest tested-phase backup:
  `backups/trading_agent_backup_20260613_110838.zip` (exclusions verified).

## June 10 Live Market Validation

- Completed the deterministic MA trend pullback paper strategy for Kotak
  indices, Delta BTC/ETH, and NIFTY 50 cash shares below INR 1,000. It uses EMA
  9/21/44 alignment, MACD crossover, RSI recovery/reversal, and EMA44 re-entry.
  Advisory agents remain observational and cannot gate it.
- EMA44 re-entry can add one same-direction tranche to the existing symbol
  position. Quantity and entry price are merged using a weighted average while
  retaining one open position and the fixed INR 1,000/2,000 exit thresholds.
- Market sizing is active: Delta uses quantity 1 per entry; NIFTY 50 cash
  entries are capped at INR 10,000 each; BANKNIFTY MA signals sell one OTM
  option lot of 30 shares and average only into the same contract.
- Paper risk is fixed at INR 1,000 stop and INR 2,000 target, with one open
  position per symbol. Live order placement remains disabled.
- Live Kotak validation processed NIFTY, BANKNIFTY, and FINNIFTY through the
  new strategy. Current entries were correctly rejected while indicators warm
  or entry conditions remain unaligned.
- The live NIFTY 50 universe resolved and processed 16 NSE EQ shares below INR
  1,000 without quote errors. Its continuous isolated paper worker is active.
- Indian, NIFTY 50 equity, and Delta paper workers are active. Full regression:
  `267 passed`; dashboard production build passed.
- Validated authenticated live Kotak WebSocket operation with simulation
  disabled and live BANKNIFTY ticks, futures volume/OI, option chain, calculated
  IV/Greeks, and best-level option depth.
- Corrected constituent token resolution to prefer NSE `-EQ` instruments over
  illiquid `-BL` series and reuse cached EQ tokens before broker search.
- Live BANKNIFTY breadth reached `14/14` constituents with no missing symbols.
- Synchronized quality gate passed healthy with fresh BANKNIFTY ticks, `70`
  persisted depth rows, and `100%` breadth coverage.
- All `26` Kotak advisory agents executed. The bullish paper candidate was
  correctly rejected by the existing session-loss risk lock
  (`realized_pnl=-1132.40`, limit `1000`); live order placement remained
  disabled.
- Added paper-only defined-risk directional options: bullish setups can create
  bull-put spreads and bearish setups can create bear-call spreads when the
  warmed advisory brain, breadth, live chain, premiums, and risk posture pass.
- Refreshed stale BANKNIFTY chain discovery around the live spot and validated
  an accepted `55500/55600` bear-call spread. Kotak option-token resolution now
  marks both legs correctly; duplicate entry was blocked by the position limit.
- Full regression: `261 passed`; dashboard production build passed.
- Tested-phase backup:
  `backups/trading_agent_backup_20260610_135836.zip`.

## June 8 Kotak Workflow Hardening

- Added `python tools\kotak_session_ctl.py paper-once` as a guarded
  live-paper control path. It checks live Kotak readiness, requires the
  BANKNIFTY chain, writes only paper journal/positions, can refresh the React
  dashboard, and keeps broker order placement disabled.
- Kotak CLI now prints service error JSON bodies, so login/readiness/rehearsal
  failures show actionable messages instead of hiding the response.
- Fixed advisory meta-strategy market classification: abstained crypto signals
  no longer cause BANKNIFTY/NSE decisions to be labeled as crypto setups.
- Verified live Kotak paper path after the fix. BANKNIFTY remained correctly
  classified as `index_bearish_setup_watch`; the setup was safely rejected
  with zero live orders and zero open paper positions.
- Restarted the background BANKNIFTY paper worker so it uses the corrected
  advisory logic.
- Focused verification: `50 passed` across Kotak service and advisory-brain
  tests, plus `git diff --check`.
- Tested-phase backup:
  `backups/trading_agent_backup_20260608_112845.zip`.
- Added a strict paper-only Kotak advisory decision bridge. Advanced warmed
  agents can now create a futures paper candidate only when meta-strategy,
  technical trend, market regime, collaboration, confidence, and risk posture
  all align. It still uses the existing paper execution, risk gate, position
  limits, and live-order-disabled boundary.
- Continuous Kotak paper runs now persist and re-prime live tick warmup from
  `data/nse_live_ticks.jsonl`, reducing warmup loss after restarts.
- Restarted the background BANKNIFTY paper worker with the bridge-enabled code.
- Focused verification after the bridge: `53 passed` across Kotak bridge,
  advisory-brain, paper-runner, and session-service tests, plus syntax and
  whitespace checks.
- Tested-phase backup:
  `backups/trading_agent_backup_20260608_131153.zip`.
- Dashboard rehearsal controls now disable `Start Rehearsal` while simulation
  is already active and tell the user to clear rehearsal before returning to
  live-paper mode.
- Cleared active rehearsal mode, restored live BANKNIFTY option-chain
  discovery, and confirmed Kotak readiness returned to live mode.
- Kotak advisory bridge opened one paper-only BANKNIFTY futures momentum short
  from `paper-000155`; live order placement stayed disabled. The open paper
  position was marked profitable during validation and held by exit rules.
- Tested-phase backup:
  `backups/trading_agent_backup_20260608_135626.zip`.
- NSE/Kotak Agents tab now shows latest decision-agent consensus separately
  from replay performance, so current Kotak advisory agents are visible even
  before they have scored historical performance.
- Tested-phase backup:
  `backups/trading_agent_backup_20260608_140109.zip`.
- Fixed the blank dashboard caused by the latest Kotak decision-agent panel
  calling an undefined tone helper; dashboard production build now passes.
- Focused decision-agent UI test passed, the local dashboard returned HTTP
  `200`, and the tested-phase backup is
  `backups/trading_agent_backup_20260608_163556.zip`.
- Added advisory-only self-calculated option IV using bounded Black-76
  inversion. Valid bid/ask midpoints are preferred, LTP is the fallback, and
  arbitrage-invalid premiums are rejected. Calculated IV now feeds existing
  IV averages/skew, ATM Greeks, gamma-OI proxies, and volatility history.
- Full regression: `238 passed`; dashboard production build passed.
- Tested-phase backup:
  `backups/trading_agent_backup_20260608_164345.zip`.
- Kotak index snapshots now use subscribed near-month futures cumulative volume
  and OI when cash-index volume is zero, with explicit
  `volume_source=near_month_future`.
- Live paper validation observed BANKNIFTY futures volume `826,620`, calculated
  ATM IV/Greeks, one open paper position, MTM `132.45`, an exit-rule `HOLD`,
  and disabled live-order placement. Calculated IV is no longer reported
  missing by the advisory brain; India VIX remains missing.
- Delta public trades now use a bounded 300-second aggressive buy/sell window
  instead of process-lifetime accumulation. The restarted live service exposes
  the window for BTCUSD and ETHUSD.
- Regression coverage passed in isolated groups: `21` Delta tests and `218`
  remaining tests (`239` total). Dashboard production build passed.
- Tested-phase backup:
  `backups/trading_agent_backup_20260608_172409.zip`.
- Indian candles now retain derivative-expiry metadata. Completed-session
  volume profiles are partitioned by expiry and report
  `expiry_transition_reset` instead of comparing value migration across
  contract rollover.
- Full regression: `241 passed`; dashboard production build passed.
- Tested-phase backup:
  `backups/trading_agent_backup_20260608_173944.zip`.
- Added a normalized constituent/sector breadth engine with JSONL persistence.
  It calculates advance/decline, participation above VWAP/open/EMA20, weighted
  breadth score, index contribution, and leading/lagging sectors. The sector
  rotation agent consumes this as advisory-only context.
- Added normalized macro and sentiment event-feed contracts with JSONL
  persistence. Intermarket and sentiment agents consume preprocessed event
  context instead of scraping or querying live headlines.
- Added durable NSE/Kotak depth-history recording for underlying and option
  best-level bid/ask snapshots, plus default `data/nse_depth_history.jsonl`
  wiring in Kotak paper runners and the read-only capture CLI.
- Added official NIFTY/BANKNIFTY constituent refresh and a read-only Kotak
  breadth collector with token resolution, subscriptions, missing-symbol
  reporting, explicit coverage, JSONL persistence, and paper-pipeline
  hydration. After-hours BANKNIFTY capture reached `13/14` constituents.
- Added capture-quality reporting for tick freshness, depth freshness, breadth
  freshness, and breadth coverage.
- Full regression: `250 passed`; dashboard production build passed.
- Backup creation now excludes the entire generated `data/` tree in addition
  to secrets, dependencies, builds, caches, and nested backups.
- Tested-phase backup:
  `backups/trading_agent_backup_20260610_104134.zip`.
- Focused depth capture could not start immediately because the live Kotak
  stream was stale after market hours; implementation and tests are ready for
  the next live session.
- Full regression: `246 passed`; dashboard production build passed.
- Tested-phase backup:
  `backups/trading_agent_backup_20260608_202228.zip`.

## June 7 Official NSE History Verification

- Added a five-session official NSE India VIX CSV fixture with source URL,
  retrieval date, market-date range, and SHA-256 provenance.
- Added equivalent official NIFTY 50 and NIFTY BANK fixtures and direct,
  idempotent CLI hydration into the application candle store.
- Verified the BSE cash-market UDiFF adapter against the official June 5, 2026
  file: `4,823` rows parsed. Added a provenance fixture and cash-candle export.
- Added and live-tested non-blocking startup acquisition for the latest BSE
  cash UDiFF report with validation, checksums, and an idempotent manifest.
- BSE startup refresh now normalizes cash rows into a dedicated EOD candle
  store, isolated from NSE live feature hydration.
- Added cache-first startup refresh for official NIFTY 50, NIFTY BANK, and
  India VIX history. NIFTY/BANKNIFTY hydrate live CPR history; India VIX stays
  historical-only until a trustworthy real-time source exists.
- Verified official CSV import, daily-candle adaptation, idempotent historical
  backfill, and feature-engine hydration including prior-session CPR.
- Full regression: `231 passed`.
- Tested-phase backup:
  `backups/trading_agent_backup_20260608_111457.zip`.

## June 6 Recovery

- Restored the June 2 project checkpoint from
  `C:\Users\Vicky\Desktop\Vicky\Agents\backup\Trading Agent.zip`.
- Preserved the current `local_secrets.json`; credentials were not extracted
  from or written into any recovery archive.
- Reconstructed post-checkpoint crypto work: bounded mark trend/volatility,
  durable mark candles, candle-backed agents, top-15 depth, public trade flow,
  REST L2 fallback, and funding/OI history percentiles.
- Crypto advisory output now contains 18 signals per symbol including
  collaboration consensus, meta-strategy selection, transparent advisory
  risk/capital posture, confidence, and memory.
- Crypto paper scaling allows up to 10 independent entries per symbol and 20
  overall, with default projected open risk capped at `1000`.
- Crypto Positions now shows symbol/side exposure with entry count,
  quantity-weighted average entry, total quantity, latest price, combined MTM,
  and planned risk while preserving individual entry and exit details.
- Verified `169` Python tests and the dashboard production build.

## June 6 Live Crypto Validation

- Delta public WebSocket connected with live BTCUSD and ETHUSD data.
- Captured 28 new intelligence observations, rebuilt 122 durable candles, and
  refreshed 5,756 public funding/OI history rows.
- Validated all 14 advisory signals with live mark, funding/OI history,
  top-15 REST depth, public trade flow, and short-term memory.
- Applied the existing ETHUSD paper target exit at `+102.20` unrealized PnL;
  cumulative realized paper PnL became `+51.40`.
- Opened new paper-only BTCUSD and ETHUSD short positions. No broker order API
  was called.
- Live validation found and fixed a candle continuity defect: multi-day gaps
  can no longer be interpreted as a continuous 12-candle trend window.
- Verification now passes `170` Python tests and the dashboard production
  build.
- Added and repeatedly validated `run_project.bat`. It safely replaces only
  this project's managed processes, clears stale runner state, and starts the
  Kotak service, Delta stream, four crypto workers, paper runner, and dashboard.
- Crypto UI now removes the rejected recent-decisions table and shows only the
  latest accepted paper decision with strategy, entry legs/prices, confidence,
  execution mode, detailed reasons, journal ID, and agent consensus.

## June 7 Weekend Validation

- NSE warmed replay remains deterministic and promotion-ready for NIFTY,
  BANKNIFTY, and FINNIFTY with 183 candles each.
- Delta public capture is live: intelligence observations advanced, 226
  durable mark candles are available, and funding/OI history remains at 5,756
  rows.
- Delta advisory performance contains 24,238 ledger rows and 7,692 scored
  rows at the twelve-observation horizon.
- Delta historical acquisition now supports bounded resumable REST chunks,
  immutable raw payloads, checksums, gap counts, normalized deduplication, and
  a source manifest. The first BTCUSD/ETHUSD one-minute dataset imported 2,880
  candles with zero conflicts or rejects.
- Kotak live rehearsal is deferred because Sunday, June 7, 2026 is an NSE
  market holiday; runtime authentication was intentionally not requested.
- June 8 Kotak live-paper path authenticated successfully, cleared stale
  simulation mode, discovered live BANKNIFTY option chain/depth, passed live
  readiness, and ran paper-only decision workflow. Current setup was correctly
  rejected with no executable paper legs.
- Verification passes `216` Python tests, the dashboard production build, and
  the complete launcher with non-blocking cached research refresh.

## Approved Unified Dashboard Plan

- Use one fixed-height React dashboard window with no document-level scrolling.
- Keep primary market tabs: `Kotak / NSE` and `Crypto / Delta`.
- Give both markets synchronized information tabs while keeping authentication
  contextual and starting paper workers automatically.
- Keep a compact persistent summary bar for connection state, paper mode, PnL,
  risk, positions, and refresh time.
- Use matching cards, badges, tables, drawers, spacing, and status colors while
  keeping Indian and crypto data/runtime boundaries isolated.
- Put overflow inside individual panels; open long details in drawers instead
  of expanding the page.
- Implement the shared shell and overview first, then migrate detailed panels
  without changing trading behavior.

### Implemented

- Shared navigation is active for both Kotak/NSE and Crypto/Delta.
- Both modules use matching `Overview`, `Positions`, `Agents`, and
  `Market Data` placement and visual behavior.
- Desktop uses a fixed viewport shell, persistent compact summary bar, compact
  metrics, and panel-level overflow instead of document scrolling.
- Mobile retains normal page scrolling and stacks the same information safely.
- NSE positions/exits, agent performance/journal, and Kotak market
  data/artifacts are separated into their relevant tabs.
- Crypto risk/accepted decision, positions/exits, agent intelligence/performance,
  and public market data are separated into matching tabs.
- Dashboard production build and all `170` Python tests pass.
- Visual refinement completed: duplicated NSE overview metrics were removed,
  market/service states use consistent chips, cards and key-value rows are
  denser, tables use sticky compact headers with row highlighting, and spacing
  now prioritizes positions, risk, decisions, and agent evidence.
- Remaining tab-level vertical scrolling was removed on desktop: each active
  tab is now a bounded viewport grid, related panels sit side-by-side, and only
  individual table/detail bodies scroll when their data exceeds the panel.
- Internal desktop scrolling is now removed as well. Shared tables, open
  positions, key-value details, and report artifacts use fixed-size pagination;
  summaries and tabs no longer overflow horizontally, and drawers remain
  viewport-bound.
- Agent evidence now uses human-readable semantic cards: green for positive or
  stronger measured performance, red for negative or weak evidence, amber for
  mixed/caution states, and gray for missing or abstained inputs.
- Agent cards, accepted decisions, Kotak indices, and crypto quotes open
  paginated detail modals without adding page or panel scroll.
- Kotak and crypto Overview tabs no longer duplicate Market Data content.
- Delta dashboard now exposes a dedicated latest accepted decision so it
  remains visible after later rejected decisions leave the recent-row window.
- Verification now passes `193` Python tests and the dashboard build.

## Documentation Map

- `PROJECT_STATUS.md`: core working status, blockers, and next steps.
- `architecture.md`: stable architecture, contracts, and governance only.
- `README.md`: setup and operational commands.
- `TOKEN_OPTIMIZATION.md`: Codex working protocol.

## Current Safety Boundary

- Indian-market and crypto flows remain isolated.
- Current validation is paper-only.
- Live broker order placement is intentionally not implemented yet.
- Kotak static-IP requirements matter when live order placement is added.
- Timestamped phase backups exclude `local_secrets.json`, generated caches,
  prior backups, and active paper state.

## Completed

### Documentation

- Active documentation is consolidated into `PROJECT_STATUS.md`,
  `architecture.md`, `README.md`, `SIGNAL_ENGINE_REFACTOR_PLAN.md`,
  `SEMANTIC_PROJECT_INDEX.md`, and `TOKEN_OPTIMIZATION.md`.
- Superseded June 17 strategy, tactical, roadmap, checklist, UI, and analysis
  Markdown is archived under `docs/archive/2026-06-17-strategy-dump/`.
- Durable decisions from the archived plans were retained in the canonical
  architecture and status files.

### Indian Market Data

- Kotak runtime login with mobile number, UCC, token, MPIN, and runtime-only TOTP.
- Local authenticated Kotak session service and readiness checks.
- Live `NIFTY`, `BANKNIFTY`, and `FINNIFTY` quote ingestion.
- Kotak index-token scrip-channel fallback after `isIndex=True` produced no updates.
- Stop-aware Kotak WebSocket reconnect and resubscription loop.
- BANKNIFTY nearest-expiry option-chain discovery.
- ATM-adjacent call and put subscriptions plus nearest future subscription.
- Best-level option depth normalization.
- Stale-feed rejection for live cached quotes older than 30 seconds.
- Normalized tick, candle, option-chain, and advisory JSONL stores.
- NSE session calendar and checked-in 2026 F&O holiday file.
- Paper-only live capture, capture report, and technical replay CLIs.

### Feature Engineering

- VWAP distance, range, momentum, CPR, EMA(12), EMA(26), RSI(14), MACD(12,26,9),
  ATR(14), and SuperTrend(10,3).
- PCR, OI and volume deltas, IV averages, IV skew, nearest-strike Greeks, and
  explicitly labeled gamma-OI proxies when source fields are available.
- Rolling realized volatility and IV percentile.
- Best-level spread, depth imbalance, and strongest option bid/ask liquidity zones.
- Candle-backed volume profile with configurable buckets, POC/HVN, LVN, value
  area, and latest-price location.
- Completed-session volume-profile retention keeps the latest 20 completed
  sessions, excludes the current partial session, resets at calendar-session
  boundaries, and reports advisory-only POC value migration.

### MVP Agent Brain

- Trend, Options Flow, Volatility, and Risk agents.
- Consensus Engine, Confidence Engine, and Risk Gate.
- Advisory-only MVP brain preview wired into live capture observations.
- Preview reports component biases, candidate strategy, confidence, position
  size, risk rejection reasons, and missing warm-up or IV inputs.
- Preview cannot create paper positions or place orders.
- Advisory-only technical-trend agent reports warmed EMA, RSI, MACD, and
  SuperTrend alignment without influencing decisions.
- Advisory-only volatility-regime agent reports realized-volatility and
  IV-percentile evidence while labeling missing live IV or India VIX inputs.
- Advisory-only market-regime agent classifies warmed bullish, bearish,
  range-or-transition, or mixed evidence from EMA, RSI, MACD, SuperTrend, and
  realized volatility without influencing decisions.
- Advisory-only support/resistance agent reports price above, below, or inside
  the prior-session CPR band when prior-session context exists.
- Live capture restores feature warm-up history from durable normalized ticks
  after collector restarts. Older JSONL tick rows remain readable.
- Bounded short-term advisory memory keeps the latest 20 opinion sets per
  symbol and reports stable, mixed, or shifting evidence without influencing
  decisions.
- Collector startup hydrates short-term advisory memory from persisted
  observation rows so restart recovery preserves recent evidence context.
- Read-only advisory report CLI shows the latest per-symbol agent opinions,
  confidence, data status, missing inputs, and influence flag.
- Replay-backed advisory performance ledger stores all signals separately,
  scores matured directional opinions against a configurable candle horizon,
  and summarizes descriptive accuracy by agent, symbol, and regime.
- Shared advisory collaboration bus reports directional agreement,
  contradictions, abstentions, and evidence coverage for both NSE and crypto.
  It remains descriptive and cannot affect confidence, sizing, approval,
  paper positions, or execution.
- Replay-backed agent accuracy now supplies bounded advisory reliability
  weights after at least 20 scored observations. Delta refreshes weights from
  its live ledger, and NSE capture loads its ledger at startup. Weighted
  consensus remains descriptive and cannot influence a trade.
- Advisory-only meta-strategy selection maps consensus and market regime to
  market-specific momentum, breakout, or setup watchlists. Contradictions,
  regime conflicts, and insufficient consensus explicitly select no trade.
  This output cannot create or modify paper positions.
- Transparent advisory confidence reports weighted agreement, evidence
  completeness, and regime-fit components. It is explicitly separate from
  paper-trade confidence and cannot influence recommendations or execution.
- Advisory risk-and-capital assessment mirrors existing Indian range/VIX and
  crypto funding/spread limits. It reports blocked, reduced, or standard
  posture with a descriptive allocation cap; missing inputs reduce posture.
  It cannot change actual paper or live capital.
- Realized paper PnL attribution now joins closed positions to opening journal
  decisions. Strategy totals reconcile exactly; agent and opinion totals are
  explicitly labeled overlapping participation attribution. NSE and crypto
  dashboard Positions tabs expose the report in a paginated modal.
- Future paper journal rows now retain the full non-influencing advisory
  opinion snapshot after all strategy and risk gates finish. This enables
  richer agent attribution without changing approval, confidence, sizing, or
  execution. Historical trades retain only the consensus originally stored.
- The read-only paper learning loop reports expectancy, profit factor, maximum
  drawdown, maximum consecutive losses, and regime performance. Promotion or
  demotion recommendations require at least 20 closed trades and cannot alter
  agent weights, decisions, capital, or execution.
- Bounded session memory reports active assumptions from open positions and
  recent validated, invalidated, or inconclusive assumptions from closed
  paper trades. It retains at most 20 recent records per outcome and cannot
  influence decisions.
- Deterministic historical setup memory groups closed trades by strategy,
  direction, and regime. Exact-match analogs require five closed matches;
  current outputs remain descriptive and cannot influence decisions.
- Indian Quant Factor advisory uses an equal-weight vote across momentum,
  VWAP distance, warmed RSI, and PCR. Missing inputs remain explicit, no fitted
  model is claimed, and replay performance can score directional outputs.
- Indian Candlestick Psychology advisory classifies the current normalized
  OHLC candle as strong-body, wick rejection, or indecision. It explicitly
  avoids claiming a multi-candle chart pattern and remains replay-scoreable.
- Duplicate-safe bounded price history now exposes prior range boundaries and
  confirmed five-observation swing fractals. Indian Chart Pattern and Fractal
  Pattern advisories consume these contracts without claiming fitted forecasts.
- Indian Liquidity Hunt advisory requires a prior-range penetration followed
  by a close back inside. It explicitly avoids labeling this evidence as
  market manipulation and remains advisory-only.
- Delta public `system_status` is now captured from the official public
  WebSocket and exposed through health, quote, feature, and intelligence
  contracts. A crypto Exchange Health advisory reports operational, degraded,
  fallback, or maintenance state without influencing paper execution.
- NSE dashboard exposes saved advisory-agent rankings without allowing those
  rankings to influence decisions.
- Isolated five-minute analytics refresher regenerates the saved replay-backed
  ledger without adding work to the trading loop.
- Source-neutral historical candle CSV importer validates rows, deduplicates
  idempotently, preserves conflicting existing captures, and reports rejects.
- Imported candle history can optionally prime live capture and paper-decision
  features, unlocking prior-session CPR when a backfill source is available.
- Paper-decision CLI accepts read-only feature and advisory history files so a
  live rehearsal can consume warmed capture evidence without mutating durable
  collector files.
- Continuous Kotak-backed NSE paper runner keeps one warmed pipeline alive
  across iterations and applies MTM, paper exits, position limits, and the
  session-risk gate without enabling broker order placement.
- Daily and continuous NSE paper CLIs accept read-only feature and advisory
  history files.
- Continuous NSE paper runner can refresh the React NSE dashboard data after
  each iteration.

### Crypto Paper Track

- Separate Delta Exchange BTC/ETH public market-data architecture.
- Public REST and WebSocket ingestion for `BTCUSD` and `ETHUSD`.
- Public historical candle downloader with isolated raw chunks, manifests,
  quality counts, explicit missing-field fallbacks, and resumable imports.
- Stop-aware Delta WebSocket reconnect loop.
- Separate crypto paper runner and crypto dashboard tab.
- Crypto paper positions, exits, PnL, and session-risk stop behavior.
- Isolated advisory-only crypto brain reports market context, funding, basis,
  OI/turnover, top-of-book imbalance, session regime, BTC/ETH return
  correlation, and short-term memory without changing paper decisions.
- Read-only Delta intelligence capture persists BTC/ETH observations
  independently from paper state.
- Crypto advisory performance ledger scores matured directional opinions
  against later captured observations and exposes descriptive dashboard
  rankings without influencing decisions.

### Validation Completed On June 2, 2026

- Serial regression suite: `159 passed`.
- Clean bounded Kotak paper-only capture: `42` fresh index snapshots, zero errors.
- Completed 60-second candles recorded for all three indices.
- BANKNIFTY five-strike chain for `30Jun2026` recorded with best-level depth.
- Clean replay: deterministic output, zero duplicate buckets, no mixed intervals.
- Kotak readiness verified as `live`.
- Delta stream verified with cached `BTCUSD` and `ETHUSD`.
- Delta runner verified active in `paper_only` mode.
- Live Delta intelligence verified with `8` advisory signals per symbol,
  bounded BTC/ETH correlation, and advancing captured observations.
- Live crypto performance refresher verified with at least `1,680` ledger rows
  and `454` matured directional evaluations at a twelve-observation horizon.
- Delta public funding channel verified live for both `BTCUSD` and `ETHUSD`;
  funding history and percentile context remain pending.
- Kotak reconnect race fixed: reconnect now starts one SDK WebSocket thread,
  waits for the SDK feed channel `cn` acknowledgement, then replays remaining
  subscriptions.
- Live BANKNIFTY MVP brain preview verified as non-executing. It returned
  `watchlist_only:watchlist`, confidence `66.50`, and reported missing
  technical warm-up, live IV, and India VIX inputs.
- Live short-term advisory memory verified after collector rotation: `14`
  advisory signals, hydrated technical history capped at `200`, stable recent
  evidence reported at `100%`, and no collector stderr.
- First-row restart recovery verified: persisted memory produced an immediate
  `100%` stable comparison after collector rotation.
- Warmed candle replay promotion gate passed for `NIFTY`, `BANKNIFTY`, and
  `FINNIFTY`: `36` completed candles each, deterministic output, all technical
  indicators warmed, zero duplicate buckets, and no mixed intervals.
- Hydrated live BANKNIFTY rehearsal verified with journal and positions
  disabled: warmed technical advisory evidence appeared immediately, persisted
  short-term memory resumed, the setup remained `watchlist_only`, and no
  journal row, position, or order was created.
- Pytest excludes generated `test_run_*` session-report directories so retained
  UTF-16 operational reports cannot break regression collection.
- Continuous NSE runner live rehearsal passed for warmed BANKNIFTY with journal
  and positions disabled: one iteration, zero errors, zero durable changes,
  and zero orders.
- Durable NSE paper loop started against clean dated state files with automatic
  dashboard refresh. Background verification completed with zero stderr,
  twelve legitimate live rejections, zero open positions, and zero orders.
- Legacy mock-era NSE default state quarantined under
  `data/quarantine/nse_legacy_mock_20260602_1542`. Continuous NSE runner
  defaults now use NSE-specific state files.
- Rotated live NSE capture verified `15` advisory signals for each index. The
  market-regime agent reported complete `range_or_transition_regime` evidence
  and `influenced_decision=false`.
- Rotated live NSE capture verified `16` advisory signals for each index after
  adding CPR support/resistance. It safely abstained because same-day capture
  does not yet include a prior NSE session.
- Generated `data/nse_agent_performance_20260602.jsonl` from live persisted
  capture: `50,442` ledger rows and `3,231` matured directional evaluations at
  a five-candle horizon. Dashboard ranking visibility is active.

## In Progress

- Hidden NSE paper-only collector is accumulating durable live candles in
  `data/phase3_live_20260602_*`.
- Hidden durable NSE paper runner is active against
  `data/nse_live_paper_20260602_journal.jsonl` and
  `data/nse_live_paper_20260602_positions.json`.
- Hidden read-only NSE performance refresher updates
  `data/nse_agent_performance_20260602.jsonl` every five minutes.
- Hidden read-only Delta intelligence recorder updates
  `data/delta_intelligence_observations.jsonl` every five seconds.
- Hidden read-only Delta performance refresher updates
  `data/delta_agent_performance.jsonl` every thirty seconds.
- NSE dashboard feed refreshes after each durable paper iteration.
- Legacy mock-era default NSE state is preserved under
  `data/quarantine/nse_legacy_mock_20260602_1542`.

## Pending

### Market Data And Features

- Validate self-calculated live IV quality against liquid Kotak option quotes
  and add durable IV history/surface quality metrics.
- Decide whether deeper multi-level option depth is required.
- Historical acquisition, dataset versioning, leakage prevention, chronological
  splitting, and promotion governance are defined in `architecture.md`.
- Initial Indian historical source is selected: manual official NSE index,
  equity-report, and F&O contract-wise files plus BSE historical/Bhav Copy.
- Manual source registration now preserves immutable raw files and records
  exchange, dataset, source URL, market dates, retrieval time, and SHA-256;
  exact duplicates are idempotent and same-name conflicts are blocked.
- Project startup now refreshes official NSE CM and F&O UDiFF Bhav Copy
  archives for the latest completed session, validates ZIP integrity, reuses
  existing files, records provenance, and continues startup on download errors.
- Live validation downloaded both June 5, 2026 archives successfully.
- A bounded 250-session NSE bootstrap covers June 2, 2025 through June 5, 2026.
  Six official no-file dates were skipped and reported.
- Streaming UDiFF normalization produced the one-year datasets without holding
  millions of derivative rows in memory. Generated derivative history is about
  4.1 GB and remains excluded from backups.
  Unchanged archives use a normalization cache during application startup.
- Leakage-safe five-session labels produced 557,238 rows: 377,433 train,
  89,705 validation, and 90,100 untouched test rows, using a `0.10%` cost
  threshold.
- Read-only majority and momentum baselines are recorded. The first transparent
  linear model now scores 62.56% validation and 43.87% test accuracy, below its
  required baselines, so it remains `research_only` with no decision or
  execution influence.
- Bounded expanding walk-forward evaluation scored 433,594 unseen rows across
  ten folds. Model accuracy was 52.82%, above momentum at 48.42% but below the
  53.26% majority baseline; the promotion gate remains closed.
- NSE Agents now shows saved research-model status and fold-drift health.
- Historical first-brain scenario replay evaluated 747 EOD proxy contexts:
  111 approved, 636 rejected, 110 directional calls, 44.55% directional
  accuracy, and 14.73% directional coverage. It remains research-only in the
  NSE Agents tab with its EOD fidelity warning.
- Live Indian feature construction now attaches the latest prior-session EOD
  index context. A new advisory-only agent reports five-session return, PCR,
  aggregate OI balance change, and historical regime without influencing the
  paper recommendation.
- Startup research refresh is fingerprint-cached and only rebuilds datasets
  and evaluations when new NSE archives arrive.
- Obtain one representative file of each selected report type so schema
  adapters and quality tests can be implemented against actual exchange files.
- Add automated NSE holiday refresh workflow.
- Add trade-level or deeper order-book data before absorption and cumulative
  delta claims.
- Add event history and validated IV history before IV-crush probability.

### Agent Brain

- Keep feature influence advisory-only until replay evidence passes.
- Add advanced agents incrementally after the first brain is validated.
- Improve the EOD research model only with longer history, corporate-action
  adjustments, stable constituent membership, and stronger out-of-sample
  evidence; the current model failed promotion.
- Official index/India VIX CSV import and explicit-factor corporate-action
  adjustment contracts are implemented. Actual adjustment requires reviewed
  exchange CSVs and action factors.

### Paper Trading

- Observe a natural live-paper exit; deterministic entry, exit, realized PnL,
  journal, dashboard, and session-risk paths are already covered.
- Continue isolated Delta paper testing.
- Continue crypto promotion validation; funding/OI history, top-15 depth,
  bounded trade flow, cross-venue long/short ratio, and liquidation context are
  implemented as advisory-only inputs.
- Add durable multi-level order-book history and stronger cross-venue quality
  controls before promoting crypto advisory signals.

### Future Live Execution

- Add live broker order placement only after paper validation.
- Validate Kotak static IP for order APIs.
- Add human approval before order submission.
- Add reconciliation and multi-leg option-order handling.

## Strategy Builder Revamp Progress - 2026-06-28

- Added v2 strategy-builder schema migration/validation, v1/v2 store
  coexistence, and a canvas compiler layer while keeping live execution locked.
- Normalized rule evidence envelopes for feature and candle previews, including
  candle/source/warmup metadata for explainable decisions.
- Extracted Strategy Builder dashboard API and utility helpers into focused
  modules with regression tests.
- Added a responsive visual canvas overview for market filters, entry
  conditions, entry planning, risk sizing, exit management, and safety gates.
- Extracted the Strategy Builder workbench, trend condition editor, and
  validation/deployment panel into focused frontend components so `main.jsx`
  retains orchestration state instead of dense authoring UI markup.
- Extracted exit strategy, entry execution, and risk-limit editors into a
  focused execution editor component while preserving the existing profile and
  builder mutation path.
- Added staged condition-group editing for market filters, entry conditions,
  and avoid conditions. The legacy `trend` group still syncs back to strategy
  profiles, while additional groups persist in the Strategy Builder definition.
- Added group-specific market-condition templates for spread, stale data,
  depth, funding, trade-flow, and liquidation rules; Delta preview evidence now
  resolves these recursively from cached live intelligence.
- Added a read-only Strategy Builder SSE preview stream at
  `/strategy-builder/events` and wired the dashboard to consume preview events
  while preserving manual preview as fallback.
- Added streamed-preview visual feedback: the canvas now shows live preview
  status and condition-group nodes show pass/block state from preview results.
- Added group-level evidence drill-downs under the Strategy Builder preview,
  showing per-group score, pass/block state, and rule reasons.
- Added promotion-readiness summaries for backtest, out-of-sample,
  walk-forward, promotion gate, testnet, and operator approval.
- Made Strategy Builder preview and backtest frame generation understand v2
  staged `groups` directly; v2 migration placeholders are observe-only until
  the user adds real filter/avoid rules.
- Extracted Strategy Builder preview-evidence helper logic into
  `trading_ai/strategy_builder/service.py`, reducing duplicated market-rule
  code inside `delta_stream_service.py`.
- Added a service-backed v2 draft migration action so active v1 strategies can
  be saved as inactive v2 drafts from the dashboard workbench.
- Extracted Strategy Builder HTTP GET/POST/SSE route handling into
  `trading_ai/strategy_builder/http.py`, shrinking the Delta stream request
  handler while preserving endpoint behavior.
- Extracted Strategy Builder manager operations into
  `StrategyBuilderRuntimeService`, leaving `DeltaStreamManager` compatibility
  wrappers for existing callers while moving preview/backtest/library logic out
  of the stream service.
- Added Strategy OS workspace tabs for Library, Builder Canvas, Indicator Lab,
  Backtest Lab, Paper Monitor, Live Guard, and Explainability so the dashboard
  now maps directly to the revamp plan without burying every control in one
  long builder surface.
- Added the planned Strategy Builder feature entry points
  (`StrategyLibrary`, `RuleCanvas`, `RuleInspector`, `PreviewPanel`,
  `BacktestPanel`, `LiveGuardPanel`) plus shared `types.js` UI constants for
  workspace tabs and stage labels.
- Wired the dashboard Strategy Builder surface through the planned feature
  entry-point names for library, canvas, validation/backtest, and preview
  panels while preserving existing component behavior.
- Extracted the Strategy Builder page chrome into
  `StrategyBuilderPage.jsx`, moving the shell/header/statbar/preview strip and
  footer controls out of `main.jsx` while preserving state ownership.
- Added structured Strategy Builder preview explainability for why-entered,
  why-skipped, failed rules, sizing policy, target/stop policy, advisory order
  payload, and risk/live-guard blocks; surfaced the summary in the
  Explainability workspace.
- Added completed-candle SuperTrend evaluation to the Strategy Builder dynamic
  indicator runtime so the registered SuperTrend rule works in backtest and
  candle-based preview paths.
- Added an `hh_ll_structure` price-action indicator for completed-candle
  higher-high/higher-low and lower-low/lower-high structure detection.
- Cleaned visible dashboard mojibake labels in JSX, replacing broken currency,
  separator, icon, close, and pager glyphs with stable ASCII text.
- Added `IndicatorEngine` as the Strategy Builder completed-candle indicator
  runtime wrapper and routed candle preview/backtest frame generation through
  it.
- Added `/strategy-builder/schema` metadata for dynamic Strategy Builder forms,
  including v2 schema version, stages, group/rule operators, rule types,
  timeframes, deployment modes, and indicator definitions.
- Added explicit Pydantic v2 models for Strategy Builder v2 definitions and
  exposed generated JSON Schema through `/strategy-builder/schema`, making the
  dynamic UI/API contract machine-readable instead of metadata-only.
- Updated Strategy Builder schema metadata to publish v2 group stages in the
  actual visual workflow order instead of alphabetical order.
- Added a durable Delta product catalog cache for fetched product metadata
  (product ID, symbol, tick size, contract value, size limits, contract type,
  settlement asset, state) and wired the testnet health tool to persist it.
- Extended Strategy Builder backtest reports with an equity curve and trade
  distribution, then surfaced both in the Backtest Lab validation panel.
- Added first-shipped Strategy Builder templates for Trend Pullback, Breakout
  Retest, Orderbook Scalper, and Avoid Bad Market, available from the Strategy
  Library panel.
- Added a right-side rule inspector beside the condition-group editor, showing
  active group metadata, selected rule source/operator/params/warmup/runtime,
  and latest preview evidence.
- Added Strategy Builder realistic backtest entry fill modes (`next_open`,
  `mid`, `best`, `worst`, and `spread_adjusted`), threaded through the
  runtime service and Backtest Lab UI so stored-candle validation records the
  chosen fill assumption.
- Added a read-only Strategy Builder replay scrubber backed by
  `/strategy-builder/replay`, using completed-candle frames to inspect
  historical frame-by-frame rule decisions and a compact Backtest Lab timeline.
- Added bounded Strategy Builder parameter comparison backed by
  `/strategy-builder/compare`, ranking score-threshold/fill-mode variants in
  the Backtest Lab with trades, net PnL, expectancy, and drawdown.
- Added strategy-scoped paper runner status/start/stop controls backed by
  `/strategy-builder/paper`, `/strategy-builder/paper/start`, and
  `/strategy-builder/paper/stop`; controls remain paper-only and update
  forward-paper tracking for the active strategy.
- Added strategy-scoped testnet readiness status/init controls backed by
  `/strategy-builder/testnet` and `/strategy-builder/testnet/init`; init
  records environment status only and cannot mark lifecycle checks as passed.
- Added testnet lifecycle evidence capture hooks to the Delta execution path:
  order placement, cancellation, partial fills, exchange rejection, network
  failure handling, duplicate prevention, bracket-order submission, restart
  recovery, and account reconciliation now write `TestnetValidationStore`
  evidence when an authenticated testnet store is attached.
- Updated the Strategy Builder testnet readiness card to show pending missing
  or failed lifecycle checks directly in the Backtest/Guard lab.
- Added critical reconciliation alerts and a live-guard heartbeat endpoint
  (`/live-guard/heartbeat`) that automatically engages the kill switch when
  stream health or reconciliation health is unsafe; the Strategy Builder guard
  panel can run the heartbeat manually.
- Aligned the Live Guard backend/UI contract with stable top-level
  `testnet_validated`, `reconciliation_clean`, `production_adapter_attached`,
  and `live_enabled` fields while keeping production execution locked.
- Added a stoppable `DeltaReconciliationLoop` wrapper around account
  reconciliation so authenticated deployments can run reconciliation every
  configured interval while preserving fail-closed report evidence.
- Added a dedicated reduce-only Delta exit intent builder, so strategy exits
  are generated on the opposite side of the open direction and cannot increase
  exposure when sent through the execution adapter.
- Added a FastAPI gateway wrapper module for the revamp route contract,
  including strategy CRUD, preview REST/WebSocket, validation, paper/testnet,
  and live-guard endpoints. `fastapi` and `uvicorn` are now declared project
  dependencies; the current local environment still needs dependencies
  installed before the gateway can run.
- Added the `trading_ai.market_data` package boundary from the revamp
  architecture, covering Delta REST market data, the current India public
  websocket subscription contract, crypto candle-store re-export, and an
  in-memory feature bus for future preview/evaluation convergence.
- Added a FastAPI target SSE preview route
  (`/api/strategies/{strategy_id}/preview/events`) so live Strategy Builder
  preview can use EventSource-style streaming as well as WebSocket.
- Normalized FastAPI strategy create/update payloads so target API clients can
  send either raw strategy definitions or the legacy `{strategy, activate}`
  wrapper without persisting transport flags into the strategy document.
- Added `trading_ai.app_api.server` as the stable application API boundary,
  re-exporting the tested Strategy Builder FastAPI gateway through
  `create_app` while route extraction continues incrementally.
- Added `trading_ai.app_api.routes_strategy`, `routes_market`,
  `routes_backtest`, and `routes_live_guard` route-contract modules, then
  composed the FastAPI route specification from those app API boundaries.
- Added `trading_ai.strategy_engine` as the planned strategy-engine package
  boundary, re-exporting the tested schema v2, compiler, rule engine,
  indicator engine, and evidence modules while the implementation continues to
  live under `strategy_builder`.
- Added the `trading_ai.validation` package boundary from the revamp
  architecture, re-exporting the existing backtester, walk-forward evaluator,
  promotion gate, and validation report store for new code paths.
- Updated v1-to-v2 Strategy Builder migration to scaffold the full visual
  canvas stage set: Market Filters, Entry, Avoid, Risk, Exit, and Safety
  groups. Risk/Exit/Safety defaults remain disabled until explicitly edited.
- Added `SQLiteStrategyDefinitionStore`, a SQLite-backed Strategy Builder
  persistence option with the same API as the JSON store for active selection,
  upsert, clone, archive, and v1/v2 validation.
- Added completed-candle runtime support and registry metadata for advanced
  Strategy Builder indicators: order-block retest, order-block invalidation,
  relative volume, and volume spike. Warmup estimates now cover these signals.
- Added an advanced Strategy Builder visual canvas mode backed by
  `@xyflow/react`, with a directed stage flow, connected nodes, React Flow
  background/controls, simple/advanced toggle, and responsive layout.
- Installed the dashboard dependency set after adding `@xyflow/react`, updating
  `dashboard/package-lock.json`; npm currently reports 2 audit findings
  (1 moderate, 1 high) for a later dependency-security pass.
- Installed Python project dependencies in editable mode for local verification;
  FastAPI `0.138.1` and uvicorn `0.49.0` are available, with runtime route
  registration covered by tests.
- Fixed an obsolete Delta crypto PnL fixture that expected positive short PnL
  after an adverse price move.

Verified:

- `python -m pytest tests\test_strategy_builder_schema.py tests\test_strategy_builder_backtest.py tests\test_dynamic_indicators.py tests\test_decision_evidence.py tests\test_delta_stream_service.py -q`
  passed with 58 tests.
- `npm test` in `dashboard` passed with 17 tests.
- `npm run build` in `dashboard` passed.
- `npm run test:e2e` in `dashboard` passed with 5 Playwright tests.
- `python -m pytest tests\test_strategy_builder_schema.py
  tests\test_delta_stream_service.py -q` passed with 51 focused tests after
  market-condition template/evidence wiring.
- `python -m pytest tests\test_strategy_builder_schema.py
  tests\test_delta_stream_service.py -q` passed with 52 focused tests after
  v2 preview support.
- The same focused backend suite passed with 52 tests after the preview service
  extraction; an initial 180s command timeout was due to slow suite runtime and
  passed on rerun with a longer timeout.
- Dashboard unit/build/e2e checks and the focused backend suite passed after
  adding the v2 draft migration route and workbench action.
- `python -m pytest tests\test_strategy_builder_http.py
  tests\test_delta_stream_service.py -q` passed with 40 tests after Strategy
  Builder HTTP route extraction.
- `python -m pytest tests\test_strategy_builder_schema.py
  tests\test_delta_stream_service.py tests\test_strategy_builder_http.py -q`
  passed with 55 tests after Strategy Builder runtime-service extraction.
- `npm test` in `dashboard` passed with 20 tests and `npm run build` passed
  after adding the Strategy OS workspace tabs and lab/monitor/explainability
  panels.
- `npm test` in `dashboard` passed with 29 tests after adding planned Strategy
  Builder feature entry-point modules and shared UI constants.
- `npm test` in `dashboard` passed with 29 tests after wiring `main.jsx` to
  the planned Strategy Builder feature entry-point modules.
- `npm test` in `dashboard` passed with 29 tests after extracting the
  Strategy Builder page shell into `StrategyBuilderPage.jsx`.
- `python -m pytest tests\test_strategy_builder_schema.py
  tests\test_delta_stream_service.py tests\test_strategy_builder_http.py -q`
  passed with 56 tests; dashboard unit/build checks also passed after adding
  structured preview explainability.
- `python -m pytest tests\test_dynamic_indicators.py
  tests\test_strategy_builder_schema.py -q` passed with 18 tests after adding
  SuperTrend candle evaluation.
- The same focused indicator/schema suite passed with 19 tests after adding
  HH/LL price-action structure.
- `npm test` in `dashboard` passed with 20 tests and `npm run build` passed
  after visible dashboard text cleanup.
- `python -m pytest tests\test_dynamic_indicators.py
  tests\test_strategy_builder_schema.py tests\test_strategy_builder_backtest.py
  -q` passed with 25 tests after introducing the `IndicatorEngine` wrapper.
- `python -m pytest tests\test_strategy_builder_http.py
  tests\test_delta_stream_service.py -q` passed with 41 tests; dashboard unit
  tests passed with 21 tests and `npm run build` passed after adding Strategy
  Builder schema metadata API support.
- `python -m pytest tests\test_strategy_builder_schema.py
  tests\test_delta_stream_service.py::test_delta_strategy_builder_endpoint_contract_is_paper_only
  -q` passed with 20 tests after adding Pydantic v2 schema models and JSON
  Schema metadata.
- `python -m pytest
  tests\test_delta_stream_service.py::test_delta_strategy_builder_endpoint_contract_is_paper_only
  -q` passed with 1 test after pinning v2 group-stage metadata order.
- `python -m pytest tests\test_live_trade_guard.py
  tests\test_delta_execution_adapter_testnet.py -q` passed with 19 tests and
  `python tools\delta_testnet_health.py --help` passed after adding product
  catalog cache support.
- `python -m pytest tests\test_strategy_builder_backtest.py -q` passed with 5
  tests; dashboard unit tests passed with 22 tests and `npm run build` passed
  after adding the Backtest Lab equity curve and trade distribution.
- `npm test` in `dashboard` passed with 24 tests and `npm run build` passed
  after adding Strategy Builder templates.
- `npm test` in `dashboard` passed with 25 tests and `npm run build` passed
  after adding the right-side rule inspector.
- `python -m pytest tests\test_strategy_builder_backtest.py -q` passed with 6
  tests; `npm test` in `dashboard` passed with 25 tests and `npm run build`
  passed after adding realistic fill-mode selection.
- `python -m pytest tests\test_strategy_builder_backtest.py
  tests\test_strategy_builder_http.py -q` passed with 11 tests; `npm test` in
  `dashboard` passed with 25 tests and `npm run build` passed after adding the
  replay scrubber.
- `python -m pytest tests\test_strategy_builder_backtest.py
  tests\test_strategy_builder_http.py -q` passed with 13 tests; `npm test` in
  `dashboard` passed with 25 tests and `npm run build` passed after adding the
  parameter comparison grid.
- `python -m pytest tests\test_strategy_builder_http.py
  tests\test_delta_stream_service.py::test_delta_stream_manager_exposes_paper_only_runner_controls
  -q` passed with 8 tests; `npm test` in `dashboard` passed with 25 tests and
  `npm run build` passed after adding strategy paper-runner controls.
- The same focused backend command passed with 10 tests; `npm test` in
  `dashboard` passed with 25 tests and `npm run build` passed after adding
  strategy testnet readiness controls.
- `python -m pytest tests\test_delta_execution_adapter_testnet.py
  tests\test_delta_testnet_validation.py -q` passed with 15 tests, and
  `python -m pytest tests\test_strategy_builder_http.py
  tests\test_delta_stream_service.py::test_delta_stream_manager_exposes_paper_only_runner_controls
  -q` passed with 10 tests after adding execution-path lifecycle evidence
  capture. `npm test` in `dashboard` passed with 25 tests and `npm run build`
  passed after surfacing pending lifecycle checks.
- `python -m pytest tests\test_delta_execution_adapter_testnet.py
  tests\test_live_trade_guard.py -q` passed with 20 tests, and focused Delta
  live-guard heartbeat tests passed with 2 tests. `npm test` in `dashboard`
  passed with 25 tests and `npm run build` passed after adding the heartbeat
  control.
- `python -m pytest
  tests\test_delta_stream_service.py::test_delta_live_guard_endpoint_remains_unavailable_and_persists_kill_switch
  -q` passed with 1 test, and `npm test` in `dashboard` passed with 27 tests
  after aligning Live Guard backend/UI status fields.
- `python -m pytest tests\test_delta_execution_adapter_testnet.py -q` passed
  with 16 tests after adding the stoppable reconciliation loop controller.
- `python -m pytest tests\test_delta_execution_adapter_testnet.py -q` passed
  with 18 tests after adding reduce-only exit-intent generation and adapter
  payload coverage.
- `python -m pytest tests\test_strategy_builder_fastapi_gateway.py
  tests\test_strategy_builder_http.py -q` passed with 11 tests after adding the
  FastAPI gateway route contract; `python -m pytest
  tests\test_delta_execution_adapter_testnet.py
  tests\test_delta_stream_service.py::test_delta_live_guard_heartbeat_engages_kill_switch_and_alerts
  -q` passed with 14 tests as a safety regression check.
- `python -m pytest tests\test_market_data_boundary.py -q` passed with 4 tests
  after adding the market-data architecture boundary.
- `python -m pytest tests\test_strategy_builder_fastapi_gateway.py -q` passed
  with 7 tests and 1 expected skip after adding the FastAPI SSE preview route.
- `python -m pytest tests\test_strategy_builder_fastapi_gateway.py -q` passed
  with 8 tests and 1 expected skip after normalizing FastAPI strategy
  create/update payloads.
- `python -m pytest tests\test_strategy_builder_fastapi_gateway.py -q` passed
  with 5 tests and 1 expected skip after adding the `app_api.server` wrapper.
- `python -m pytest tests\test_strategy_builder_fastapi_gateway.py -q` passed
  with 9 tests and 1 expected skip after splitting FastAPI route contracts
  across app API route modules.
- `python -m pytest tests\test_strategy_builder_schema.py -q` passed with 17
  tests after adding SQLite Strategy Builder persistence; the FastAPI gateway
  focused suite still passed with 11 tests.
- `python -m pytest tests\test_strategy_builder_schema.py -q` passed with 18
  tests after adding the `strategy_engine` compatibility boundary.
- `python -m pytest tests\test_validation_boundary.py -q` passed with 1 test
  after adding the `trading_ai.validation` compatibility boundary.
- `python -m pytest tests\test_strategy_builder_schema.py -q` passed with 18
  tests after adding default v2 Risk, Exit, and Safety canvas groups to
  migration.
- `python -m pytest tests\test_dynamic_indicators.py
  tests\test_strategy_builder_schema.py -q` passed with 23 tests, and
  `python -m pytest tests\test_strategy_builder_backtest.py -q` passed with 8
  tests after adding order-block and volume-spike runtime support.
- `npm test` in `dashboard` passed with 25 tests and `npm run build` passed
  after adding the advanced visual canvas mode and simple-mode toggle.
- After `npm install` updated the dashboard lockfile and installed
  `@xyflow/react`, `npm test` in `dashboard` passed with 25 tests and
  `npm run build` passed again.
- `python -m pytest tests\test_strategy_builder_fastapi_gateway.py -q` passed
  with 2 tests and 1 expected skip after installing FastAPI/uvicorn locally;
  direct version check reported FastAPI `0.138.1` and uvicorn `0.49.0`.
- `npm test` in `dashboard` passed with 25 tests and `npm run build` passed
  after wiring the advanced canvas to React Flow. The production build reports
  the expected Vite warning that the main bundle is larger than 500 kB after
  adding the canvas dependency.
- `npm run test:e2e` in `dashboard` passed with 5 Playwright tests after
  updating the Strategy Builder UI inspection to assert the React Flow canvas,
  simple-mode fallback, workspace tabs, backtest lab, and locked live guard.
- The React Flow canvas is now lazy-loaded as a separate production chunk;
  `npm run build` splits the dashboard into a 334.86 kB main JS bundle and a
  183.68 kB `StrategyFlowCanvas` chunk with no Vite size warning.
- Upgraded the Indicator Lab with symbol/timeframe selectors and a scoped
  latest-values table showing rule value, indicator/source metadata,
  timestamp, pass/block state, and closed-candle status from streamed preview
  evidence.
- Added a Backtest Lab drawdown curve beside the equity curve so validation
  reports now surface both cumulative performance and peak-to-trough risk.
- Extended Backtest Lab trade distribution with long/short trade split and
  average R, calculated from the configured stop-loss risk unit and surfaced in
  the validation panel.
- Added the missing Funding Filter strategy template and backend `basis_abs`
  market-rule metric so funding/basis quality can be used in registry-driven
  filter, entry, and avoid groups.
- Expanded the Paper Monitor with strategy-scoped runner state, forward-paper
  decisions/accepted/closed-trade counts, runtime and reconciliation error
  counters, clean/check status, and testnet lifecycle state.
- Added Strategy Library blank-draft creation and an inspection-only JSON
  drawer, keeping raw strategy JSON available for debugging without making it
  the primary authoring workflow. New blank rules now include backend-required
  type/operator metadata so drafts validate before save.
- Added Strategy Library tags for blank drafts and strategy templates, covering
  trend, breakout, mean-reversion, funding/OI, scalping, orderbook, and safety
  so strategies are easier to scan without opening JSON.
- Expanded advanced condition-group authoring beyond filter/entry/avoid to
  include observe-only Risk and Exit groups, with default risk/exit rule
  templates and UI coverage for the new controls.
- Enhanced the Strategy Builder preview evidence panel to show exact rule
  values plus source, candle timestamp, and closed/live candle state beside the
  pass/block reason.
- Extended the FastAPI gateway route contract with read-only indicator-detail,
  market-feature, and market-candle inspection endpoints, backed by existing
  manager intelligence/candle hooks when available.
- Added a dedicated Strategy Builder walk-forward API surface across the
  runtime service, Delta manager wrapper, legacy local endpoint
  (`/strategy-builder/walk-forward`), FastAPI target endpoint
  (`POST /api/strategies/{strategy_id}/walk-forward`), and dashboard API
  helper.
- Added a safe Strategy Builder testnet-start route alias across the legacy
  local endpoint (`/strategy-builder/testnet/start`), FastAPI target endpoint
  (`POST /api/strategies/{strategy_id}/testnet/start`), and dashboard API
  helper. It initializes testnet readiness status only and cannot mark
  lifecycle checks complete.
- Hardened the testnet-start alias so callers cannot override it with
  `authenticated: true`; authenticated status can only be recorded through the
  explicit testnet init flow and still requires lifecycle evidence to pass.
- Added an explicit Live Guard checklist for backtest trades, product-ID
  resolution, OOS expectancy, walk-forward stability, forward-paper duration,
  testnet execution, reconciliation cleanliness, kill-switch state, operator
  approval, and production-adapter attachment.
- Added fail-closed Strategy Builder live-guard checks for Delta API key
  safety: trade permission must be explicitly enabled, withdrawal permission
  must be explicitly disabled, and IP whitelist proof must be explicitly set.
  The Live Guard checklist now surfaces trade-only key and IP whitelist state.
- Tightened operator approval readiness so the approval input remains locked
  until validation, product IDs, Delta API safety, authenticated testnet,
  kill-switch, reconciliation, and stream-health checks pass. The UI now shows
  the first approval blockers.
- Added fail-closed product catalog resolution to Strategy Builder live-guard
  status. Live remains blocked when the Delta product catalog is missing or any
  strategy symbol lacks cached product metadata/product ID.
- Added a failed-rule timeline to the Strategy Builder Explainability tab,
  separating backend failed-rule evidence from the full group details so
  skipped/rejected previews are faster to inspect.
- `python -m pytest tests\test_strategy_builder_backtest.py -q` passed with 8
  tests, `npm test` in `dashboard` passed with 27 tests, `npm run build`
  passed, and `npm run test:e2e` passed with 5 Playwright tests after adding
  long/short and average-R Backtest Lab metrics.
- `npm test` in `dashboard` passed with 27 tests, `npm run build` passed, and
  `npm run test:e2e` passed with 5 Playwright tests after adding Strategy
  Library/template tags.
- `npm test` in `dashboard` passed with 27 tests, `npm run build` passed, and
  `npm run test:e2e` passed with 5 Playwright tests after adding the
  Explainability failed-rule timeline.
- `python -m pytest tests\test_strategy_builder_fastapi_gateway.py
  tests\test_strategy_builder_http.py tests\test_strategy_builder_backtest.py
  -q` passed with 24 tests and 1 expected skip; `npm test` in `dashboard`
  passed with 27 tests and `npm run build` passed after adding the dedicated
  walk-forward API endpoint.
- `python -m pytest
  tests\test_delta_stream_service.py::test_delta_live_guard_endpoint_remains_unavailable_and_persists_kill_switch
  tests\test_live_trade_guard.py -q` passed with 8 tests; `npm test`,
  `npm run build`, and `npm run test:e2e` passed after adding the product-ID
  live-guard gate.
- `python -m pytest
  tests\test_delta_stream_service.py::test_delta_live_guard_endpoint_remains_unavailable_and_persists_kill_switch
  -q` passed with 1 test, and `npm test` in `dashboard` passed with 29 tests
  after adding Delta API permission/IP whitelist live-guard checks.
- The same focused backend live-guard test passed with 1 test, and `npm test`
  in `dashboard` passed with 29 tests after adding operator approval blockers.
- `python -m pytest tests\test_strategy_builder_fastapi_gateway.py
  tests\test_strategy_builder_http.py -q` passed with 18 tests and 1 expected
  skip; `npm test` in `dashboard` passed with 27 tests and `npm run build`
  passed after adding the safe testnet-start route alias.
- `python -m pytest tests\test_strategy_builder_http.py
  tests\test_strategy_builder_fastapi_gateway.py -q` passed with 20 tests and
  1 expected skip after forcing testnet-start routes to remain unauthenticated.

Remaining next phase:

- Delta Strategy Builder revamp implementation is complete. The next work is
  operational evidence collection for paper/testnet promotion; it does not
  relax or bypass the production live guard.

## Current Blockers

1. Kotak does not provide IV maps, but the engine now calculates IV from
   valid midpoint/LTP quotes. Live quote-quality validation remains.
2. Near-month futures volume now replaces zero cash-index volume. Live profile
   validation needs enough newly captured futures-volume candles.
3. Completed-session value migration needs at least two closed sessions within
   the same derivative expiry; rollover now resets comparison safely.
4. Advanced microstructure features need deeper or trade-level market data.
5. Live NSE paper entry, exit, and PnL visibility cannot be observed until a
   valid market setup generates executable paper legs. Current live setups are
   correctly rejected.
6. Live CPR support/resistance and automatic official NIFTY/BANKNIFTY
   hydration are operational for the next market run.
7. Historical candle importer and hydration contracts are verified with
   provenance-recorded NSE India VIX, NIFTY 50, NIFTY BANK, and BSE UDiFF
   samples. Daily NSE CM/F&O and BSE cash-market acquisition are automated.
8. Strategy-quality crypto promotion still needs durable multi-level
   order-book history and longer out-of-sample paper evidence. Funding/OI
   history, top-15 depth, bounded trade flow, and cross-venue liquidation and
   long/short context are available.
9. Rich historical similarity needs normalized setup vectors and a selected
    vector-storage approach. Exact-match historical patterns are available
    without that dependency.
10. Remaining advanced agents are evidence/source blocked: live Volume Profile
    needs accumulated futures-volume candles; order-flow/manipulation needs
    durable multi-level depth; sector breadth has a live Kotak constituent
    adapter but needs forward-session completeness; intermarket and sentiment
    agents have normalized contracts but still need live source adapters. ML
    prediction needs promotion-quality labeled evidence.
11. Delta has no public market-wide liquidation or long/short-ratio feed.
    Public Bybit derivatives data is used only as explicitly labeled
    cross-venue advisory context, never as Delta-native truth.

## Next Step

1. Complete Phase 7 from `SIGNAL_ENGINE_REFACTOR_PLAN.md`: cost-aware PnL and
   execution realism.

   Minimum acceptance:

   - one shared cost model interface with market-specific NSE/Kotak and
     Delta/crypto implementations;
   - paper ledgers store gross PnL, estimated costs, slippage, and net PnL;
   - dashboard reports separate INR and USD net/gross totals;
   - entry acceptance can reject trades whose expected value is negative after
     costs;
   - tests cover fees, spread/slippage, partial or rejected fills where the
     current paper model supports them, and restart-safe reconciliation.

2. Keep live broker execution disabled until cost-aware paper reporting,
   reconciliation, and forward evidence are proven.

3. After Phase 7, continue with explainability, backtesting, and final
   evidence-engine consolidation from `SIGNAL_ENGINE_REFACTOR_PLAN.md`.

## Official CSV importers

- NSE India VIX/index history CSV importer: implemented and tested.
- BSE cash-market UDiFF Bhav Copy CSV/ZIP importer: implemented with typed
  dates/numerics, source validation, duplicate detection, and JSONL CLI export.
- Blocker: verify the BSE importer against one freshly downloaded official
  archive when BSE metadata access is available.
