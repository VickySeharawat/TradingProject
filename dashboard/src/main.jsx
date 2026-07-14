import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { WorkstationShell } from "./features/workstation/WorkstationShell";
import { StrategyProfileEditor } from "./features/workstation/StrategyProfileController";
import { DecisionsPanel, OverviewPanel, PositionsPanel } from "./features/workstation/MarketPanels";
import "./styles.css";

const tradingApiHeaders = () => ({
  "Content-Type": "application/json",
  ...(import.meta.env.VITE_TRADING_API_TOKEN
    ? { "X-Trading-Project-Token": import.meta.env.VITE_TRADING_API_TOKEN }
    : {}),
});

function App() {
  return <Dashboard />;
}

function Dashboard() {
  const [clearingTrades, setClearingTrades] = useState(false);

  const clearPaperTrades = () => {
    const confirmed = window.confirm(
      "Clear all Delta paper trade journal rows and paper positions? The runner may create new rows again if it remains active.",
    );
    if (!confirmed) return;
    setClearingTrades(true);
    fetch("http://127.0.0.1:8766/paper-trades/clear", {
      method: "POST",
      headers: tradingApiHeaders(),
      body: JSON.stringify({}),
    })
      .then((response) => response.json().then((payload) => {
        if (!response.ok) throw new Error(payload.error || `Clear trades: ${response.status}`);
        return payload;
      }))
      .then(() => window.dispatchEvent(new Event("delta-paper-trades-cleared")))
      .catch((error) => window.alert(error.message))
      .finally(() => setClearingTrades(false));
  };

  return (
    <div className="app-shell">
      <DeltaCryptoPanel onClearPaperTrades={clearPaperTrades} clearingTrades={clearingTrades} />
    </div>
  );
}

function DeltaCryptoPanel({ onClearPaperTrades, clearingTrades = false }) {
  const [activeSection, setActiveSection] = useState("overview");
  const [health, setHealth] = useState(null);
  const [dashboard, setDashboard] = useState(null);
  const [error, setError] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(null);
  const [closingPositionId, setClosingPositionId] = useState("");
  const [reportRefreshing, setReportRefreshing] = useState(false);
  const serviceUnavailable =
    "Delta public stream service is offline. Run tools\\start_delta_stream_service.ps1 from the project terminal.";

  const refresh = () => {
    setRefreshing(true);
    Promise.all(
      ["health", "dashboard"].map((path) =>
        fetch(`http://127.0.0.1:8766/${path}`, { cache: "no-store" }).then((response) => {
          if (!response.ok) throw new Error(`Delta service: ${response.status}`);
          return response.json();
        }),
      ),
    )
      .then(([nextHealth, nextDashboard]) => {
        setHealth(nextHealth);
        setDashboard(nextDashboard);
        setError("");
        setLastUpdated(new Date().toLocaleTimeString());
      })
      .catch(() => setError(serviceUnavailable))
      .finally(() => setRefreshing(false));
  };

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    window.addEventListener("delta-paper-trades-cleared", refresh);
    return () => window.removeEventListener("delta-paper-trades-cleared", refresh);
  }, []);

  const refreshDecisionReport = () => {
    setReportRefreshing(true);
    return fetch("http://127.0.0.1:8766/decision-report/refresh", {
      method: "POST",
      headers: tradingApiHeaders(),
      body: JSON.stringify({ limit: 24 }),
    })
      .then((response) => response.json().then((payload) => {
        if (!response.ok) throw new Error(payload.error || `Decision report: ${response.status}`);
        return payload;
      }))
      .then((report) => setDashboard((current) => ({
        ...(current || {}),
        crypto_real_decision_report: report,
      })))
      .catch((requestError) => setError(requestError.message))
      .finally(() => setReportRefreshing(false));
  };

  const closePosition = (position) => {
    if (!window.confirm(`Exit paper position ${position.position_id}?`)) return;
    setClosingPositionId(position.position_id);
    fetch("http://127.0.0.1:8766/paper-position/close", {
      method: "POST",
      headers: tradingApiHeaders(),
      body: JSON.stringify({ position_id: position.position_id }),
    })
      .then((response) => response.json().then((payload) => {
        if (!response.ok) throw new Error(payload.error || `Manual exit: ${response.status}`);
        return payload;
      }))
      .then(refresh)
      .catch((requestError) => setError(requestError.message))
      .finally(() => setClosingPositionId(""));
  };

  const context = {
    overview: ["Overview", "Live paper-trading health and latest strategy activity"],
    strategies: ["Strategies", "Build, review, and version paper strategies"],
    "test-lab": ["Test Lab", "Backtest, replay, compare, and inspect evidence"],
    paper: ["Paper Trading", "Operate and monitor the immutable paper revision"],
    decisions: ["Decisions", "Review event-time evidence and configuration drift"],
    positions: ["Positions", "Manage open paper positions and performance history"],
  }[activeSection] || ["Trading Project", "Paper-only strategy workstation"];

  const contextActions = activeSection === "paper" ? (
    <button
      className="ws-button danger"
      type="button"
      onClick={onClearPaperTrades}
      disabled={clearingTrades}
    >
      {clearingTrades ? "Clearing…" : "Clear paper data"}
    </button>
  ) : null;

  return (
    <WorkstationShell
      activeTab={activeSection}
      contextActions={contextActions}
      contextTitle={context[0]}
      contextSubtitle={context[1]}
      health={health}
      lastUpdated={lastUpdated}
      market="Crypto"
      onRefresh={refresh}
      onTabChange={setActiveSection}
      refreshing={refreshing}
      runner={dashboard?.runner || {}}
    >
      {activeSection === "overview" ? (
        <OverviewPanel dashboard={dashboard} health={health} error={error} />
      ) : null}
      {activeSection === "strategies" ? (
        <StrategyProfileEditor serviceUrl="http://127.0.0.1:8766" market="crypto" surface="strategies" />
      ) : null}
      {activeSection === "test-lab" ? (
        <StrategyProfileEditor serviceUrl="http://127.0.0.1:8766" market="crypto" surface="test-lab" />
      ) : null}
      {activeSection === "paper" ? (
        <StrategyProfileEditor serviceUrl="http://127.0.0.1:8766" market="crypto" surface="paper" />
      ) : null}
      {activeSection === "decisions" ? (
        <DecisionsPanel
          report={dashboard?.crypto_real_decision_report}
          onRefresh={refreshDecisionReport}
          refreshing={reportRefreshing}
        />
      ) : null}
      {activeSection === "positions" ? (
        <PositionsPanel
          dashboard={dashboard}
          onClosePosition={closePosition}
          closingPositionId={closingPositionId}
        />
      ) : null}
    </WorkstationShell>
  );
}

const rootElement = document.getElementById("root");
if (rootElement) {
  createRoot(rootElement).render(<App />);
}

export { StrategyProfileEditor };
