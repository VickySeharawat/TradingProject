import { expect, test } from "@playwright/test";

const strategy = {
  schema_version: "strategy_builder.v2",
  id: "btc_trend_pullback",
  name: "BTC Trend Pullback",
  market: "crypto",
  status: "paper",
  symbols: ["BTCUSD"],
  primary_timeframe: "5m",
  direction: "both",
  session: { start: "00:00", end: "23:59" },
  condition_groups: [
    { id: "filter", label: "Market filters", stage: "filter", operator: "ALL", minimum_score: 100, rules: [
      { id: "adx", type: "indicator_condition", enabled: true, required: true, timeframe: "15m", indicator: "adx", operator: "greater_than", value: 22, weight: 50, label: "15m ADX is greater than 22" },
      { id: "spread", type: "market_condition", enabled: true, required: true, metric: "spread_pct", operator: "less_than", value: 0.2, weight: 50, label: "Spread is less than 0.20%" },
    ] },
    { id: "trend", label: "Entry setup", stage: "entry", operator: "WEIGHTED", minimum_score: 70, rules: [
      { id: "ema", type: "indicator_condition", enabled: true, required: true, timeframe: "5m", indicator: "ema_9_21", operator: "supports_direction", weight: 40, label: "5m price follows EMA 9/21 trend" },
      { id: "st", type: "indicator_condition", enabled: true, required: true, timeframe: "15m", indicator: "supertrend", operator: "supports_direction", weight: 35, label: "15m Supertrend confirms direction" },
      { id: "rsi", type: "indicator_condition", enabled: true, required: false, timeframe: "5m", indicator: "rsi", operator: "crosses_above", value: 35, weight: 25, label: "5m RSI crosses above 35" },
    ] },
  ],
  risk_policy: { max_loss_per_trade: 500, max_daily_loss: 2000, max_open_positions: 1, max_positions_per_symbol: 1, max_open_risk: 500, max_trades_per_day: 5, min_risk_reward: 2, max_stale_data_seconds: 15 },
  exit_action: { name: "atr_trailing", timeframe: "5m", risk_reward_mode: "fixed", parameters: { atr_stop_multiplier: 1.5, atr_target_multiplier: 3, min_hold_bars: 3 } },
  entry_action: { enabled: false, mode: "market" },
  execution: { mode: "paper", live_enabled: false },
};

const profile = {
  active_profile: "crypto_default",
  active_profiles: { crypto: "crypto_default" },
  options: { timeframes: ["1m", "5m", "15m"], indicators: ["ema_9_21", "supertrend", "rsi", "adx"], exit_strategies: ["fixed", "atr_trailing"], entry_modes: ["market"], pullback_units: ["percent"], entry_fallbacks: ["skip"] },
  profiles: { crypto_default: { name: strategy.name, market: "crypto", entry_gate_enabled: true, min_trend_score: 70, trend_rules: strategy.condition_groups[1].rules, risk_limits: strategy.risk_policy, exit_strategy: strategy.exit_action, entry_execution: strategy.entry_action } },
};

const preview = { decision: "BLOCKED", passed: false, required_rules_passed: false, strategy_score: 68, execution_blocked: true, reasons: ["15m Supertrend is bearish."], groups: [{ id: "trend", label: "Entry setup", rules: [{ rule_id: "ema", passed: true, reason: "EMA supports long.", actual: { direction: "bullish", indicator: "ema_9_21" } }, { rule_id: "st", passed: false, reason: "Supertrend is bearish.", actual: { direction: "bearish", indicator: "supertrend" } }] }] };
const dashboard = { journal: { total: 14, accepted: 2 }, positions: { open: 1 }, session_risk: { total_pnl: 640, open_risk: 500 }, runner: { active: false }, recent_decisions: [{ journal_id: "d-1", symbol: "BTCUSD", decision: "BLOCKED", reason: "15m Supertrend is bearish.", strategy_score: 68, execution_blocked: true }], latest_decision: { symbol: "BTCUSD", decision: "BLOCKED", reason: "15m Supertrend is bearish.", strategy_score: 68, execution_blocked: true }, mtm: { positions: [{ position_id: "p-1", symbol: "BTCUSD", side: "LONG", quantity: 0.01, entry_price: 62000, mark_price: 62400, unrealized_pnl: 4 }] }, paper_positions: [{ position_id: "p-1", symbol: "BTCUSD", side: "LONG", quantity: 0.01, entry_price: 62000, status: "OPEN" }], crypto_real_decision_report: { summary: { status: "config_drift", decisions_checked: 1, strategy_evidence_rows: 2, evidence_gaps: 0, configuration_drifts: 1 }, decisions: [{ journal_id: "d-1", symbol: "BTCUSD", timestamp: "2026-07-14T10:00:00Z", validation_status: "CONFIG_DRIFT", actual_status: "REJECTED", actual_direction: "bullish", recomputed_direction: "bearish", strategy_fingerprint: "abcdef1234567890", evidence_source_timestamp: "2026-07-14T09:59:00Z", findings: ["Current configuration differs from recorded evidence."], indicator_rows: [{ rule_id: "ema", indicator: "ema_9_21", direction: "bullish", status: "ok", reason: "fast > slow" }] }] } };

async function mockBackend(page) {
  await page.route("http://127.0.0.1:8766/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/health") return route.fulfill({ json: { socket_open: true } });
    if (path === "/dashboard") return route.fulfill({ json: dashboard });
    if (path === "/strategy-profile") return route.fulfill({ json: profile });
    if (path === "/strategy-builder") return route.fulfill({ json: strategy });
    if (path === "/strategy-builders") return route.fulfill({ json: { strategies: [strategy, { ...strategy, id: "mean_reversion", name: "BTC Mean Reversion", status: "draft" }] } });
    if (path === "/strategy-builder/indicators") return route.fulfill({ json: { timeframes: ["1m", "5m", "15m"], indicators: [{ id: "ema_9_21", label: "EMA 9 / 21", category: "trend", implemented: true }, { id: "supertrend", label: "Supertrend", category: "trend", implemented: true }, { id: "rsi", label: "RSI", category: "momentum", implemented: true }, { id: "adx", label: "ADX", category: "trend", implemented: true }] } });
    if (path === "/strategy-builder/templates") return route.fulfill({ json: { templates: [{ id: "trend_pullback", name: "Trend pullback", market: "crypto", description: "Trend confirmation with momentum pullback." }] } });
    if (path === "/live-guard") return route.fulfill({ json: { live_available: false, global_live_switch: false, kill_switch_engaged: true, reason: "Paper only" } });
    if (path === "/strategy-builder/paper") return route.fulfill({ json: { runner: { active: false }, monitor: { open_positions: dashboard.mtm.positions, latest_decisions: dashboard.recent_decisions, accepted_decisions: 2, rejected_decisions: 12, mtm: { total_unrealized_pnl: 4 }, alerts: [], reconciliation: { clean: true } }, forward_paper: { duration_days: 5, closed_trades: 3, runtime_errors: 0, reconciliation_errors: 0 } } });
    if (path === "/strategy-builder/testnet") return route.fulfill({ json: {} });
    if (path === "/strategy-builder/preview") return route.fulfill({ json: preview });
    if (path === "/strategy-builder/backtest") return route.fulfill({ json: { historical: { metrics: { total_trades: 120, win_rate_pct: 52, max_drawdown_pct: 8.4, profit_factor: 1.42 } }, out_of_sample: { metrics: { expectancy: 0.31 } }, walk_forward: { stable: true }, promotion_gate: { passed: false, reason: "Forward paper duration is incomplete." } } });
    if (path === "/strategy-builder/replay") return route.fulfill({ json: { index: 10, preview } });
    if (path === "/strategy-builder/compare") return route.fulfill({ json: { results: [{ minimum_score: 60, metrics: { expectancy: 0.2, max_drawdown_pct: 10 } }] } });
    return route.fulfill({ json: {} });
  });
}

async function assertNoScroll(page) {
  const dimensions = await page.evaluate(() => {
    const structuralSelectors = [
      ".ws-main",
      ".strategy-studio-body",
      ".studio-builder-panel",
      ".studio-surface-body",
      ".decision-body",
      ".positions-body",
    ];
    const overflow = structuralSelectors.flatMap((selector) =>
      [...document.querySelectorAll(selector)].flatMap((element) => {
        const vertical = element.scrollHeight - element.clientHeight;
        const horizontal = element.scrollWidth - element.clientWidth;
        return vertical > 2 || horizontal > 2
          ? [{ selector, vertical, horizontal }]
          : [];
      })
    );
    const clippedControls = [...document.querySelectorAll("button, input, select, textarea, [role='tab']")]
      .filter((element) => {
        const style = getComputedStyle(element);
        if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0) return false;
        const rect = element.getBoundingClientRect();
        if (!rect.width || !rect.height) return false;
        return rect.left < -1 || rect.right > window.innerWidth + 1 || rect.top < -1 || rect.bottom > window.innerHeight + 1;
      })
      .map((element) => ({ text: element.getAttribute("aria-label") || element.textContent?.trim().slice(0, 60), rect: element.getBoundingClientRect().toJSON() }));
    return {
      documentHeight: document.documentElement.scrollHeight,
      viewportHeight: document.documentElement.clientHeight,
      documentWidth: document.documentElement.scrollWidth,
      viewportWidth: document.documentElement.clientWidth,
      overflow,
      clippedControls,
    };
  });
  expect(dimensions.documentHeight).toBe(dimensions.viewportHeight);
  expect(dimensions.documentWidth).toBe(dimensions.viewportWidth);
  expect(dimensions.overflow).toEqual([]);
  expect(dimensions.clippedControls).toEqual([]);
}

async function clickLocalTabsAndCheck(page, label, names) {
  for (const name of names) {
    await page.getByLabel(label).getByRole("tab", { name, exact: true }).click();
    await expect(page.getByLabel(label).getByRole("tab", { name, exact: true })).toHaveAttribute("aria-selected", "true");
    await assertNoScroll(page);
  }
}

test("every desktop route and local tab fits without scrolling or clipped controls", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await mockBackend(page);
  await page.goto("/");

  await assertNoScroll(page);
  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Strategies", exact: true }).click();
  await clickLocalTabsAndCheck(page, "Strategy workspace", ["Library", "Builder"]);
  await page.getByLabel("Strategy workspace").getByRole("tab", { name: "Library", exact: true }).click();
  await clickLocalTabsAndCheck(page, "Strategy library sections", ["Library", "Templates", "Indicators", "Archived"]);
  await page.getByLabel("Strategy workspace").getByRole("tab", { name: "Builder", exact: true }).click();
  for (const step of ["Basics", "Filters", "Entry", "Risk", "Exit", "Review"]) {
    const tab = page.getByLabel("Builder steps").getByRole("tab", { name: new RegExp(`${step}$`) });
    await tab.click();
    await expect(tab).toHaveAttribute("aria-selected", "true");
    if (step === "Exit") await clickLocalTabsAndCheck(page, "Exit configuration", ["Target", "Protection", "Forced Exit"]);
    await assertNoScroll(page);
  }

  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Test Lab", exact: true }).click();
  await clickLocalTabsAndCheck(page, "Test Lab sections", ["Overview", "Backtest", "Replay", "Compare", "Evidence"]);

  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Paper Trading", exact: true }).click();
  await clickLocalTabsAndCheck(page, "Paper trading sections", ["Summary", "Positions", "Decisions", "Performance", "Alerts"]);

  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Decisions", exact: true }).click();
  await clickLocalTabsAndCheck(page, "Decision sections", ["Summary", "Timeline", "Evidence", "Drift"]);

  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Positions", exact: true }).click();
  await clickLocalTabsAndCheck(page, "Position sections", ["Open", "History", "P&L"]);
});

test("every mobile primary route and critical builder surface remains no-scroll", async ({ page }) => {
  await page.setViewportSize({ width: 430, height: 900 });
  await mockBackend(page);
  await page.goto("/");
  for (const tabName of ["Overview", "Strategies", "Test Lab", "Paper Trading", "Decisions", "Positions"]) {
    await page.getByLabel("Primary workspace").getByRole("tab", { name: tabName, exact: true }).click();
    await assertNoScroll(page);
  }
  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Strategies", exact: true }).click();
  await page.getByLabel("Strategy workspace").getByRole("tab", { name: "Builder", exact: true }).click();
  for (const step of ["Basics", "Filters", "Entry", "Risk", "Exit", "Review"]) {
    await page.getByLabel("Builder steps").getByRole("tab", { name: new RegExp(`${step}$`) }).click();
    await assertNoScroll(page);
  }
});
