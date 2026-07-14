import React, { useCallback, useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { AlertTriangle, BarChart3, BookOpen, FlaskConical, ShieldCheck } from "lucide-react";
import { WorkstationShell } from "./features/workstation/WorkstationShell";
import { DecisionsPanel, OverviewPanel, PositionsPanel } from "./features/workstation/MarketPanels";
import { handleTabListKeyDown } from "./features/workstation/tabNavigation";
import "./styles.css";

const SERVICE_URL = "http://127.0.0.1:8765";
const PANEL_TABS = {
  strategies: ["Profile", "Rules", "Risk"],
  test: ["Research", "P&L", "Artifacts"],
  paper: ["Summary", "Risk", "Activity"],
};

function safeNumber(value) { const parsed = Number(value); return Number.isFinite(parsed) ? parsed : 0; }
function money(value) { return `₹${safeNumber(value).toLocaleString(undefined, { maximumFractionDigits: 2 })}`; }
function display(value) { return String(value ?? "—").replaceAll("_", " "); }

function LocalTabs({ label, active, items, onChange }) {
  return <nav className="nse-local-tabs" aria-label={label} role="tablist" onKeyDown={(event) => handleTabListKeyDown(event, items, active, onChange)}>{items.map((item) => <button key={item} type="button" role="tab" aria-selected={active === item} tabIndex={active === item ? 0 : -1} className={active === item ? "active" : ""} onClick={() => onChange(item)}>{item}</button>)}</nav>;
}

function Metric({ label, value, tone = "" }) {
  return <div className={`nse-metric ${tone}`}><small>{label}</small><strong>{value ?? "—"}</strong></div>;
}

function EmptyPanel({ title, message }) {
  return <section className="nse-empty-panel"><AlertTriangle size={24} /><h2>{title}</h2><p>{message}</p></section>;
}

function StrategiesPanel({ data }) {
  const [tab, setTab] = useState("Profile");
  const profilePayload = data?.strategy_profile || {};
  const profiles = profilePayload.profiles || {};
  const activeKey = profilePayload.active_profiles?.nse || profilePayload.active_profile;
  const profile = profiles[activeKey] || Object.values(profiles).find((item) => item.market === "nse") || Object.values(profiles)[0];
  const rules = profile?.trend_rules || [];
  const risk = profile?.risk_limits || {};
  return <section className="nse-tab-surface"><LocalTabs label="NSE strategy sections" active={tab} items={PANEL_TABS.strategies} onChange={setTab} /><div className="nse-tab-body">
    {tab === "Profile" ? <div className="nse-two-column"><article className="nse-card"><div className="nse-card-title"><BookOpen size={16} /> Active NSE profile</div><h2>{profile?.name || "No NSE profile"}</h2><p>{profile ? "This profile remains paper-only and is evaluated on completed market data." : "Start the local strategy service to load the NSE profile."}</p><div className="nse-metric-grid"><Metric label="Profile ID" value={activeKey} /><Metric label="Market" value={display(profile?.market || "nse")} /><Metric label="Minimum score" value={profile?.min_trend_score != null ? `${profile.min_trend_score}%` : "—"} /><Metric label="Entry gate" value={profile?.entry_gate_enabled ? "Enabled" : "Observe only"} tone={profile?.entry_gate_enabled ? "good" : "warn"} /></div></article><article className="nse-card"><div className="nse-card-title"><ShieldCheck size={16} /> Execution boundary</div><div className="nse-status-list"><span><small>Mode</small><strong>Paper only</strong></span><span><small>Live orders</small><strong>Blocked</strong></span><span><small>Configured rules</small><strong>{rules.length}</strong></span><span><small>Timeframes</small><strong>{(profile?.timeframes || []).join(", ") || "—"}</strong></span></div></article></div> : null}
    {tab === "Rules" ? <div className="nse-table"><div className="nse-table-head"><span>Rule</span><span>Timeframe</span><span>Indicator</span><span>Weight</span><span>Required</span></div><div className="nse-table-rows">{rules.slice(0, 6).map((rule) => <div key={rule.id}><span><strong>{rule.id}</strong><small>{rule.enabled === false ? "Disabled" : "Enabled"}</small></span><span>{rule.timeframe || "—"}</span><span>{display(rule.indicator)}</span><span>{rule.weight ?? "—"}</span><span>{rule.required ? "Yes" : "No"}</span></div>)}{!rules.length ? <p className="nse-empty-row">No strategy rules available.</p> : null}</div><footer>{rules.length} rules · maximum 6 shown</footer></div> : null}
    {tab === "Risk" ? <div className="nse-risk-grid"><Metric label="Loss per trade" value={money(risk.max_loss_per_trade)} /><Metric label="Daily loss" value={money(risk.max_daily_loss)} /><Metric label="Open risk" value={money(risk.max_open_risk)} /><Metric label="Open positions" value={risk.max_open_positions ?? "—"} /><Metric label="Trades per day" value={risk.max_trades_per_day ?? "—"} /><Metric label="Minimum R:R" value={risk.min_risk_reward ?? "—"} /></div> : null}
  </div></section>;
}

function TestLabPanel({ data }) {
  const [tab, setTab] = useState("Research");
  const research = data?.research_health || {};
  const pnl = data?.pnl_attribution || {};
  const artifacts = data?.artifacts || [];
  return <section className="nse-tab-surface"><LocalTabs label="NSE Test Lab sections" active={tab} items={PANEL_TABS.test} onChange={setTab} /><div className="nse-tab-body">
    {tab === "Research" ? <div className="nse-two-column"><article className="nse-card"><div className="nse-card-title"><FlaskConical size={16} /> Research health</div><div className="nse-metric-grid"><Metric label="Status" value={display(research.status || (research.available ? "available" : "unavailable"))} /><Metric label="Promotion" value={research.promotion_gate_passed ? "Passed" : "Blocked"} tone={research.promotion_gate_passed ? "good" : "warn"} /><Metric label="Model accuracy" value={research.model_accuracy != null ? `${research.model_accuracy}%` : "—"} /><Metric label="Decision influence" value={display(research.decision_influence || "none")} /></div></article><article className="nse-card"><div className="nse-card-title"><BarChart3 size={16} /> Validation note</div><p>Research output is advisory only. Promotion remains closed until out-of-sample, walk-forward, and forward-paper evidence all pass.</p><div className="nse-status-list"><span><small>Walk-forward</small><strong>{research.walk_forward?.stable ? "Stable" : "Not proven"}</strong></span><span><small>Drift</small><strong>{display(research.drift?.status || "unavailable")}</strong></span></div></article></div> : null}
    {tab === "P&L" ? <div className="nse-risk-grid"><Metric label="Realised P&L" value={money(pnl.total_realized_pnl)} /><Metric label="Closed trades" value={pnl.closed_trades ?? 0} /><Metric label="Linked trades" value={pnl.linked_trades ?? 0} /><Metric label="Unlinked trades" value={pnl.unlinked_trades ?? 0} /><Metric label="Basis" value={display(pnl.basis)} /><Metric label="Learning state" value={display(pnl.learning?.status || "pending")} /></div> : null}
    {tab === "Artifacts" ? <div className="nse-table"><div className="nse-table-head artifact"><span>Name</span><span>Type</span><span>Modified</span><span>Size</span></div><div className="nse-table-rows artifact">{artifacts.slice(0, 6).map((item) => <div key={item.path}><span><strong>{item.name}</strong><small>{item.path}</small></span><span>{display(item.type)}</span><span>{item.modified_at || "—"}</span><span>{safeNumber(item.size_bytes).toLocaleString()} B</span></div>)}{!artifacts.length ? <p className="nse-empty-row">No research artifacts found.</p> : null}</div><footer>{artifacts.length} artifacts · maximum 6 shown</footer></div> : null}
  </div></section>;
}

function PaperPanel({ data }) {
  const [tab, setTab] = useState("Summary");
  const journal = data?.journal || {};
  const positions = data?.positions || {};
  const risk = data?.session_risk || {};
  const latest = data?.latest_decision || {};
  return <section className="nse-tab-surface"><LocalTabs label="NSE paper trading sections" active={tab} items={PANEL_TABS.paper} onChange={setTab} /><div className="nse-tab-body">
    {tab === "Summary" ? <div className="nse-risk-grid"><Metric label="Decisions" value={journal.total ?? 0} /><Metric label="Accepted" value={journal.accepted ?? 0} tone="good" /><Metric label="Rejected" value={journal.rejected ?? 0} /><Metric label="Open positions" value={positions.open ?? 0} /><Metric label="Realised P&L" value={money(risk.realized_pnl)} tone={safeNumber(risk.realized_pnl) >= 0 ? "good" : "bad"} /><Metric label="Unrealised P&L" value={money(risk.unrealized_pnl)} tone={safeNumber(risk.unrealized_pnl) >= 0 ? "good" : "bad"} /></div> : null}
    {tab === "Risk" ? <div className="nse-two-column"><article className="nse-card"><div className="nse-card-title"><ShieldCheck size={16} /> Session risk</div><div className="nse-status-list"><span><small>Open risk</small><strong>{money(risk.open_risk)}</strong></span><span><small>Stop trading</small><strong>{risk.stop_trading ? "Yes" : "No"}</strong></span><span><small>Reason</small><strong>{display(risk.stop_reason || "none")}</strong></span></div></article><article className="nse-card"><div className="nse-card-title"><AlertTriangle size={16} /> Safety state</div><p>Paper execution is isolated from live broker order placement. Risk limits and data freshness must pass before any paper entry is recorded.</p></article></div> : null}
    {tab === "Activity" ? <article className="nse-card fill"><div className="nse-card-title"><BarChart3 size={16} /> Latest decision</div>{latest?.journal_id ? <div className="nse-detail-grid"><Metric label="Journal" value={latest.journal_id} /><Metric label="Symbol" value={latest.symbol} /><Metric label="Status" value={display(latest.status)} /><Metric label="Direction" value={display(latest.direction)} /><Metric label="Strategy" value={display(latest.strategy)} /><Metric label="Confidence" value={latest.confidence != null ? `${latest.confidence}%` : "—"} /></div> : <EmptyPanel title="No decision yet" message="The next evaluated paper decision will appear here." />}</article> : null}
  </div></section>;
}

function App() {
  const [activeTab, setActiveTab] = useState("overview");
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [closingPositionId, setClosingPositionId] = useState("");

  const refresh = useCallback(() => {
    setRefreshing(true);
    return fetch("/dashboard-data.json", { cache: "no-store" })
      .then((response) => response.ok ? response.json() : Promise.reject(new Error(`Dashboard data: ${response.status}`)))
      .then((payload) => { setData(payload); setError(""); })
      .catch((reason) => setError(String(reason.message || reason)))
      .finally(() => setRefreshing(false));
  }, []);

  useEffect(() => { refresh(); const timer = window.setInterval(refresh, 5000); return () => window.clearInterval(timer); }, [refresh]);

  const closePosition = useCallback((position) => {
    if (!position?.position_id || !window.confirm(`Exit paper position ${position.position_id}?`)) return;
    setClosingPositionId(position.position_id);
    fetch(`${SERVICE_URL}/paper-position/close`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ position_id: position.position_id, realized_pnl: safeNumber(position.unrealized_pnl) }) })
      .then((response) => response.ok ? response.json() : response.json().then((payload) => Promise.reject(new Error(payload.error || `Manual exit: ${response.status}`))))
      .then(refresh)
      .catch((reason) => setError(String(reason.message || reason)))
      .finally(() => setClosingPositionId(""));
  }, [refresh]);

  const report = data?.nse_decision_report || data?.crypto_real_decision_report || {};
  const dashboard = useMemo(() => ({ ...(data || {}), recent_decisions: report.decisions || (data?.latest_decision ? [data.latest_decision] : []), runner: { active: false } }), [data, report]);
  const titles = { overview: ["Overview", "NSE paper-market status and latest evidence"], strategies: ["Strategies", "Review the active NSE profile and safety limits"], "test-lab": ["Test Lab", "Research evidence remains separate from execution"], paper: ["Paper Trading", "Monitor paper decisions, risk, and activity"], decisions: ["Decisions", "Inspect recorded evidence and configuration drift"], positions: ["Positions", "Review open and historical paper positions"] };
  const [contextTitle, contextSubtitle] = titles[activeTab];

  let content;
  if (!data) content = <EmptyPanel title="NSE dashboard unavailable" message={error || "Loading dashboard data…"} />;
  else if (activeTab === "overview") content = <OverviewPanel dashboard={dashboard} health={{ socket_open: !error }} runner={{ active: false }} currency="₹" />;
  else if (activeTab === "strategies") content = <StrategiesPanel data={data} />;
  else if (activeTab === "test-lab") content = <TestLabPanel data={data} />;
  else if (activeTab === "paper") content = <PaperPanel data={data} />;
  else if (activeTab === "decisions") content = <DecisionsPanel report={report} onRefresh={refresh} refreshing={refreshing} />;
  else content = <PositionsPanel dashboard={dashboard} onClosePosition={closePosition} closingPositionId={closingPositionId} currency="₹" />;

  return <WorkstationShell activeTab={activeTab} onTabChange={setActiveTab} market="NSE" health={{ socket_open: !error && Boolean(data) }} runner={{ active: false }} contextTitle={contextTitle} contextSubtitle={contextSubtitle} lastUpdated={data?.generated_at ? new Date(data.generated_at).toLocaleTimeString() : ""} onRefresh={refresh} refreshing={refreshing}>{content}</WorkstationShell>;
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<App />);

export { App, StrategiesPanel, TestLabPanel, PaperPanel };
