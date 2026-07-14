import { expect, test } from "@playwright/test";

const decision = {
  symbol: "BTCUSD",
  journal_id: "paper-evidence-1",
  timestamp: "2026-06-21T10:00:00Z",
  validation_status: "CONFIG_DRIFT",
  actual_status: "REJECTED",
  actual_order_created: false,
  actual_direction: "bullish",
  recomputed_direction: "bearish",
  direction_ok: false,
  actual_strategy: "crypto_perpetual_momentum",
  recomputed_strategy: "crypto_perpetual_momentum",
  strategy_ok: true,
  strategy_fingerprint: "abcdef1234567890",
  evidence_source_timestamp: "2026-06-21T09:59:00Z",
  findings: ["Current configuration differs from recorded evidence."],
  indicator_rows: [
    { rule_id: "ema", indicator: "ema_9_21", status: "ok", direction: "bullish", reason: "fast=101 > slow=99" },
  ],
};

async function openDecisionReport(page) {
  await page.route("http://127.0.0.1:8766/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/health") return route.fulfill({ json: { socket_open: true } });
    if (path === "/dashboard") return route.fulfill({ json: {
      journal: {}, positions: {}, session_risk: {}, runner: {}, recent_decisions: [], mtm: { positions: [] }, paper_positions: [],
      crypto_real_decision_report: { summary: { status: "config_drift", decisions_checked: 1, strategy_evidence_rows: 1, evidence_gaps: 0, configuration_drifts: 1 }, decisions: [decision] },
    } });
    if (path === "/decision-report/refresh") return route.fulfill({ json: { summary: { status: "config_drift", decisions_checked: 1, strategy_evidence_rows: 1, evidence_gaps: 0, configuration_drifts: 1 }, decisions: [decision] } });
    return route.fulfill({ json: {} });
  });
  await page.goto("/");
  await page.getByLabel("Primary workspace").getByRole("tab", { name: "Decisions", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Decisions", exact: true })).toBeVisible();
}

test("decision workbench preserves event-time evidence and labels drift", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await openDecisionReport(page);
  await page.getByLabel("Decision sections").getByRole("tab", { name: "Timeline", exact: true }).click();
  await expect(page.getByRole("heading", { name: "paper-evidence-1", exact: true })).toBeVisible();
  await expect(page.getByRole("complementary").getByText("CONFIG_DRIFT", { exact: true })).toBeVisible();
  await expect(page.getByText("abcdef123456", { exact: true })).toBeVisible();

  await page.getByLabel("Decision sections").getByRole("tab", { name: "Evidence", exact: true }).click();
  await expect(page.getByText("fast=101 > slow=99", { exact: true })).toBeVisible();
  await expect(page.getByText("PASS", { exact: true })).toBeVisible();

  await page.getByLabel("Decision sections").getByRole("tab", { name: "Drift", exact: true }).click();
  await expect(page.getByText("Drift interpretation", { exact: true })).toBeVisible();
  await expect(page.getByText(/must never alter the event-time record/)).toBeVisible();
});

test("decision workbench remains fixed and readable at narrow width", async ({ page }) => {
  await page.setViewportSize({ width: 430, height: 900 });
  await openDecisionReport(page);
  await page.getByLabel("Decision sections").getByRole("tab", { name: "Evidence", exact: true }).click();
  await expect(page.getByText("ema", { exact: true })).toBeVisible();
  const dimensions = await page.evaluate(() => ({ h: document.documentElement.scrollHeight, ch: document.documentElement.clientHeight, w: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  expect(dimensions.h).toBe(dimensions.ch);
  expect(dimensions.w).toBe(dimensions.cw);
});
