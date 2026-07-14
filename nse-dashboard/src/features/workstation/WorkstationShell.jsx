import React from "react";
import {
  Activity,
  BarChart3,
  BookOpen,
  BriefcaseBusiness,
  FlaskConical,
  LayoutDashboard,
  RefreshCw,
  ShieldCheck,
  WalletCards,
} from "lucide-react";
import "./workstation.css";
import { handleTabListKeyDown } from "./tabNavigation";

export const PRIMARY_TABS = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "strategies", label: "Strategies", icon: BookOpen },
  { id: "test-lab", label: "Test Lab", icon: FlaskConical },
  { id: "paper", label: "Paper Trading", icon: Activity },
  { id: "decisions", label: "Decisions", icon: BarChart3 },
  { id: "positions", label: "Positions", icon: BriefcaseBusiness },
];

function StatusItem({ label, value, tone = "neutral" }) {
  return (
    <span className={`ws-status-item ${tone}`}>
      <small>{label}</small>
      <strong>{value}</strong>
    </span>
  );
}

export function WorkstationShell({
  activeTab,
  children,
  contextActions,
  contextSubtitle,
  contextTitle,
  health,
  lastUpdated,
  market = "Crypto",
  onRefresh,
  onTabChange,
  refreshing = false,
  runner,
}) {
  const streamLive = Boolean(health?.socket_open);
  const runnerActive = Boolean(runner?.active);
  return (
    <div className="ws-shell">
      <header className="ws-header">
        <div className="ws-brand" aria-label="Trading Project">
          <span className="ws-brand-mark">TP</span>
          <span>
            <strong>Trading Project</strong>
            <small>Strategy workstation</small>
          </span>
        </div>
        <div className="ws-header-center">
          <button className="ws-market" type="button" aria-label="Selected market">
            <WalletCards size={15} aria-hidden="true" />
            {market}
          </button>
          <span className="ws-paper-pill"><ShieldCheck size={14} aria-hidden="true" /> Paper only</span>
        </div>
        <div className="ws-status-cluster" aria-label="System status">
          <StatusItem label="Feed" value={streamLive ? "Live" : "Offline"} tone={streamLive ? "success" : "danger"} />
          <StatusItem label="Runner" value={runnerActive ? "Active" : "Stopped"} tone={runnerActive ? "success" : "neutral"} />
          <button className="ws-icon-button" type="button" onClick={onRefresh} disabled={refreshing} aria-label="Refresh dashboard">
            <RefreshCw size={16} className={refreshing ? "spin" : ""} />
          </button>
        </div>
      </header>

      <nav className="ws-primary-tabs" aria-label="Primary workspace" role="tablist" onKeyDown={(event) => handleTabListKeyDown(event, PRIMARY_TABS.map((item) => item.id), activeTab, onTabChange)}>
        {PRIMARY_TABS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={activeTab === id}
            tabIndex={activeTab === id ? 0 : -1}
            className={activeTab === id ? "active" : ""}
            onClick={() => onTabChange(id)}
          >
            <Icon size={16} aria-hidden="true" />
            <span>{label}</span>
          </button>
        ))}
      </nav>

      <section className="ws-context-bar">
        <div>
          <h1>{contextTitle}</h1>
          <p>{contextSubtitle}{lastUpdated ? ` · Updated ${lastUpdated}` : ""}</p>
        </div>
        <div className="ws-context-actions">{contextActions}</div>
      </section>

      <main className="ws-main" role="tabpanel">
        {children}
      </main>
    </div>
  );
}
