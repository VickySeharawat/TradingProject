export function selectProfileKeyForMarket(profiles, market, preferredKey) {
  const entries = Object.entries(profiles || {});
  const preferred = preferredKey ? profiles?.[preferredKey] : null;
  if (preferred && [market, "shared"].includes(preferred.market || "shared")) {
    return preferredKey;
  }
  const exact = entries.find(([, profile]) => (profile?.market || "shared") === market);
  if (exact) return exact[0];
  const shared = entries.find(([, profile]) => (profile?.market || "shared") === "shared");
  if (shared) return shared[0];
  return preferredKey || entries[0]?.[0] || "";
}

export function strategyRuleRows(profile, options) {
  const timeframes = options.timeframes || ["1m", "5m", "15m"];
  const indicators = options.indicators || ["ema_9_21"];
  const rows = Array.isArray(profile?.trend_rules) ? profile.trend_rules : [];
  if (rows.length) {
    return rows.map((row, index) => ({
      id: row.id || `rule_${index + 1}`,
      enabled: row.enabled !== false,
      timeframe: timeframes.includes(row.timeframe) ? row.timeframe : timeframes[0],
      indicator: indicators.includes(row.indicator) ? row.indicator : indicators[0],
      weight: Number(row.weight ?? 100),
      required: row.required === true,
    }));
  }
  const selectedTimeframes = profile?.timeframes?.length ? profile.timeframes : timeframes;
  const selectedIndicators = profile?.trend_indicators?.length ? profile.trend_indicators : [indicators[0]];
  return selectedTimeframes.flatMap((timeframe) =>
    selectedIndicators.map((indicator, index) => ({
      id: `rule_${timeframe}_${indicator}_${index + 1}`,
      enabled: true,
      timeframe,
      indicator,
      weight: Math.round(
        Number(profile?.timeframe_weights?.[timeframe] ?? 0) *
        Number(profile?.indicator_weights?.[indicator] ?? 0) *
        100
      ),
      required: false,
    }))
  );
}

export function profilePatchFromRuleRows(rows, options) {
  const timeframes = options.timeframes || ["1m", "5m", "15m"];
  const indicators = options.indicators || [];
  const activeRows = rows.filter((row) => row.enabled !== false);
  const selectedTimeframes = Array.from(new Set(activeRows.map((row) => row.timeframe))).filter((item) => timeframes.includes(item));
  const selectedIndicators = Array.from(new Set(activeRows.map((row) => row.indicator))).filter((item) => indicators.includes(item));
  const timeframeTotals = Object.fromEntries(timeframes.map((item) => [item, 0]));
  const indicatorTotals = Object.fromEntries(indicators.map((item) => [item, 0]));
  for (const row of activeRows) {
    const weight = Math.max(Number(row.weight || 0), 0);
    timeframeTotals[row.timeframe] = (timeframeTotals[row.timeframe] || 0) + weight;
    indicatorTotals[row.indicator] = (indicatorTotals[row.indicator] || 0) + weight;
  }
  const total = Object.values(timeframeTotals).reduce((sum, value) => sum + value, 0) || 1;
  const indicatorTotal = Object.values(indicatorTotals).reduce((sum, value) => sum + value, 0) || 1;
  return {
    trend_rules: rows,
    timeframes: selectedTimeframes.length ? selectedTimeframes : [timeframes[0]],
    trend_indicators: selectedIndicators.length ? selectedIndicators : [indicators[0]],
    timeframe_weights: Object.fromEntries(timeframes.map((item) => [item, Number((timeframeTotals[item] / total).toFixed(4))])),
    indicator_weights: Object.fromEntries(indicators.map((item) => [item, Number((indicatorTotals[item] / indicatorTotal).toFixed(4))])),
  };
}

export function makeStrategyRule(options) {
  const timeframes = options.timeframes || ["1m", "5m", "15m"];
  const indicators = options.indicators || ["ema_9_21"];
  return {
    id: `rule_${Date.now()}_${Math.random().toString(16).slice(2)}`,
    type: "indicator_condition",
    enabled: true,
    timeframe: timeframes[0],
    indicator: indicators[0],
    operator: "supports_direction",
    weight: 100,
    required: false,
    params: {},
  };
}

export function makePriceConditionRule(options) {
  const timeframes = options.timeframes || ["1m", "5m", "15m"];
  return {
    id: `price_${Date.now()}_${Math.random().toString(16).slice(2)}`,
    type: "price_condition",
    enabled: true,
    required: false,
    timeframe: timeframes[0],
    source: "close",
    reference: { type: "ema", period: 50 },
    direction_mode: "trend",
    normalization: "percent",
    minimum_distance: 0,
    weight: 100,
  };
}

export function makeBlankStrategyDraft({ market = "crypto", options = {}, source = null } = {}) {
  const id = `blank_${market}_${Date.now()}`;
  const timeframes = options.timeframes || ["1m", "5m", "15m"];
  const symbols = source?.symbols?.length
    ? source.symbols
    : market === "crypto"
      ? ["BTCUSD", "ETHUSD"]
      : [];
  return {
    schema_version: "strategy_builder.v1",
    id,
    name: "Blank Strategy Draft",
    market,
    status: "draft",
    tags: ["draft"],
    symbols,
    condition_groups: [
      {
        id: "market_filters",
        label: "Market Filters",
        stage: "filter",
        enabled: false,
        operator: "ALL",
        minimum_score: 0,
        rules: [],
      },
      {
        id: "trend",
        label: "Entry Conditions",
        stage: "entry",
        enabled: false,
        operator: "WEIGHTED",
        minimum_score: 60,
        rules: [makeStrategyRule(options)],
      },
      {
        id: "avoid_conditions",
        label: "Avoid Conditions",
        stage: "avoid",
        enabled: false,
        operator: "NOT",
        minimum_score: 0,
        rules: [],
      },
    ],
    entry_action: { enabled: false, mode: "market", fallback: "skip" },
    exit_action: { name: "fixed", timeframe: timeframes[0] || "1m", risk_reward_mode: "fixed" },
    risk_policy: {
      max_spread_pct: 0.2,
      max_stale_data_seconds: 30,
    },
    execution: { mode: "paper", live_enabled: false },
  };
}

export const MARKET_RULE_TEMPLATES = {
  filter: [
    { id: "spread_cap", label: "Spread cap", metric: "spread_pct", operator: "<=", value: 0.2, weight: 100, required: true },
    { id: "fresh_data", label: "Fresh data", metric: "stale_data_seconds", operator: "<=", value: 30, weight: 100, required: true },
    { id: "top15_depth_ready", label: "Top-15 depth ready", metric: "top15_depth_available", operator: "is_true", value: true, weight: 100, required: false },
  ],
  entry: [
    { id: "positive_depth", label: "Positive depth imbalance", metric: "top15_depth_imbalance", operator: ">", value: 0.1, weight: 50, required: false },
    { id: "positive_trade_flow", label: "Positive trade flow", metric: "trade_flow_imbalance", operator: ">", value: 0.1, weight: 50, required: false },
  ],
  avoid: [
    { id: "funding_extreme", label: "Extreme funding", metric: "funding_rate_abs", operator: ">", value: 0.05, weight: 100, required: false },
    { id: "trade_flow_extreme", label: "Extreme trade-flow imbalance", metric: "trade_flow_imbalance_abs", operator: ">", value: 0.75, weight: 100, required: false },
    { id: "liquidation_spike", label: "Liquidation spike", metric: "liquidation_notional", operator: ">", value: 1000000, weight: 100, required: false },
  ],
  risk: [
    { id: "open_risk_cap", label: "Open risk cap", metric: "open_risk", operator: "<=", value: 600, weight: 100, required: false },
    { id: "daily_loss_cap", label: "Daily loss cap", metric: "daily_loss", operator: "<=", value: 1000, weight: 100, required: false },
    { id: "max_trades_cap", label: "Max trades cap", metric: "trades_today", operator: "<=", value: 20, weight: 100, required: false },
  ],
  exit: [
    { id: "target_reached", label: "Target reached", metric: "unrealized_r", operator: ">=", value: 1.5, weight: 100, required: false },
    { id: "time_stop", label: "Time stop", metric: "time_in_trade_candles", operator: ">=", value: 12, weight: 100, required: false },
    { id: "trail_armed", label: "Trailing armed", metric: "unrealized_r", operator: ">=", value: 1, weight: 100, required: false },
  ],
};

export const STRATEGY_TEMPLATES = [
  { id: "trend_pullback", label: "BTC/ETH Trend Pullback", tags: ["trend", "mean-reversion"] },
  { id: "breakout_retest", label: "Breakout Retest", tags: ["breakout", "trend"] },
  { id: "orderbook_scalper", label: "Orderbook Scalper", tags: ["scalping", "orderbook"] },
  { id: "funding_filter", label: "Funding Filter", tags: ["funding/OI", "trend"] },
  { id: "avoid_bad_market", label: "Avoid Bad Market", tags: ["safety", "orderbook"] },
];

function indicatorRule(id, indicator, timeframe, operator, value, weight, required = false, params = {}) {
  return {
    id,
    type: "indicator_condition",
    enabled: true,
    required,
    timeframe,
    indicator,
    operator,
    value,
    weight,
    params,
  };
}

function marketRule(id, metric, operator, value, weight, required = false) {
  return {
    id,
    type: "market_condition",
    enabled: true,
    required,
    metric,
    operator,
    value,
    weight,
  };
}

function templateGroups(templateId) {
  if (templateId === "breakout_retest") {
    return [
      {
        id: "market_filters",
        label: "Market Filters",
        stage: "filter",
        enabled: true,
        operator: "ALL",
        minimum_score: 0,
        rules: [marketRule("spread_cap", "spread_pct", "<=", 0.2, 100, true)],
      },
      {
        id: "entry_breakout",
        label: "Breakout Retest",
        stage: "entry",
        enabled: true,
        operator: "WEIGHTED",
        minimum_score: 70,
        rules: [
          indicatorRule("range_breakout_1m", "range_breakout", "1m", "supports_direction", undefined, 30, true, { lookback: 20 }),
          indicatorRule("volume_spike_1m", "volume_spike", "1m", "supports_direction", undefined, 25, false, { lookback: 20, threshold: 1.5 }),
          indicatorRule("adx_5m", "adx", "5m", ">=", 22, 25, false, { period: 14 }),
          indicatorRule("breakout_retest_1m", "order_block_retest", "1m", "supports_direction", undefined, 20, false, { lookback: 12, impulse_multiplier: 1.5 }),
        ],
      },
    ];
  }
  if (templateId === "orderbook_scalper") {
    return [
      {
        id: "market_filters",
        label: "Scalper Market Filters",
        stage: "filter",
        enabled: true,
        operator: "ALL",
        minimum_score: 0,
        rules: [
          marketRule("tight_spread", "spread_pct", "<=", 0.08, 100, true),
          marketRule("depth_ready", "top15_depth_available", "is_true", true, 100, true),
        ],
      },
      {
        id: "entry_orderflow",
        label: "Orderflow Entry",
        stage: "entry",
        enabled: true,
        operator: "WEIGHTED",
        minimum_score: 70,
        rules: [
          marketRule("depth_imbalance", "top15_depth_imbalance", ">", 0.2, 50, true),
          marketRule("trade_flow", "trade_flow_imbalance", ">", 0.1, 30, false),
          indicatorRule("atr_1m", "atr", "1m", "<=", 250, 20, false, { period: 14 }),
        ],
      },
    ];
  }
  if (templateId === "avoid_bad_market") {
    return [
      {
        id: "market_filters",
        label: "Quality Filters",
        stage: "filter",
        enabled: true,
        operator: "ALL",
        minimum_score: 0,
        rules: [
          marketRule("spread_cap", "spread_pct", "<=", 0.2, 100, true),
          marketRule("fresh_data", "stale_data_seconds", "<=", 30, 100, true),
        ],
      },
      {
        id: "avoid_conditions",
        label: "Avoid Bad Market",
        stage: "avoid",
        enabled: true,
        operator: "NOT",
        minimum_score: 0,
        rules: [
          marketRule("funding_extreme", "funding_rate_abs", ">", 0.05, 100, false),
          marketRule("trade_flow_extreme", "trade_flow_imbalance_abs", ">", 0.75, 100, false),
          marketRule("liquidation_spike", "liquidation_notional", ">", 1000000, 100, false),
          marketRule("system_degraded", "system_degraded", "is_true", true, 100, false),
          marketRule("daily_loss_limit", "daily_loss_limit_hit", "is_true", true, 100, false),
        ],
      },
    ];
  }
  if (templateId === "funding_filter") {
    return [
      {
        id: "market_filters",
        label: "Funding Quality Filters",
        stage: "filter",
        enabled: true,
        operator: "ALL",
        minimum_score: 0,
        rules: [
          marketRule("funding_normal", "funding_rate_abs", "<=", 0.03, 100, true),
          marketRule("basis_normal", "basis_abs", "<=", 0.08, 100, false),
          marketRule("fresh_data", "stale_data_seconds", "<=", 30, 100, true),
        ],
      },
      {
        id: "entry_funding_aligned",
        label: "Funding-Aligned Entry",
        stage: "entry",
        enabled: true,
        operator: "WEIGHTED",
        minimum_score: 65,
        rules: [
          indicatorRule("ema_5m", "ema_9_21", "5m", "supports_direction", undefined, 45, true, { fast: 9, slow: 21 }),
          marketRule("positive_depth", "top15_depth_imbalance", ">", 0.1, 30, false),
          marketRule("positive_trade_flow", "trade_flow_imbalance", ">", 0.05, 25, false),
        ],
      },
      {
        id: "avoid_funding_extreme",
        label: "Avoid Funding Extremes",
        stage: "avoid",
        enabled: true,
        operator: "NOT",
        minimum_score: 0,
        rules: [
          marketRule("funding_extreme", "funding_rate_abs", ">", 0.05, 100, true),
          marketRule("basis_extreme", "basis_abs", ">", 0.12, 100, false),
        ],
      },
    ];
  }
  return [
    {
      id: "market_filters",
      label: "Market Filters",
      stage: "filter",
      enabled: true,
      operator: "ALL",
      minimum_score: 0,
      rules: [
        marketRule("spread_cap", "spread_pct", "<=", 0.2, 100, true),
        marketRule("fresh_data", "stale_data_seconds", "<=", 30, 100, true),
        marketRule("funding_normal", "funding_rate_abs", "<=", 0.05, 100, false),
      ],
    },
    {
      id: "entry_trend_pullback",
      label: "Trend Pullback Entry",
      stage: "entry",
      enabled: true,
      operator: "WEIGHTED",
      minimum_score: 75,
      rules: [
        indicatorRule("ema_15m", "ema_9_21", "15m", "is_bullish", true, 30, true, { fast: 9, slow: 21 }),
        indicatorRule("rsi_5m", "rsi", "5m", "between", [45, 68], 25, false, { period: 14 }),
        indicatorRule("vwap_1m", "vwap", "1m", "is_bullish", true, 25, false),
        marketRule("positive_depth", "top15_depth_imbalance", ">", 0.1, 20, false),
      ],
    },
    {
      id: "avoid_conditions",
      label: "Avoid Conditions",
      stage: "avoid",
      enabled: true,
      operator: "NOT",
      minimum_score: 0,
      rules: [
        marketRule("funding_extreme", "funding_rate_abs", ">", 0.05, 100, false),
        marketRule("liquidation_spike", "liquidation_notional", ">", 1000000, 100, false),
      ],
    },
  ];
}

export function applyStrategyTemplate(builder, templateId) {
  if (!builder) return builder;
  const template = STRATEGY_TEMPLATES.find((item) => item.id === templateId) || STRATEGY_TEMPLATES[0];
  const entryAction = templateId === "trend_pullback"
    ? { ...(builder.entry_action || {}), enabled: true, mode: "limit_at_liquidity", fallback: "skip", timeout_candles: 3 }
    : { ...(builder.entry_action || {}), enabled: true, fallback: "skip" };
  const exitAction = templateId === "trend_pullback"
    ? {
      ...(builder.exit_action || {}),
      name: "atr_trailing",
      mode: "multi_exit",
      timeframe: "5m",
      risk_reward_mode: "dynamic",
      legs: [
        { type: "take_profit", qty_pct: 50, r: 1.5 },
        { type: "take_profit", qty_pct: 25, r: 2.5 },
        { type: "trailing_stop", qty_pct: 25, trail: "atr", atr_multiplier: 2 },
      ],
      hard_stop: { type: "atr", atr_multiplier: 1.5 },
      time_stop_candles: 12,
    }
    : { ...(builder.exit_action || {}) };
  return {
    ...builder,
    name: builder.name ? `${builder.name} - ${template.label}` : template.label,
    tags: template.tags || builder.tags || [],
    condition_groups: templateGroups(templateId),
    entry_action: entryAction,
    exit_action: exitAction,
    risk_policy: {
      ...(builder.risk_policy || {}),
      max_spread_pct: templateId === "orderbook_scalper" ? 0.08 : 0.2,
      max_stale_data_seconds: 30,
    },
  };
}

export function makeMarketRuleFromTemplate(stage, templateId) {
  const templates = MARKET_RULE_TEMPLATES[stage] || MARKET_RULE_TEMPLATES.entry;
  const template = templates.find((item) => item.id === templateId) || templates[0];
  return {
    id: `${template.id}_${Date.now()}_${Math.random().toString(16).slice(2)}`,
    type: "market_condition",
    enabled: true,
    required: template.required === true,
    metric: template.metric,
    operator: template.operator,
    value: template.value,
    weight: Number(template.weight ?? 100),
  };
}

export function makeStrategyGroup(stage, options, existingGroups = []) {
  const normalizedStage = ["filter", "entry", "avoid", "risk", "exit"].includes(stage) ? stage : "entry";
  const count = existingGroups.filter((group) => group.stage === normalizedStage || String(group.id || "").startsWith(normalizedStage)).length + 1;
  const id = `${normalizedStage}_${Date.now()}_${count}`;
  const operator = normalizedStage === "avoid" ? "NOT" : normalizedStage === "entry" ? "WEIGHTED" : "ALL";
  const label = {
    filter: `Market Filter ${count}`,
    entry: `Entry Group ${count}`,
    avoid: `Avoid Condition ${count}`,
    risk: `Risk Condition ${count}`,
    exit: `Exit Condition ${count}`,
  }[normalizedStage];
  return {
    id,
    label,
    stage: normalizedStage,
    enabled: false,
    operator,
    minimum_score: normalizedStage === "entry" ? 60 : 0,
    rules: [normalizedStage === "entry" ? makeStrategyRule(options) : makeMarketRuleFromTemplate(normalizedStage)],
  };
}

export function groupStage(group) {
  const explicit = String(group?.stage || "");
  if (["filter", "entry", "avoid", "risk", "exit", "safety"].includes(explicit)) return explicit;
  const id = String(group?.id || "");
  if (id === "trend" || id.includes("entry")) return "entry";
  if (id.includes("filter")) return "filter";
  if (id.includes("avoid")) return "avoid";
  return "entry";
}

export function profileBool(value, defaultValue = false) {
  if (typeof value === "boolean") return value;
  if (typeof value === "number") return value !== 0;
  if (typeof value === "string") {
    const normalized = value.trim().toLowerCase();
    if (["false", "0", "no", "off", "disabled"].includes(normalized)) return false;
    if (["true", "1", "yes", "on", "enabled"].includes(normalized)) return true;
  }
  return defaultValue;
}

export function withEntryExecutionEnabledFlag(payload, activeKey, marketKey, enabled) {
  const profiles = payload?.profiles || {};
  const profile = profiles?.[activeKey] || {};
  return {
    ...payload,
    active_profiles: {
      ...(payload?.active_profiles || {}),
      [marketKey]: activeKey,
    },
    profiles: {
      ...profiles,
      [activeKey]: {
        ...profile,
        market: marketKey === "shared" ? (profile?.market || "shared") : marketKey,
        entry_execution: {
          ...(profile?.entry_execution || {}),
          enabled,
        },
      },
    },
  };
}
