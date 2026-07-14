export function jsonRequest(url, options = {}) {
  const token = import.meta.env.VITE_TRADING_API_TOKEN;
  const headers = token
    ? { ...(options.headers || {}), "X-Trading-Project-Token": token }
    : options.headers;
  return fetch(url, { ...options, headers }).then((response) => (
    response.ok
      ? response.json()
      : response.json().then((data) => Promise.reject(data.error || response.status))
  ));
}

export function loadStrategyProfile(serviceUrl) {
  return jsonRequest(`${serviceUrl}/strategy-profile`, { cache: "no-store" });
}

export function loadStrategyBuilder(serviceUrl) {
  return jsonRequest(`${serviceUrl}/strategy-builder`, { cache: "no-store" });
}

export function loadStrategyBuilders(serviceUrl) {
  return jsonRequest(`${serviceUrl}/strategy-builders`, { cache: "no-store" });
}

export function loadIndicatorRegistry(serviceUrl) {
  return jsonRequest(`${serviceUrl}/strategy-builder/indicators`, { cache: "no-store" });
}

export function loadStrategyBuilderSchema(serviceUrl) {
  return jsonRequest(`${serviceUrl}/strategy-builder/schema`, { cache: "no-store" });
}

export function loadStrategyTemplates(serviceUrl) {
  return jsonRequest(`${serviceUrl}/strategy-builder/templates`, { cache: "no-store" });
}

export function loadLiveGuard(serviceUrl) {
  return jsonRequest(`${serviceUrl}/live-guard`, { cache: "no-store" });
}

export function loadStrategyPaperStatus(serviceUrl) {
  return jsonRequest(`${serviceUrl}/strategy-builder/paper`, { cache: "no-store" });
}

export function loadStrategyTestnetStatus(serviceUrl) {
  return jsonRequest(`${serviceUrl}/strategy-builder/testnet`, { cache: "no-store" });
}

export function saveStrategyProfile(serviceUrl, payload) {
  return jsonRequest(`${serviceUrl}/strategy-profile`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function saveStrategyBuilder(serviceUrl, strategy, activate = true) {
  return jsonRequest(`${serviceUrl}/strategy-builder`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ strategy, activate }),
  });
}

export function previewStrategyBuilder(serviceUrl, body = {}) {
  return jsonRequest(`${serviceUrl}/strategy-builder/preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function replayStrategyBuilder(serviceUrl, strategy, symbol = "BTCUSD", index = null) {
  return jsonRequest(`${serviceUrl}/strategy-builder/replay`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ strategy, source: "stored_candles", symbol, index }),
  });
}

export function compareStrategyBuilder(serviceUrl, strategy, symbol = "BTCUSD", fillMode = "next_open", fundingBps = 0) {
  const fillModes = Array.from(new Set([fillMode, "worst"]));
  return jsonRequest(`${serviceUrl}/strategy-builder/compare`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      strategy,
      source: "stored_candles",
      symbol,
      fill_mode: fillMode,
      funding_bps: Number(fundingBps || 0),
      grid: { minimum_score: [50, 60, 70], fill_mode: fillModes },
    }),
  });
}

export function startStrategyPaperRunner(serviceUrl) {
  return jsonRequest(`${serviceUrl}/strategy-builder/paper/start`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
}

export function stopStrategyPaperRunner(serviceUrl) {
  return jsonRequest(`${serviceUrl}/strategy-builder/paper/stop`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
}

export function initializeStrategyTestnet(serviceUrl, authenticated = false) {
  return jsonRequest(`${serviceUrl}/strategy-builder/testnet/init`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ authenticated, base_url: "https://testnet.delta.exchange" }),
  });
}

export function startStrategyTestnet(serviceUrl, authenticated = false) {
  return jsonRequest(`${serviceUrl}/strategy-builder/testnet/start`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ authenticated, base_url: "https://testnet.delta.exchange" }),
  });
}

export function openStrategyBuilderPreviewStream(serviceUrl, symbol = "BTCUSD") {
  const url = new URL(`${serviceUrl}/strategy-builder/events`);
  url.searchParams.set("symbol", symbol);
  return new EventSource(url.toString());
}

export function backtestStrategyBuilder(serviceUrl, strategy, symbol = "BTCUSD", fillMode = "next_open", fundingBps = 0) {
  return jsonRequest(`${serviceUrl}/strategy-builder/backtest`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ strategy, source: "stored_candles", symbol, fill_mode: fillMode, funding_bps: Number(fundingBps || 0) }),
  });
}

export function walkForwardStrategyBuilder(serviceUrl, strategy, symbol = "BTCUSD", windowSize = 12, fillMode = "next_open", fundingBps = 0) {
  return jsonRequest(`${serviceUrl}/strategy-builder/walk-forward`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ strategy, source: "stored_candles", symbol, window_size: windowSize, fill_mode: fillMode, funding_bps: Number(fundingBps || 0) }),
  });
}

export function cloneStrategyBuilder(serviceUrl, sourceId, newId, name) {
  return jsonRequest(`${serviceUrl}/strategy-builder/clone`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ source_id: sourceId, new_id: newId, name }),
  });
}

export function archiveStrategyBuilder(serviceUrl, strategyId) {
  return jsonRequest(`${serviceUrl}/strategy-builder/archive`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ strategy_id: strategyId }),
  });
}

export function migrateStrategyBuilderV2(serviceUrl, strategy, activate = false) {
  return jsonRequest(`${serviceUrl}/strategy-builder/migrate-v2`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ strategy, activate }),
  });
}

export function engageLiveKillSwitch(serviceUrl) {
  return jsonRequest(`${serviceUrl}/live-guard/kill-switch`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ engaged: true, reason: "strategy_builder_operator" }),
  });
}

export function runLiveGuardHeartbeat(serviceUrl) {
  return jsonRequest(`${serviceUrl}/live-guard/heartbeat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
}

export function approveLiveGuard(serviceUrl, confirmation) {
  return jsonRequest(`${serviceUrl}/live-guard/operator-approval`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ approved: true, confirmation }),
  });
}
