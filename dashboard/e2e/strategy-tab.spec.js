import { expect, test } from "@playwright/test";

test("Strategies tab opens the new fixed strategy studio", async ({ page }) => {
  await page.route("http://127.0.0.1:8766/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    const strategy = { schema_version: "strategy_builder.v2", id: "crypto_default", name: "Crypto Strategy Profile", market: "crypto", status: "paper", symbols: ["BTCUSD"], condition_groups: [{ id: "trend", label: "Entry", stage: "entry", minimum_score: 70, rules: [{ id: "ema", type: "indicator_condition", enabled: true, required: true, timeframe: "1m", indicator: "ema_9_21", weight: 100, operator: "supports_direction" }] }], risk_policy: { max_loss_per_trade: 100, max_daily_loss: 500 }, exit_action: { name: "fixed", timeframe: "1m" }, entry_action: { enabled: false, mode: "market" }, execution: { mode: "paper", live_enabled: false } };
    if (path === "/health") return route.fulfill({ json: { socket_open: true } });
    if (path === "/dashboard") return route.fulfill({ json: { journal: {}, positions: {}, session_risk: {}, runner: {}, recent_decisions: [], mtm: { positions: [] }, paper_positions: [] } });
    if (path === "/strategy-profile") return route.fulfill({ json: { active_profile: "crypto_default", active_profiles: { crypto: "crypto_default" }, options: { timeframes: ["1m"], indicators: ["ema_9_21"], exit_strategies: ["fixed"], entry_modes: ["market"], pullback_units: ["percent"], entry_fallbacks: ["skip"] }, profiles: { crypto_default: { name: strategy.name, market: "crypto", entry_gate_enabled: true, min_trend_score: 70, trend_rules: strategy.condition_groups[0].rules, risk_limits: strategy.risk_policy, exit_strategy: strategy.exit_action, entry_execution: strategy.entry_action } } } });
    if (path === "/strategy-builder") return route.fulfill({ json: strategy });
    if (path === "/strategy-builders") return route.fulfill({ json: { strategies: [] } });
    if (path === "/strategy-builder/indicators") return route.fulfill({ json: { indicators: [{ id: "ema_9_21", label: "EMA 9 / 21", category: "trend", implemented: true }], timeframes: ["1m"] } });
    if (path === "/live-guard") return route.fulfill({ json: { live_available: false, global_live_switch: false, kill_switch_engaged: true } });
    return route.fulfill({ json: {} });
  });
  await page.goto("/");
  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Strategies", exact: true }).click();
  await expect(page.getByRole("tab", { name: "Builder", exact: true })).toBeVisible();
  await expect(page.getByLabel("Builder steps").getByRole("tab", { name: /Basics$/ })).toBeVisible();
  await expect(page.getByText("Paper only", { exact: true }).first()).toBeVisible();
});
