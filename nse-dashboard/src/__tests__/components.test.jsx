import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { PaperPanel, StrategiesPanel, TestLabPanel } from "../main.jsx";

const data = {
  strategy_profile: {
    active_profile: "nse_default",
    active_profiles: { nse: "nse_default" },
    profiles: {
      nse_default: {
        name: "NSE Trend Profile",
        market: "nse",
        min_trend_score: 70,
        entry_gate_enabled: true,
        timeframes: ["5m", "15m"],
        trend_rules: [{ id: "ema", timeframe: "5m", indicator: "ema_9_21", weight: 100, required: true, enabled: true }],
        risk_limits: { max_loss_per_trade: 500, max_daily_loss: 2000, max_open_risk: 500, max_open_positions: 1, max_trades_per_day: 5, min_risk_reward: 2 },
      },
    },
  },
  research_health: { available: true, status: "review", promotion_gate_passed: false, model_accuracy: 54, decision_influence: "advisory", walk_forward: { stable: false }, drift: { status: "stable" } },
  pnl_attribution: { total_realized_pnl: 640, closed_trades: 8, linked_trades: 8, unlinked_trades: 0, basis: "paper", learning: { status: "tracking" } },
  artifacts: [{ name: "validation.json", path: "reports/validation.json", type: "json", modified_at: "2026-07-14", size_bytes: 1200 }],
  journal: { total: 14, accepted: 2, rejected: 12 },
  positions: { open: 1 },
  session_risk: { realized_pnl: 640, unrealized_pnl: 120, open_risk: 500, stop_trading: false },
  latest_decision: { journal_id: "paper-1", symbol: "BANKNIFTY", status: "REJECTED", direction: "bullish", strategy: "trend", confidence: 68 },
};

afterEach(cleanup);

describe("NSE workstation panels", () => {
  it("shows the active profile and paper-only boundary", () => {
    render(<StrategiesPanel data={data} />);
    expect(screen.getByText("NSE Trend Profile")).toBeTruthy();
    expect(screen.getByText("Paper only")).toBeTruthy();
  });

  it("switches strategy tabs without a long page", () => {
    render(<StrategiesPanel data={data} />);
    fireEvent.click(screen.getByRole("tab", { name: "Rules" }));
    expect(screen.getByText("ema")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Risk" }));
    expect(screen.getByText("Loss per trade")).toBeTruthy();
  });

  it("keeps research separated from paper execution", () => {
    render(<TestLabPanel data={data} />);
    expect(screen.getByText("Promotion")).toBeTruthy();
    expect(screen.getByText("Blocked")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Artifacts" }));
    expect(screen.getByText("validation.json")).toBeTruthy();
  });

  it("presents paper activity through tabs", () => {
    render(<PaperPanel data={data} />);
    expect(screen.getByText("Decisions")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Activity" }));
    expect(screen.getByText("paper-1")).toBeTruthy();
    expect(screen.getByText("BANKNIFTY")).toBeTruthy();
  });
});
