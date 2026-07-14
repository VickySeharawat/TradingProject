import { expect, test } from "@playwright/test";

const strategy = {
  schema_version: "strategy_builder.v2", id: "crypto_default", name: "Crypto Unified Profile", market: "crypto", status: "paper", symbols: ["BTCUSD"], primary_timeframe: "5m",
  condition_groups: [
    { id: "filter", label: "Market filters", stage: "filter", operator: "ALL", minimum_score: 100, rules: [{ id: "spread", type: "market_condition", enabled: true, required: true, metric: "spread_pct", operator: "less_than", value: 0.2, weight: 100, label: "Spread is less than 0.20%" }] },
    { id: "trend", label: "Entry setup", stage: "entry", operator: "WEIGHTED", minimum_score: 70, rules: [
      { id: "ema_15m", type: "indicator_condition", enabled: true, required: true, timeframe: "15m", indicator: "ema_9_21", operator: "supports_direction", weight: 50, label: "15m EMA confirms direction" },
      { id: "supertrend_5m", type: "indicator_condition", enabled: true, required: true, timeframe: "5m", indicator: "supertrend", operator: "supports_direction", weight: 35, label: "5m Supertrend confirms direction" },
    ] },
  ],
  risk_policy: { max_loss_per_trade: 100, max_daily_loss: 1000, max_open_positions: 2, max_positions_per_symbol: 1, max_open_risk: 200, max_trades_per_day: 10, min_risk_reward: 2, max_stale_data_seconds: 30 },
  exit_action: { name: "ema_reversal", timeframe: "15m", risk_reward_mode: "dynamic_exit" },
  entry_action: { enabled: false, mode: "market" }, execution: { mode: "paper", live_enabled: false },
};

const profilePayload = {
  active_profile: "crypto_default", active_profiles: { crypto: "crypto_default" },
  options: { timeframes: ["1m", "5m", "15m"], indicators: ["ema_9_21", "supertrend", "macd"], exit_strategies: ["fixed", "ema_reversal"], entry_modes: ["market", "hybrid"], pullback_units: ["percent", "atr"], entry_fallbacks: ["skip", "reevaluate"] },
  profiles: { crypto_default: { name: strategy.name, market: "crypto", entry_gate_enabled: true, min_trend_score: 70, trend_rules: strategy.condition_groups[1].rules, risk_limits: strategy.risk_policy, exit_strategy: strategy.exit_action, entry_execution: strategy.entry_action } },
};

async function mockBuilder(page) {
  await page.route("http://127.0.0.1:8766/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/health") return route.fulfill({ json: { socket_open: true } });
    if (path === "/dashboard") return route.fulfill({ json: { journal: {}, positions: {}, session_risk: {}, runner: {}, recent_decisions: [], mtm: { positions: [] }, paper_positions: [] } });
    if (path === "/strategy-profile") return route.fulfill({ json: profilePayload });
    if (path === "/strategy-builder") return route.fulfill({ json: strategy });
    if (path === "/strategy-builders") return route.fulfill({ json: { strategies: [strategy, { ...strategy, id: "research", name: "BTCUSD Research Strategy" }] } });
    if (path === "/strategy-builder/indicators") return route.fulfill({ json: { timeframes: ["1m", "5m", "15m"], indicators: [{ id: "ema_9_21", label: "EMA 9 / 21", category: "trend", implemented: true }, { id: "supertrend", label: "Supertrend", category: "trend", implemented: true }] } });
    if (path === "/strategy-builder/templates") return route.fulfill({ json: { templates: [{ id: "trend_pullback", name: "Trend pullback", description: "Trend plus pullback." }] } });
    if (path === "/live-guard") return route.fulfill({ json: { live_available: false, global_live_switch: false, kill_switch_engaged: true, reason: "Paper only" } });
    if (path === "/strategy-builder/paper") return route.fulfill({ json: { runner: { active: false }, monitor: { open_positions: [], latest_decisions: [], alerts: [], reconciliation: { clean: true } } } });
    if (path === "/strategy-builder/testnet") return route.fulfill({ json: {} });
    if (path === "/strategy-builder/preview") return route.fulfill({ json: { decision: "BLOCKED", passed: false, required_rules_passed: false, strategy_score: 0, reasons: ["Fresh market evidence required."], execution_blocked: true } });
    if (path === "/strategy-builder/backtest") return route.fulfill({ json: { historical: { metrics: { total_trades: 120 } }, out_of_sample: { metrics: { expectancy: 1.25 } }, walk_forward: { stable: true }, promotion_gate: { passed: false, reason: "Forward paper duration is incomplete." } } });
    return route.fulfill({ json: {} });
  });
}

test("desktop strategy studio is tab-driven, safe, and interactive", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockBuilder(page);
  await page.goto("/");
  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Strategies", exact: true }).click();
  await expect(page.getByText("Paper only", { exact: true }).first()).toBeVisible();
  for (const step of ["Basics", "Filters", "Entry", "Risk", "Exit", "Review"]) {
    await page.getByLabel("Builder steps").getByRole("tab", { name: new RegExp(`${step}$`) }).click();
    await expect(page.getByLabel("Builder steps").getByRole("tab", { name: new RegExp(`${step}$`) })).toHaveAttribute("aria-selected", "true");
  }
  await page.getByRole("button", { name: "1. Preview market", exact: true }).click();
  await expect(page.getByText("Fresh market evidence required.", { exact: true })).toBeVisible();
  await expect(page.getByText("LOCKED", { exact: true })).toBeVisible();

  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Test Lab", exact: true }).click();
  await page.getByLabel("Test Lab sections").getByRole("tab", { name: "Backtest", exact: true }).click();
  await page.getByRole("button", { name: "Backtest stored candles", exact: true }).click();
  await expect(page.getByText("Forward paper duration is incomplete.", { exact: true })).toBeVisible();
});

test("mobile strategy studio stays within the viewport", async ({ page }) => {
  await page.setViewportSize({ width: 430, height: 900 });
  await mockBuilder(page);
  await page.goto("/");
  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Strategies", exact: true }).click();
  await page.getByLabel("Builder steps").getByRole("tab", { name: /Review$/ }).click();
  await expect(page.getByText("Strategy checks", { exact: true })).toBeVisible();
  const dimensions = await page.evaluate(() => ({ h: document.documentElement.scrollHeight, ch: document.documentElement.clientHeight, w: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  expect(dimensions.h).toBe(dimensions.ch);
  expect(dimensions.w).toBe(dimensions.cw);
});
