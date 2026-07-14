import React from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StrategyProfileEditor } from "../features/workstation/StrategyProfileController";
import { DecisionsPanel, OverviewPanel } from "../features/workstation/MarketPanels";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("Workstation panels", () => {
  it("renders the bounded overview state", () => {
    render(<OverviewPanel dashboard={{ runner: { active: false }, recent_decisions: [] }} health={{ socket_open: false }} error="Feed offline" />);
    expect(screen.getByText("Market feed offline")).toBeTruthy();
    expect(screen.getByText("Paper only")).toBeTruthy();
  });

  it("preserves event-time decision drift and evidence", () => {
    const report = {
      summary: { decisions_checked: 1, configuration_drifts: 1, evidence_gaps: 0, status: "review" },
      decisions: [{
        symbol: "BTCUSD",
        journal_id: "row-evidence",
        timestamp: "2026-06-21T10:00:00Z",
        validation_status: "CONFIG_DRIFT",
        actual_direction: "bullish",
        recomputed_direction: "bearish",
        strategy_fingerprint: "abcdef1234567890",
        evidence_source_timestamp: "2026-06-21T09:59:00Z",
        builder_reasons: ["All configured conditions passed."],
        indicator_rows: [{ rule_id: "ema", indicator: "ema_9_21", status: "ok", direction: "bullish", reason: "fast > slow" }],
      }],
    };
    render(<DecisionsPanel report={report} onRefresh={() => {}} refreshing={false} />);
    fireEvent.click(screen.getByRole("tab", { name: "Timeline" }));
    expect(screen.getAllByText("CONFIG_DRIFT").length).toBeGreaterThan(0);
    expect(screen.getByText("abcdef123456")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Evidence" }));
    expect(screen.getByText("fast > slow")).toBeTruthy();
  });
});

describe("StrategyProfileEditor", () => {
  it("renders the paper-only visual builder and read-only preview", async () => {
    const profilePayload = {
      active_profile: "crypto_default",
      active_profiles: { crypto: "crypto_default" },
      options: {
        timeframes: ["1m", "5m", "15m"],
        indicators: ["ema_9_21"],
        exit_strategies: ["fixed"],
        entry_modes: ["market"],
        pullback_units: ["percent"],
        entry_fallbacks: ["skip"],
      },
      profiles: {
        crypto_default: {
          name: "Crypto Unified Profile",
          market: "crypto",
          entry_gate_enabled: true,
          min_trend_score: 70,
          min_strategy_confirmation: 70,
          trend_rules: [{ id: "ema", enabled: true, required: true, timeframe: "5m", indicator: "ema_9_21", weight: 100 }],
          risk_limits: {},
          exit_strategy: { name: "fixed", timeframe: "1m", risk_reward_mode: "fixed" },
          entry_execution: { enabled: false, mode: "market", fallback: "skip", max_pullback_unit: "percent" },
        },
      },
    };
    vi.spyOn(globalThis, "fetch").mockImplementation((url) => Promise.resolve({
      ok: true,
      json: () => Promise.resolve(String(url).includes("preview")
        ? { decision: "BLOCKED", passed: false, required_rules_passed: false, strategy_score: 0, reasons: ["Fresh evidence required."] }
        : profilePayload),
    }));

    render(<StrategyProfileEditor serviceUrl="http://127.0.0.1:8766" market="crypto" />);
    await screen.findByRole("tab", { name: "Builder" });
    expect(screen.getAllByText("Paper only").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("tab", { name: /Review/ }));
    fireEvent.click(screen.getByRole("button", { name: "1. Preview market" }));
    await waitFor(() => expect(screen.getByText("Fresh evidence required.")).toBeTruthy());
    expect(screen.getByText("LOCKED")).toBeTruthy();
  });
});
