import { describe, expect, it } from "vitest";
import {
  applyStrategyTemplate,
  groupStage,
  makeBlankStrategyDraft,
  makeStrategyGroup,
  profileBool,
  profilePatchFromRuleRows,
  selectProfileKeyForMarket,
  strategyRuleRows,
  withEntryExecutionEnabledFlag,
} from "../features/strategy-builder/utils";

describe("strategy-builder utils", () => {
  it("selects market-specific profile before shared fallback", () => {
    const profiles = {
      shared_default: { market: "shared" },
      crypto_default: { market: "crypto" },
    };

    expect(selectProfileKeyForMarket(profiles, "crypto", "shared_default")).toBe("shared_default");
    expect(selectProfileKeyForMarket(profiles, "crypto", "")).toBe("crypto_default");
    expect(selectProfileKeyForMarket(profiles, "nse", "")).toBe("shared_default");
  });

  it("normalizes rule rows and builds profile patches", () => {
    const options = { timeframes: ["1m", "5m"], indicators: ["ema_9_21", "rsi"] };
    const rows = strategyRuleRows({
      trend_rules: [{ id: "ema", timeframe: "5m", indicator: "ema_9_21", weight: 80, required: true }],
    }, options);
    const patch = profilePatchFromRuleRows(rows, options);

    expect(rows[0]).toMatchObject({ id: "ema", timeframe: "5m", indicator: "ema_9_21", weight: 80, required: true });
    expect(patch.timeframes).toEqual(["5m"]);
    expect(patch.trend_indicators).toEqual(["ema_9_21"]);
    expect(patch.timeframe_weights["5m"]).toBe(1);
  });

  it("handles profile boolean strings and entry enabled patches", () => {
    const payload = { active_profiles: {}, profiles: { crypto_default: { market: "crypto", entry_execution: { mode: "market" } } } };

    expect(profileBool("off", true)).toBe(false);
    expect(profileBool("enabled", false)).toBe(true);
    expect(withEntryExecutionEnabledFlag(payload, "crypto_default", "crypto", true).profiles.crypto_default.entry_execution).toMatchObject({ mode: "market", enabled: true });
  });

  it("creates staged strategy groups for the visual canvas", () => {
    const filter = makeStrategyGroup("filter", { timeframes: ["1m"], indicators: ["ema_9_21"] }, []);
    const avoid = makeStrategyGroup("avoid", { timeframes: ["5m"], indicators: ["rsi"] }, [filter]);
    const risk = makeStrategyGroup("risk", { timeframes: ["5m"], indicators: ["rsi"] }, [filter, avoid]);
    const exit = makeStrategyGroup("exit", { timeframes: ["5m"], indicators: ["rsi"] }, [filter, avoid, risk]);

    expect(filter).toMatchObject({ stage: "filter", operator: "ALL", enabled: false });
    expect(filter.rules[0]).toMatchObject({ type: "market_condition", metric: "spread_pct", operator: "<=", value: 0.2 });
    expect(avoid).toMatchObject({ stage: "avoid", operator: "NOT", enabled: false });
    expect(risk).toMatchObject({ stage: "risk", operator: "ALL", enabled: false });
    expect(risk.rules[0]).toMatchObject({ type: "market_condition", metric: "open_risk" });
    expect(exit).toMatchObject({ stage: "exit", operator: "ALL", enabled: false });
    expect(exit.rules[0]).toMatchObject({ type: "market_condition", metric: "unrealized_r" });
    expect(groupStage({ id: "trend" })).toBe("entry");
    expect(groupStage({ id: "market_filter_1" })).toBe("filter");
  });

  it("creates a paper-only blank strategy draft", () => {
    const draft = makeBlankStrategyDraft({ market: "crypto", options: { timeframes: ["5m"], indicators: ["rsi"] } });

    expect(draft).toMatchObject({
      schema_version: "strategy_builder.v1",
      market: "crypto",
      status: "draft",
      execution: { mode: "paper", live_enabled: false },
    });
    expect(draft.tags).toEqual(["draft"]);
    expect(draft.condition_groups.map((group) => group.stage)).toEqual(["filter", "entry", "avoid"]);
    expect(draft.condition_groups[1].rules[0]).toMatchObject({ indicator: "rsi", timeframe: "5m" });
  });

  it("applies strategy templates as staged condition groups", () => {
    const builder = { id: "strategy", name: "Strategy", risk_policy: {}, entry_action: {}, exit_action: {} };

    const templated = applyStrategyTemplate(builder, "trend_pullback");

    expect(templated.condition_groups.map((group) => group.stage)).toEqual(["filter", "entry", "avoid"]);
    expect(templated.condition_groups[1].rules.map((rule) => rule.indicator || rule.metric)).toContain("rsi");
    expect(templated.entry_action.mode).toBe("limit_at_liquidity");
    expect(templated.exit_action.legs.map((leg) => leg.qty_pct)).toEqual([50, 25, 25]);
    expect(templated.exit_action.hard_stop).toEqual({ type: "atr", atr_multiplier: 1.5 });
    expect(templated.risk_policy.max_spread_pct).toBe(0.2);
    expect(templated.tags).toEqual(["trend", "mean-reversion"]);

    const breakout = applyStrategyTemplate(builder, "breakout_retest");
    expect(breakout.condition_groups[1].rules.map((rule) => rule.indicator)).toEqual([
      "range_breakout",
      "volume_spike",
      "adx",
      "order_block_retest",
    ]);

    const avoid = applyStrategyTemplate(builder, "avoid_bad_market");
    expect(avoid.condition_groups[1].rules.map((rule) => rule.metric)).toContain("system_degraded");
    expect(avoid.condition_groups[1].rules.map((rule) => rule.metric)).toContain("daily_loss_limit_hit");

    const funding = applyStrategyTemplate(builder, "funding_filter");
    expect(funding.condition_groups.map((group) => group.stage)).toEqual(["filter", "entry", "avoid"]);
    expect(funding.condition_groups[0].rules.map((rule) => rule.metric)).toContain("basis_abs");
    expect(funding.condition_groups[2].rules.map((rule) => rule.metric)).toContain("funding_rate_abs");
    expect(funding.tags).toEqual(["funding/OI", "trend"]);
  });
});
