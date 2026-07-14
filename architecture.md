# Trading Agent Architecture

## Purpose

This project is a paper-first trading system for NSE/Kotak and Delta Exchange
crypto workflows. The current architecture is strategy-only: Strategy Builder
and Strategy Profile rules are the source of truth for entry selection,
decision reports, risk gates, and execution readiness.

Live execution remains fail-closed. Production order placement requires live
guard checks, validation evidence, testnet lifecycle evidence, operator
approval, clean reconciliation, fresh data, risk limits, and a disengaged kill
switch.

## Active Components

```text
Market data feeds
  -> MarketContext + FeatureSet
  -> Strategy Profile / Strategy Builder
  -> Strategy score, rule evidence, risk policy, execution plan
  -> Paper decision pipeline
  -> Paper execution, journal, positions, exits, PnL
  -> Decision Report and dashboard
```

### Data Layer

- NSE/Kotak market data is handled through provider adapters and the Kotak
  session service.
- Delta public stream and candle capture feed crypto features, dashboard
  intelligence, and Strategy Builder backtests.
- Historical/replay stores remain research-only and cannot create orders.

### Feature Layer

The shared feature engine produces technical, market, options, depth, crypto,
and timeframe features. Strategy rules read these generated values. Users
configure rule parameters; they do not manually enter live indicator values.

### Strategy Layer

- `data/strategy_profiles.json` stores active profiles, risk limits, entry
  execution settings, exit settings, and profile-level options.
- `data/strategy_builder/strategies.json` stores visual Strategy Builder
  definitions.
- Strategy Builder v1 is paper-only. Preview/backtest endpoints are read-only
  and cannot create an order.
- The primary selection fields are `strategy_score`,
  `strategy_confirmation`, rule pass/fail, risk gate pass/fail, execution gate
  pass/fail, final action, and final reason.

### Delta Strategy Builder Target Architecture

The Delta Strategy Builder revamp is the target architecture for the next
Strategy Builder generation. It must be adapted incrementally into the current
paper-first system rather than replacing the working v1 path in one step.

Target product flow:

```text
Market scope
  -> visual rule canvas
  -> generated indicator evidence
  -> entry planner
  -> exit manager
  -> risk engine
  -> preview
  -> backtest / out-of-sample / walk-forward
  -> forward paper
  -> testnet evidence
  -> live guard
  -> monitoring and journal explainability
```

The target UI surfaces are:

- Strategy Library.
- Builder Canvas.
- Indicator Lab.
- Backtest Lab.
- Paper/Testnet Monitor.
- Live Guard.
- Trade Journal and Explainability.

Strategy Builder v2 should live beside v1 until migration is proven:

```text
strategy_builder.v1 = current profile-compatible paper mode
strategy_builder.v2 = visual canvas mode
```

v2 must model what the user sees on screen: market filters, entry groups,
avoid groups, entry plan, exit plan, risk policy, deployment state, and live
guard requirements. v1 trend rules can migrate into v2 entry/trend groups, but
v1 storage and preview must remain supported until v2 has equivalent tests,
dashboard coverage, and paper-runner evidence.

Every rule evaluation should produce normalized evidence with:

- rule id, indicator, symbol, timeframe, and source;
- candle open/close time and whether the candle is closed;
- freshness, latency, and warmup status;
- actual values, expected condition, pass/fail, score contribution, and reason.

Trading signals must use completed candles by default. Intrabar values are
preview-only unless a strategy explicitly marks them as non-executing preview
inputs.

The implementation order is:

1. Stabilize v1 and evidence quality.
2. Add v2 schema, compiler, and migration beside v1.
3. Extract the dashboard Strategy Builder from `dashboard/src/main.jsx` into a
   feature folder, keeping simple mode available.
4. Add visual canvas and inspector UI.
5. Add real-time preview by SSE/WebSocket or the narrowest reliable streaming
   layer.
6. Expand Backtest Lab with equity, drawdown, fee, slippage, OOS, and
   walk-forward evidence.
7. Add strategy-specific paper/testnet monitors.
8. Harden production only after validation, reconciliation, operator approval,
   kill switch, and live adapter evidence are complete.

Service extraction should be gradual. `delta_stream_service.py` remains the
current gateway until new seams are tested. New functionality should move
toward these boundaries:

```text
app_api          -> HTTP/WebSocket routes
market_data      -> Delta REST, public streams, candles, feature bus
strategy_engine  -> v2 schema, compiler, rule engine, indicator evidence
validation       -> backtest, walk-forward, promotion reports
execution_engine -> order intents, adapters, reconciliation, live guard
```

Do not hardcode trading strategies in Python or React. The code may hardcode
indicator definitions, operators, safe execution checks, exchange-adapter
behavior, and live guard rules. User strategies remain data-driven and stored
through strategy/profile JSON.

### Advisory Layer

`AdvisoryEngine` and `CryptoAdvisoryEngine` provide non-executing explanatory
signals. They can help explain context, reliability, and market conditions, but
they do not select trades, size positions, or override Strategy Builder/Profile
rules.

### Decision Pipeline

The paper decision pipeline:

- builds market features,
- evaluates the active Strategy Profile/Builder,
- creates a strategy-only recommendation,
- applies profile/builder gates,
- applies session, position, stale data, and risk gates,
- plans entry execution when enabled,
- writes a paper journal row with decision evidence.

No legacy brain framework, brain config, brain score, or brain confirmation gate
is part of the active decision path.

## Decision Report

The Decision Report is strategy evidence only. It renders:

- selected profile/strategy,
- final decision and status,
- strategy score,
- matched and failed rules,
- blockers,
- risk and execution checks,
- optional raw recorded evidence.

Historical rows without event-time evidence are shown as evidence gaps. Current
configuration replay is shown as drift when it differs from recorded evidence.
Report refresh is read-only and cannot create journal rows, positions, or
orders.

## Execution Safety

### Paper

Paper execution can write journal rows, create paper positions, update paper
positions, mark to market, and apply paper exits.

### Testnet

Delta testnet validation is explicit and does not imply production readiness.
Lifecycle evidence must cover placement, cancellation, rejection, partial fill,
restart recovery, duplicate prevention, and reconciliation.

### Production

Production remains unavailable unless all live guard checks pass:

- global `LIVE_TRADING_ENABLED=true`,
- current validation report passes,
- testnet lifecycle report passes,
- operator approval matches current evidence,
- kill switch is off,
- reconciliation is clean,
- production adapter is attached,
- data freshness and risk limits pass.

## UI Architecture

The React frontend is split into two independently runnable apps:

- `nse-dashboard`: NSE/Kotak positions, paper trade history, and PnL. Its
  generated data is written under `nse-dashboard/public/` and it runs on port
  `5174` by default.
- `dashboard`: Crypto/Delta Strategy Builder, Decision Report, and positions.
  It runs on port `5173` by default and does not load NSE data or UI.

The Crypto Strategy Builder should evolve toward a workspace layout with
library, canvas, inspector, preview, backtest, live guard, and journal panels.
UI implementation must stay registry-driven: `IndicatorRegistry` and schema
metadata should drive rule forms, allowed operators, parameter editors, and
preview explanations instead of hardcoded indicator screens.

Dashboard work must be verified with:

```powershell
cd dashboard
npm test
npm run build
npm run test:e2e

cd ..\nse-dashboard
npm test
npm run build
npm run test:e2e
```

## Active Documentation

- `README.md`: setup and operating commands.
- `PROJECT_STATUS.md`: latest implementation status and verification.
- `delta_strategy_builder_master_spec.md`: Strategy Builder product and API
  contract.
- `delta_strategy_builder_revamp_plan.md`: target Delta Strategy Builder
  product direction to be adapted into this architecture.
- `TOKEN_OPTIMIZATION.md`: Codex working protocol.

Superseded planning documents and the legacy brain-era archive have been
removed so active docs describe only the current architecture.
