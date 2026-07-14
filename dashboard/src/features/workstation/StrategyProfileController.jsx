import React from "react";
import {
  approveLiveGuard,
  archiveStrategyBuilder,
  backtestStrategyBuilder,
  compareStrategyBuilder,
  engageLiveKillSwitch,
  initializeStrategyTestnet,
  loadIndicatorRegistry,
  loadLiveGuard,
  loadStrategyPaperStatus,
  loadStrategyTestnetStatus,
  loadStrategyTemplates,
  loadStrategyBuilder,
  loadStrategyBuilders,
  loadStrategyProfile,
  migrateStrategyBuilderV2,
  openStrategyBuilderPreviewStream,
  previewStrategyBuilder,
  replayStrategyBuilder,
  runLiveGuardHeartbeat,
  saveStrategyBuilder,
  saveStrategyProfile,
  startStrategyPaperRunner,
  stopStrategyPaperRunner,
} from "../strategy-builder/api";
import {
  applyStrategyTemplate,
  makeBlankStrategyDraft,
  makeStrategyGroup,
  makeMarketRuleFromTemplate,
  makePriceConditionRule,
  makeStrategyRule,
  profileBool,
  profilePatchFromRuleRows,
  selectProfileKeyForMarket,
  strategyRuleRows,
  withEntryExecutionEnabledFlag,
} from "../strategy-builder/utils";
import { StrategyStudio } from "./StrategyStudio";

const DEFAULT_STRATEGY_PROFILE_PAYLOAD = {
  active_profile: "shared_default",
  active_profiles: { nse: "nse_default", crypto: "crypto_default", shared: "shared_default" },
  options: {
    timeframes: ["1m", "5m", "15m"],
    indicators: ["vwap", "ema_9_21", "ema_fast_slow", "supertrend", "macd", "rsi", "cpr", "range_breakout"],
    exit_strategies: ["fixed", "atr_trailing", "supertrend_reversal", "ema_reversal", "vwap_reclaim_loss", "hh_ll_break", "order_block_invalidation"],
    entry_modes: ["market", "limit_at_liquidity", "vwap_pullback", "ma_pullback", "hybrid"],
    pullback_units: ["rupees", "percent", "atr"],
    entry_fallbacks: ["skip", "market_after_timeout", "reevaluate"],
  },
  profiles: {
    shared_default: {
      name: "Shared Unified Profile",
      market: "shared",
      timeframes: ["1m", "5m", "15m"],
      trend_indicators: ["ema_9_21", "supertrend", "macd"],
      timeframe_weights: { "1m": 0.4, "5m": 0.35, "15m": 0.25 },
      indicator_weights: { vwap: 0.1, ema_9_21: 0.25, ema_fast_slow: 0.2, supertrend: 0.25, macd: 0.15, rsi: 0.1, cpr: 0.1, range_breakout: 0.1 },
      min_trend_score: 60,
      entry_gate_enabled: false,
      trend_rules: [
        { id: "rule_1m_ema_9_21", enabled: true, timeframe: "1m", indicator: "ema_9_21", weight: 40, required: false },
        { id: "rule_5m_supertrend", enabled: true, timeframe: "5m", indicator: "supertrend", weight: 35, required: false },
        { id: "rule_15m_macd", enabled: true, timeframe: "15m", indicator: "macd", weight: 25, required: false },
      ],
      entry_execution: { enabled: false, mode: "market", use_liquidity_pullback: true, use_vwap_pullback: true, use_ma_pullback: true, max_pullback_value: 0.25, max_pullback_unit: "percent", timeout_candles: 5, fallback: "skip", min_score_while_waiting: 70 },
      exit_strategy: { name: "fixed", timeframe: "1m", risk_reward_mode: "fixed", parameters: { atr_stop_multiplier: 2, atr_target_multiplier: 3, min_hold_bars: 5 } },
      risk_limits: { stop_loss: 1000, target: 2000, max_position_value: 10000, max_loss_per_trade: 1000, max_daily_loss: 3000, max_open_positions: 3, max_positions_per_symbol: 1, max_open_risk: 3000, max_average_reentries: 1, max_trades_per_day: 5, min_risk_reward: 1.5, max_spread_pct: 0.2, max_slippage_pct: 0.1, max_stale_data_seconds: 30 },
    },
    nse_default: {
      name: "NSE Unified Profile",
      market: "nse",
      timeframes: ["1m", "5m", "15m"],
      trend_indicators: ["ema_9_21", "supertrend", "macd"],
      timeframe_weights: { "1m": 0.4, "5m": 0.35, "15m": 0.25 },
      indicator_weights: { vwap: 0.1, ema_9_21: 0.25, ema_fast_slow: 0.2, supertrend: 0.25, macd: 0.15, rsi: 0.1, cpr: 0.1, range_breakout: 0.1 },
      min_trend_score: 60,
      entry_gate_enabled: false,
      trend_rules: [
        { id: "rule_1m_ema_9_21", enabled: true, timeframe: "1m", indicator: "ema_9_21", weight: 40, required: false },
        { id: "rule_5m_supertrend", enabled: true, timeframe: "5m", indicator: "supertrend", weight: 35, required: false },
        { id: "rule_15m_macd", enabled: true, timeframe: "15m", indicator: "macd", weight: 25, required: false },
      ],
      entry_execution: { enabled: false, mode: "market", use_liquidity_pullback: true, use_vwap_pullback: true, use_ma_pullback: true, max_pullback_value: 0.25, max_pullback_unit: "percent", timeout_candles: 5, fallback: "skip", min_score_while_waiting: 70 },
      exit_strategy: { name: "fixed", timeframe: "1m", risk_reward_mode: "fixed", parameters: { atr_stop_multiplier: 2, atr_target_multiplier: 3, min_hold_bars: 5 } },
      risk_limits: { stop_loss: 1000, target: 2000, max_position_value: 10000, max_loss_per_trade: 1000, max_daily_loss: 3000, max_open_positions: 3, max_positions_per_symbol: 1, max_open_risk: 3000, max_average_reentries: 1, max_trades_per_day: 5, min_risk_reward: 1.5, max_spread_pct: 0.2, max_slippage_pct: 0.1, max_stale_data_seconds: 30 },
    },
    crypto_default: {
      name: "Crypto Unified Profile",
      market: "crypto",
      timeframes: ["1m", "5m", "15m"],
      trend_indicators: ["ema_9_21", "supertrend", "macd"],
      timeframe_weights: { "1m": 0.4, "5m": 0.35, "15m": 0.25 },
      indicator_weights: { vwap: 0.1, ema_9_21: 0.25, ema_fast_slow: 0.2, supertrend: 0.25, macd: 0.15, rsi: 0.1, cpr: 0.1, range_breakout: 0.1 },
      min_trend_score: 60,
      entry_gate_enabled: false,
      trend_rules: [
        { id: "rule_1m_ema_9_21", enabled: true, timeframe: "1m", indicator: "ema_9_21", weight: 40, required: false },
        { id: "rule_5m_supertrend", enabled: true, timeframe: "5m", indicator: "supertrend", weight: 35, required: false },
        { id: "rule_15m_macd", enabled: true, timeframe: "15m", indicator: "macd", weight: 25, required: false },
      ],
      entry_execution: { enabled: false, mode: "market", use_liquidity_pullback: true, use_vwap_pullback: true, use_ma_pullback: true, max_pullback_value: 0.25, max_pullback_unit: "percent", timeout_candles: 5, fallback: "skip", min_score_while_waiting: 70 },
      exit_strategy: { name: "fixed", timeframe: "1m", risk_reward_mode: "fixed", parameters: { atr_stop_multiplier: 2, atr_target_multiplier: 3, min_hold_bars: 5 } },
      risk_limits: { stop_loss: 1000, target: 2000, max_position_value: 10000, max_loss_per_trade: 1000, max_daily_loss: 3000, max_open_positions: 3, max_positions_per_symbol: 1, max_open_risk: 3000, max_average_reentries: 1, max_trades_per_day: 5, min_risk_reward: 1.5, max_spread_pct: 0.2, max_slippage_pct: 0.1, max_stale_data_seconds: 30 },
    },
  },
};

export function StrategyProfileEditor({ serviceUrl, market = "shared", surface = "strategies" }) {
  const [payload, setPayload] = React.useState(null);
  const [error, setError] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const [savedAt, setSavedAt] = React.useState("");
  const [preview, setPreview] = React.useState(null);
  const [previewing, setPreviewing] = React.useState(false);
  const [previewStreamStatus, setPreviewStreamStatus] = React.useState("idle");
  const [builder, setBuilder] = React.useState(null);
  const [indicatorCatalog, setIndicatorCatalog] = React.useState([]);
  const [builderTimeframes, setBuilderTimeframes] = React.useState([]);
  const [liveGuard, setLiveGuard] = React.useState(null);
  const [backtestReport, setBacktestReport] = React.useState(null);
  const [backtesting, setBacktesting] = React.useState(false);
  const [backtestFillMode, setBacktestFillMode] = React.useState("next_open");
  const [backtestFundingBps, setBacktestFundingBps] = React.useState(0);
  const [replayReport, setReplayReport] = React.useState(null);
  const [replaying, setReplaying] = React.useState(false);
  const [compareReport, setCompareReport] = React.useState(null);
  const [comparing, setComparing] = React.useState(false);
  const [paperStatus, setPaperStatus] = React.useState(null);
  const [paperControlBusy, setPaperControlBusy] = React.useState(false);
  const [testnetStatus, setTestnetStatus] = React.useState(null);
  const [testnetBusy, setTestnetBusy] = React.useState(false);
  const [heartbeatBusy, setHeartbeatBusy] = React.useState(false);
  const [approvalPhrase, setApprovalPhrase] = React.useState("");
  const [strategyLibrary, setStrategyLibrary] = React.useState([]);
  const [strategyLibraryError, setStrategyLibraryError] = React.useState("");
  const [strategyTemplates, setStrategyTemplates] = React.useState([]);
  const [activeGroupId, setActiveGroupId] = React.useState("trend");
  const [activeWorkspace, setActiveWorkspace] = React.useState("canvas");
  const [canvasVisualMode, setCanvasVisualMode] = React.useState("advanced");

  const load = React.useCallback(() => {
    loadStrategyProfile(serviceUrl)
      .then((data) => {
        setPayload(data);
        setError("");
      })
      .catch((e) => {
        fetch("/dashboard-data.json", { cache: "no-store" })
          .then((r) => r.ok ? r.json() : Promise.reject(r.status))
          .then((data) => {
            if (data.strategy_profile) {
              setPayload(data.strategy_profile);
              setError(`Live strategy service unavailable (${e}); showing saved profile.`);
            } else {
              setPayload(DEFAULT_STRATEGY_PROFILE_PAYLOAD);
              setError(`Live strategy service unavailable (${e}); showing default profile.`);
            }
          })
          .catch(() => {
            setPayload(DEFAULT_STRATEGY_PROFILE_PAYLOAD);
            setError(`Live strategy service unavailable (${e}); showing default profile.`);
          });
      });
  }, [serviceUrl]);

  React.useEffect(() => { load(); }, [load]);
  React.useEffect(() => {
    loadStrategyBuilder(serviceUrl)
      .then(setBuilder)
      .catch((e) => {
        setError(`Active strategy could not be loaded (${e}).`);
      });
    loadStrategyBuilders(serviceUrl)
      .then((data) => {
        setStrategyLibrary(data.strategies || []);
        setStrategyLibraryError("");
      })
      .catch((e) => {
        setStrategyLibraryError(`Strategy service error: ${e}. Refresh after the service recovers.`);
      });
    loadIndicatorRegistry(serviceUrl)
      .then((data) => { setIndicatorCatalog(data.indicators || []); setBuilderTimeframes(data.timeframes || []); })
      .catch(() => setIndicatorCatalog([]));
    loadStrategyTemplates(serviceUrl)
      .then((data) => setStrategyTemplates(data.templates || []))
      .catch(() => setStrategyTemplates([]));
    loadLiveGuard(serviceUrl)
      .then(setLiveGuard)
      .catch(() => setLiveGuard(null));
    loadStrategyPaperStatus(serviceUrl)
      .then(setPaperStatus)
      .catch(() => setPaperStatus(null));
    loadStrategyTestnetStatus(serviceUrl)
      .then(setTestnetStatus)
      .catch(() => setTestnetStatus(null));
  }, [serviceUrl]);

  React.useEffect(() => {
    if (typeof window === "undefined" || typeof window.EventSource !== "function") {
      setPreviewStreamStatus("unavailable");
      return undefined;
    }
    setPreviewStreamStatus("connecting");
    const stream = openStrategyBuilderPreviewStream(serviceUrl, "BTCUSD");
    stream.onopen = () => setPreviewStreamStatus("live");
    stream.onerror = () => setPreviewStreamStatus("error");
    stream.addEventListener("preview", (event) => {
      try {
        setPreview(JSON.parse(event.data));
        setPreviewStreamStatus("live");
      } catch {
        // Ignore malformed stream frames; manual preview remains available.
      }
    });
    return () => {
      stream.close();
      setPreviewStreamStatus("idle");
    };
  }, [serviceUrl]);

  const marketKey = market || "shared";
  const profiles = payload?.profiles || {};
  const preferredKey = payload?.active_profiles?.[marketKey] || payload?.active_profile;
  const activeKey = selectProfileKeyForMarket(profiles, marketKey, preferredKey);
  const profile = activeKey ? profiles?.[activeKey] : null;
  const options = payload?.options || {};
  const risk = builder?.risk_policy || profile?.risk_limits || {};
  const exit = builder?.exit_action || profile?.exit_strategy || {};
  const entry = builder?.entry_action || profile?.entry_execution || {};
  const entryEnabled = profileBool(entry.enabled, false);
  const builderTrendGroup = builder?.condition_groups?.find((group) => group.id === "trend");
  const trendRules = builderTrendGroup?.rules?.length ? builderTrendGroup.rules : strategyRuleRows(profile, options);
  const conditionGroups = builder?.condition_groups?.length ? builder.condition_groups : [{
    id: "trend",
    label: "Trend rules",
    enabled: profile?.entry_gate_enabled === true,
    operator: "WEIGHTED",
    minimum_score: Number(profile?.min_trend_score ?? 60),
    rules: trendRules,
    stage: "entry",
  }];
  const isCryptoProfile = marketKey === "crypto";
  const strategyName = builder?.name?.trim() || "";
  const marketStrategies = strategyLibrary.filter((item) => item.status !== "archived" && (item.market || "shared") === marketKey);
  const strategyNameIsUnique = !marketStrategies.some((item) => item.id !== builder?.id && item.name?.trim().toLowerCase() === strategyName.toLowerCase());
  const strategyNameIsValid = strategyName.length >= 3 && strategyName !== "Blank Strategy Draft" && strategyNameIsUnique;
  const workspaceCounts = {
    library: marketStrategies.filter((item) => !["crypto_default", "nse_default", "shared_default"].includes(item.id)).length,
    canvas: conditionGroups.length,
    indicators: indicatorCatalog.filter((item) => item.implemented).length || options.indicators?.length || 0,
    backtest: backtestReport?.historical?.metrics?.total_trades ?? "-",
    monitor: preview ? (preview.passed ? "PASS" : "BLOCK") : "-",
    guard: liveGuard?.live_available ? "READY" : "LOCKED",
    journal: preview?.groups?.length || 0,
  };

  React.useEffect(() => {
    if (conditionGroups.length && !conditionGroups.some((group) => group.id === activeGroupId)) {
      setActiveGroupId(conditionGroups[0].id);
    }
  }, [activeGroupId, conditionGroups]);

  const setProfile = (patch) => {
    setPayload((current) => ({
      ...current,
      active_profiles: {
        ...(current.active_profiles || {}),
        [marketKey]: activeKey,
      },
      profiles: {
        ...current.profiles,
        [activeKey]: {
          ...current.profiles[activeKey],
          ...patch,
          market: marketKey === "shared" ? (current.profiles[activeKey]?.market || "shared") : marketKey,
        },
      },
    }));
    setBuilder((current) => {
      if (!current) return current;
      const next = { ...current };
      if (Object.hasOwn(patch, "min_trend_score")) {
        next.condition_groups = (current.condition_groups || []).map((group) => group.id === "trend" ? { ...group, minimum_score: Number(patch.min_trend_score) } : group);
      }
      if (Object.hasOwn(patch, "entry_gate_enabled")) {
        next.condition_groups = (current.condition_groups || []).map((group) => group.id === "trend" ? { ...group, enabled: patch.entry_gate_enabled === true } : group);
      }
      return next;
    });
  };

  const setNested = (key, patch) => {
    setPayload((current) => {
      const currentProfiles = current?.profiles || {};
      const currentProfile = currentProfiles?.[activeKey] || {};
      return {
        ...current,
        active_profiles: {
          ...(current?.active_profiles || {}),
          [marketKey]: activeKey,
        },
        profiles: {
          ...currentProfiles,
          [activeKey]: {
            ...currentProfile,
            [key]: { ...(currentProfile?.[key] || {}), ...patch },
            market: marketKey === "shared" ? (currentProfile?.market || "shared") : marketKey,
          },
        },
      };
    });
    const builderKey = key === "risk_limits" ? "risk_policy" : key === "exit_strategy" ? "exit_action" : key === "entry_execution" ? "entry_action" : null;
    if (builderKey) setBuilder((current) => current ? { ...current, [builderKey]: { ...(current[builderKey] || {}), ...patch } } : current);
  };

  const updateConditionGroup = (groupId, patch) => {
    if (groupId === "trend") {
      const profilePatch = {};
      if (Object.hasOwn(patch, "minimum_score")) profilePatch.min_trend_score = Number(patch.minimum_score);
      if (Object.hasOwn(patch, "enabled")) profilePatch.entry_gate_enabled = patch.enabled === true;
      if (Object.keys(profilePatch).length) setProfile(profilePatch);
    }
    setBuilder((current) => current ? {
      ...current,
      condition_groups: (current.condition_groups || []).map((group) => group.id === groupId ? { ...group, ...patch } : group),
    } : current);
  };

  const setConditionGroupRules = (groupId, rows) => {
    if (groupId === "trend") {
      setProfile(profilePatchFromRuleRows(rows.filter((row) => row.type !== "market_condition"), options));
    }
    setBuilder((current) => current ? {
      ...current,
      condition_groups: (current.condition_groups || []).map((group) => group.id === groupId ? {
        ...group,
        rules: rows.map((row) => ({
          ...(group.rules || []).find((item) => item.id === row.id),
          id: row.id,
          type: row.type || "indicator_condition",
          enabled: row.enabled !== false,
          required: row.required === true,
          timeframe: row.timeframe,
          indicator: row.indicator,
          metric: row.metric,
          label: row.label,
          value: row.value,
          weight: Number(row.weight ?? 0),
          operator: row.operator || (group.rules || []).find((item) => item.id === row.id)?.operator || "supports_direction",
          params: row.params || (group.rules || []).find((item) => item.id === row.id)?.params || {},
          source: row.source,
          reference: row.reference,
          direction_mode: row.direction_mode,
          normalization: row.normalization,
          minimum_distance: row.minimum_distance,
          atr_period: row.atr_period,
        })),
      } : group),
    } : current);
  };

  const updateConditionGroupRule = (groupId, index, patch) => {
    const group = conditionGroups.find((row) => row.id === groupId);
    const rows = group?.rules?.length ? group.rules : [makeStrategyRule(options)];
    setConditionGroupRules(groupId, rows.map((row, rowIndex) => rowIndex === index ? { ...row, ...patch } : row));
  };

  const addConditionGroupRule = (groupId, templateId = "") => {
    const group = conditionGroups.find((row) => row.id === groupId);
    const rule = templateId === "price_condition"
      ? makePriceConditionRule(options)
      : templateId
        ? makeMarketRuleFromTemplate(group?.stage || "entry", templateId)
        : makeStrategyRule(options);
    setConditionGroupRules(groupId, [...(group?.rules || []), rule]);
  };

  const removeConditionGroupRule = (groupId, index) => {
    const group = conditionGroups.find((row) => row.id === groupId);
    const rows = group?.rules || [];
    const next = rows.filter((_, rowIndex) => rowIndex !== index);
    setConditionGroupRules(groupId, next.length ? next : [makeStrategyRule(options)]);
  };

  const addConditionGroup = (stage) => {
    setBuilder((current) => {
      if (!current) return current;
      const groups = current.condition_groups || [];
      const group = makeStrategyGroup(stage, options, groups);
      setActiveGroupId(group.id);
      return { ...current, condition_groups: [...groups, group] };
    });
  };

  const save = () => {
    if (!builder || !strategyNameIsValid) {
      setError(strategyNameIsUnique
        ? "Save failed: enter a strategy name with at least 3 characters before saving."
        : "Save failed: choose a unique strategy name for this market.");
      return;
    }
    setSaving(true);
    setError("");
    const payloadToSave = withEntryExecutionEnabledFlag(payload, activeKey, marketKey, entryEnabled);
    saveStrategyProfile(serviceUrl, payloadToSave)
      .then((data) => {
        setPayload(data);
        setSavedAt(new Date().toLocaleTimeString());
        return saveStrategyBuilder(serviceUrl, { ...builder, name: strategyName, market: marketKey }, true).then((saved) => {
          setBuilder(saved);
          setStrategyLibrary((current) => [...current.filter((item) => item.id !== saved.id), saved]);
          return saved;
        });
      })
      .catch((e) => setError(`Save failed: live strategy service unavailable (${e})`))
      .finally(() => setSaving(false));
  };

  const runPreview = () => {
    setPreviewing(true);
    previewStrategyBuilder(serviceUrl)
      .then(setPreview)
      .catch((e) => setError(`Preview unavailable (${e})`))
      .finally(() => setPreviewing(false));
  };

  const engageKillSwitch = () => {
    engageLiveKillSwitch(serviceUrl).then(setLiveGuard).catch((e) => setError(`Kill switch update failed (${e})`));
  };

  const runHeartbeat = () => {
    setHeartbeatBusy(true);
    runLiveGuardHeartbeat(serviceUrl).then(setLiveGuard).catch((e) => setError(`Heartbeat failed (${e})`)).finally(() => setHeartbeatBusy(false));
  };

  const runStoredBacktest = () => {
    setBacktesting(true);
    backtestStrategyBuilder(serviceUrl, builder, "BTCUSD", backtestFillMode, backtestFundingBps).then(setBacktestReport).catch((e) => setError(`Backtest failed (${e})`)).finally(() => setBacktesting(false));
  };

  const runStoredReplay = (index = replayReport?.index ?? null) => {
    setReplaying(true);
    replayStrategyBuilder(serviceUrl, builder, "BTCUSD", index).then(setReplayReport).catch((e) => setError(`Replay failed (${e})`)).finally(() => setReplaying(false));
  };

  const runParameterCompare = () => {
    setComparing(true);
    compareStrategyBuilder(serviceUrl, builder, "BTCUSD", backtestFillMode, backtestFundingBps).then(setCompareReport).catch((e) => setError(`Compare failed (${e})`)).finally(() => setComparing(false));
  };

  const startPaperRunner = () => {
    setPaperControlBusy(true);
    startStrategyPaperRunner(serviceUrl).then(setPaperStatus).catch((e) => setError(`Paper start failed (${e})`)).finally(() => setPaperControlBusy(false));
  };

  const stopPaperRunner = () => {
    setPaperControlBusy(true);
    stopStrategyPaperRunner(serviceUrl).then(setPaperStatus).catch((e) => setError(`Paper stop failed (${e})`)).finally(() => setPaperControlBusy(false));
  };

  const initializeTestnet = () => {
    setTestnetBusy(true);
    initializeStrategyTestnet(serviceUrl, false).then(setTestnetStatus).catch((e) => setError(`Testnet init failed (${e})`)).finally(() => setTestnetBusy(false));
  };

  const approveLive = () => {
    approveLiveGuard(serviceUrl, approvalPhrase).then(setLiveGuard).catch((e) => setError(`Live approval failed (${e})`));
  };

  const cloneStrategy = () => {
    if (!builder) return;
    const newId = `${builder.id}_copy_${Date.now()}`;
    setBuilder({
      ...structuredClone(builder),
      id: newId,
      name: "",
      status: "draft",
      market: marketKey,
      execution: { ...(builder.execution || {}), mode: "paper", live_enabled: false },
    });
    setSavedAt("");
    setError("");
  };

  const createBlankStrategy = () => {
    const draft = {
      ...makeBlankStrategyDraft({ market: marketKey, options, source: builder }),
      id: `strategy_${Date.now()}`,
      name: "",
      status: "draft",
    };
    setBuilder(draft);
    setActiveGroupId(draft.condition_groups?.[0]?.id || "trend");
    setSavedAt("");
    setError("");
  };

  const exportStrategy = () => {
    if (!builder) return;
    const blob = new Blob([`${JSON.stringify(builder, null, 2)}\n`], { type: "application/json" });
    const href = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = href;
    link.download = `${builder.id || "strategy"}.json`;
    link.click();
    URL.revokeObjectURL(href);
  };

  const importStrategy = (file) => {
    if (!file) return;
    file.text().then((text) => JSON.parse(text)).then((strategy) => saveStrategyBuilder(serviceUrl, strategy, false)).then((created) => {
      setBuilder(created);
      setStrategyLibrary((current) => [...current.filter((item) => item.id !== created.id), created]);
    }).catch((e) => setError(`Import failed (${e})`));
  };

  const archiveStrategy = () => {
    if (!builder) return;
    archiveStrategyBuilder(serviceUrl, builder.id).then(() => {
      const remaining = strategyLibrary.filter((item) => item.id !== builder.id);
      setStrategyLibrary(remaining);
      setBuilder(remaining.find((item) => item.status !== "archived" && (item.market || "shared") === marketKey) || null);
    }).catch((e) => setError(`Archive failed (${e})`));
  };

  const createV2Draft = () => {
    if (!builder) return;
    migrateStrategyBuilderV2(serviceUrl, builder, false).then((created) => {
      setBuilder(created);
      setStrategyLibrary((current) => [...current.filter((item) => item.id !== created.id), created]);
    }).catch((e) => setError(`V2 migration failed (${e})`));
  };

  const applyTemplate = (templateId) => {
    setBuilder((current) => {
      const userDefinedName = current?.name || "";
      const next = applyStrategyTemplate(current, templateId);
      const firstGroup = next?.condition_groups?.[0]?.id;
      if (firstGroup) setActiveGroupId(firstGroup);
      return next ? { ...next, name: userDefinedName } : next;
    });
  };

  if (error && !payload) {
    return <div className="card"><div className="card-title">Strategy Profile</div><div className="alert-box alert-danger">{error}</div></div>;
  }
  if (!profile) {
    return <div className="card"><div className="card-title">Strategy Profile</div><div className="empty-state"><p>Loading strategy profile...</p></div></div>;
  }

  return (
    <StrategyStudio
      surface={surface}
      model={{
        builder,
        conditionGroups,
        indicatorCatalog,
        builderTimeframes,
        options,
        risk,
        exit,
        entry,
        preview,
        backtestReport,
        replayReport,
        compareReport,
        paperStatus,
        strategyLibrary,
        strategyTemplates,
        marketKey,
        activeGroupId,
        backtestFillMode,
        backtestFundingBps,
      }}
      actions={{
        updateBuilder: (patch) => setBuilder((current) => current ? { ...current, ...patch } : current),
        selectBuilder: (item) => {
          setBuilder(item);
          setActiveGroupId(item?.condition_groups?.[0]?.id || "trend");
          setSavedAt("");
        },
        createBlank: createBlankStrategy,
        clone: cloneStrategy,
        archive: archiveStrategy,
        export: exportStrategy,
        import: importStrategy,
        applyTemplate,
        setActiveGroupId,
        addGroup: addConditionGroup,
        addRule: addConditionGroupRule,
        deleteRule: removeConditionGroupRule,
        updateGroup: updateConditionGroup,
        updateRule: updateConditionGroupRule,
        updateRisk: (patch) => setNested("risk_limits", patch),
        updateExit: (patch) => setNested("exit_strategy", patch),
        save,
        preview: runPreview,
        runBacktest: runStoredBacktest,
        runReplay: runStoredReplay,
        runCompare: runParameterCompare,
        startPaper: startPaperRunner,
        stopPaper: stopPaperRunner,
        setBacktestFillMode,
        setBacktestFundingBps,
      }}
      status={{
        error,
        saving,
        previewing,
        backtesting,
        replaying,
        comparing,
        paperBusy: paperControlBusy,
        savedAt,
        previewStreamStatus,
      }}
    />
  );
}
