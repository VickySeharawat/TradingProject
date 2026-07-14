import React, { useEffect, useMemo, useState } from "react";
import { AlertTriangle, ChevronLeft, ChevronRight, Search } from "lucide-react";
import "./marketPanels.css";
import { handleTabListKeyDown } from "./tabNavigation";

const safeNumber = (value) => Number.isFinite(Number(value)) ? Number(value) : 0;
const display = (value) => value === null || value === undefined || value === "" ? "—" : String(value);
const money = (value, currency = "$") => `${currency}${safeNumber(value).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;

function Metric({ label, value, tone = "neutral", hint }) {
  return <article className={`market-metric ${tone}`}><small>{label}</small><strong>{display(value)}</strong>{hint ? <em>{hint}</em> : null}</article>;
}

function usePage(rows, size = 6) {
  const [page, setPage] = useState(0);
  const pageCount = Math.max(1, Math.ceil(rows.length / size));
  useEffect(() => { if (page >= pageCount) setPage(pageCount - 1); }, [page, pageCount]);
  return { page, pageCount, setPage, rows: rows.slice(page * size, page * size + size) };
}

function Pager({ page, pageCount, onChange }) {
  return <div className="market-pager"><button type="button" onClick={() => onChange(Math.max(0, page - 1))} disabled={page === 0}><ChevronLeft size={14} /></button><span>{page + 1} / {pageCount}</span><button type="button" onClick={() => onChange(Math.min(pageCount - 1, page + 1))} disabled={page >= pageCount - 1}><ChevronRight size={14} /></button></div>;
}

export function OverviewPanel({ dashboard, health, error }) {
  const journal = dashboard?.journal || {};
  const positions = dashboard?.positions || {};
  const risk = dashboard?.session_risk || {};
  const runner = dashboard?.runner || {};
  const decisions = dashboard?.recent_decisions || [];
  const alerts = dashboard?.alerts || dashboard?.strategy_builder?.monitor?.alerts || [];
  const latest = dashboard?.latest_decision || decisions[0] || {};
  return (
    <section className="market-overview">
      <div className="market-metric-grid six">
        <Metric label="Paper decisions" value={journal.total || 0} />
        <Metric label="Accepted" value={journal.accepted || 0} tone={(journal.accepted || 0) > 0 ? "success" : "neutral"} />
        <Metric label="Open positions" value={positions.open || 0} />
        <Metric label="Total P&L" value={money(risk.total_pnl)} tone={safeNumber(risk.total_pnl) >= 0 ? "success" : "danger"} />
        <Metric label="Open risk" value={money(risk.open_risk)} />
        <Metric label="Runner" value={runner.active ? "Active" : "Stopped"} tone={runner.active ? "success" : "warning"} />
      </div>
      <div className="market-overview-grid">
        <article className="market-panel decision-focus">
          <div className="market-panel-heading"><div><small>Latest strategy decision</small><h2>{latest.decision || latest.action || "Waiting for evidence"}</h2></div><span className={`market-state ${latest.passed || latest.approved ? "success" : "warning"}`}>{latest.execution_blocked === false ? "ELIGIBLE" : "LOCKED"}</span></div>
          <p>{latest.reason || latest.reasons?.[0] || "The system will remain fail-closed until fresh completed-candle evidence is available."}</p>
          <div className="market-mini-grid"><Metric label="Symbol" value={latest.symbol} /><Metric label="Direction" value={latest.direction} /><Metric label="Score" value={latest.strategy_score !== undefined ? `${safeNumber(latest.strategy_score)}%` : "—"} /><Metric label="Evidence" value={latest.evidence_source_timestamp ? "Recorded" : "Waiting"} /></div>
        </article>
        <article className="market-panel system-health">
          <div className="market-panel-heading"><div><small>System health</small><h2>{health?.socket_open ? "Market feed connected" : "Market feed offline"}</h2></div><span className={`market-state ${health?.socket_open ? "success" : "danger"}`}>{health?.socket_open ? "LIVE" : "OFFLINE"}</span></div>
          <div className="market-health-list">
            <span><small>Public stream</small><strong>{health?.socket_open ? "Connected" : "Unavailable"}</strong></span>
            <span><small>Paper runner</small><strong>{runner.active ? "Running" : "Stopped"}</strong></span>
            <span><small>Execution mode</small><strong>Paper only</strong></span>
            <span><small>Last service error</small><strong>{error || "None"}</strong></span>
          </div>
        </article>
        <article className="market-panel recent-list">
          <div className="market-panel-heading"><div><small>Recent decisions</small><h2>Decision activity</h2></div><span>{decisions.length}</span></div>
          <div className="market-compact-list">
            {decisions.slice(0, 5).map((item, index) => <span key={item.journal_id || index}><strong>{item.symbol || "BTCUSD"}</strong><small>{item.decision || item.status || "BLOCKED"}</small><em>{item.reason || item.reasons?.[0] || "No reason recorded"}</em></span>)}
            {!decisions.length ? <div className="market-empty">No decisions recorded.</div> : null}
          </div>
        </article>
        <article className="market-panel recent-list">
          <div className="market-panel-heading"><div><small>Alerts</small><h2>Needs attention</h2></div><span>{alerts.length}</span></div>
          <div className="market-compact-list alerts">
            {alerts.slice(0, 5).map((item, index) => <span key={item.id || index}><AlertTriangle size={14} /><strong>{item.code || item.severity || "Alert"}</strong><em>{item.message || item.reason || "Review required"}</em></span>)}
            {!alerts.length ? <div className="market-empty">No active alerts.</div> : null}
          </div>
        </article>
      </div>
    </section>
  );
}

export function DecisionsPanel({ report, refreshing, onRefresh }) {
  const [tab, setTab] = useState("Timeline");
  const [query, setQuery] = useState("");
  const decisions = report?.decisions || [];
  const filtered = decisions.filter((item) => `${item.symbol} ${item.journal_id} ${item.validation_status} ${item.actual_status}`.toLowerCase().includes(query.toLowerCase()));
  const paged = usePage(filtered, 6);
  const [selectedId, setSelectedId] = useState("");
  const selected = filtered.find((item) => (item.journal_id || item.id) === selectedId) || filtered[0] || null;
  const summary = report?.summary || {};
  const evidence = selected?.indicator_rows || selected?.builder_groups?.flatMap((group) => group.rules || []) || [];
  const evidencePage = usePage(evidence, 5);
  return (
    <section className="decision-workbench">
      <nav className="market-tabs" role="tablist" aria-label="Decision sections" onKeyDown={(event) => handleTabListKeyDown(event, ["Summary", "Timeline", "Evidence", "Drift"], tab, setTab)}>{["Summary", "Timeline", "Evidence", "Drift"].map((item) => <button key={item} type="button" role="tab" aria-selected={tab === item} tabIndex={tab === item ? 0 : -1} className={tab === item ? "active" : ""} onClick={() => setTab(item)}>{item}</button>)}</nav>
      <div className="decision-body">
        {tab === "Summary" ? <div className="decision-summary"><div className="market-metric-grid five"><Metric label="Checked" value={summary.decisions_checked || decisions.length} /><Metric label="Evidence rows" value={summary.strategy_evidence_rows || 0} /><Metric label="Evidence gaps" value={summary.evidence_gaps || 0} tone={summary.evidence_gaps ? "danger" : "success"} /><Metric label="Config drifts" value={summary.configuration_drifts || 0} tone={summary.configuration_drifts ? "warning" : "success"} /><Metric label="Status" value={summary.status || "waiting"} /></div><div className="market-panel fill"><div className="market-panel-heading"><div><small>Validation posture</small><h2>Event-time evidence first</h2></div><button className="ws-button" type="button" onClick={onRefresh} disabled={refreshing}>{refreshing ? "Refreshing…" : "Test latest data"}</button></div><p>Each decision is reviewed against its recorded strategy fingerprint and event-time indicator evidence. Current-configuration drift is labelled rather than rewriting history.</p></div></div>
        : tab === "Timeline" ? <div className="decision-split"><div className="decision-table"><div className="decision-toolbar"><div><Search size={14} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search decisions" /></div><button className="ws-button" type="button" onClick={onRefresh} disabled={refreshing}>{refreshing ? "Refreshing…" : "Refresh"}</button></div><div className="decision-head"><span>Decision</span><span>Status</span><span>Direction</span><span>Time</span></div><div className="decision-rows">{paged.rows.map((item, index) => { const id = item.journal_id || item.id || index; return <button key={id} type="button" className={selected === item ? "active" : ""} onClick={() => setSelectedId(id)}><span><strong>{item.symbol || "BTCUSD"}</strong><small>{item.journal_id || item.id}</small></span><span>{item.validation_status || item.actual_status || "—"}</span><span>{item.actual_direction || item.builder_direction || "—"}</span><span>{item.timestamp || "—"}</span></button>; })}{!paged.rows.length ? <div className="market-empty">No decisions found.</div> : null}</div><div className="market-list-footer"><span>{filtered.length} decisions</span><Pager page={paged.page} pageCount={paged.pageCount} onChange={paged.setPage} /></div></div><DecisionDetail decision={selected} /></div>
        : tab === "Evidence" ? <div className="evidence-table"><div className="evidence-head"><span>Rule</span><span>Indicator</span><span>Observed</span><span>Status</span><span>Reason</span></div><div className="evidence-rows">{evidencePage.rows.map((row, index) => <div key={row.rule_id || row.id || index}><span>{row.rule_id || row.id || "—"}</span><span>{row.indicator || row.actual?.indicator || "—"}</span><span>{row.direction || row.actual?.direction || row.value || "—"}</span><span className={row.passed || row.status === "ok" ? "good" : "bad"}>{row.passed || row.status === "ok" ? "PASS" : "BLOCK"}</span><span>{row.reason || "—"}</span></div>)}</div><div className="market-list-footer"><span>{evidence.length} evidence rows</span><Pager page={evidencePage.page} pageCount={evidencePage.pageCount} onChange={evidencePage.setPage} /></div></div>
        : <div className="drift-grid"><Metric label="Configuration drifts" value={summary.configuration_drifts || 0} tone={summary.configuration_drifts ? "warning" : "success"} /><Metric label="Direction mismatches" value={decisions.filter((item) => item.direction_ok === false).length} /><Metric label="Strategy mismatches" value={decisions.filter((item) => item.strategy_ok === false).length} /><Metric label="Evidence gaps" value={summary.evidence_gaps || 0} /><div className="market-panel fill"><h2>Drift interpretation</h2><p>Current configuration changes must never alter the event-time record. A drift is a review signal, not permission to overwrite recorded evidence.</p></div></div>}
      </div>
    </section>
  );
}

function DecisionDetail({ decision }) {
  if (!decision) return <aside className="decision-detail"><div className="market-empty">Select a decision.</div></aside>;
  return <aside className="decision-detail"><div className="market-panel-heading"><div><small>Selected decision</small><h2>{decision.journal_id || decision.id}</h2></div><span className={`market-state ${decision.validation_status === "VALID" ? "success" : "warning"}`}>{decision.validation_status || decision.actual_status || "REVIEW"}</span></div><p>{decision.findings?.[0] || decision.builder_reasons?.[0] || decision.reason || "No decision note recorded."}</p><div className="decision-detail-grid"><Metric label="Symbol" value={decision.symbol} /><Metric label="Recorded direction" value={decision.actual_direction} /><Metric label="Recomputed" value={decision.recomputed_direction} /><Metric label="Fingerprint" value={decision.strategy_fingerprint?.slice(0, 12)} /><Metric label="Order created" value={decision.actual_order_created ? "Yes" : "No"} /><Metric label="Evidence time" value={decision.evidence_source_timestamp} /></div></aside>;
}

export function PositionsPanel({ dashboard, onClosePosition, closingPositionId }) {
  const [tab, setTab] = useState("Open");
  const positions = dashboard?.mtm?.positions || [];
  const history = dashboard?.paper_positions || [];
  const rows = tab === "Open" ? positions : tab === "History" ? history : history.filter((item) => safeNumber(item.realized_pnl) !== 0);
  const paged = usePage(rows, 6);
  const [selectedId, setSelectedId] = useState("");
  const selected = rows.find((item) => (item.position_id || item.id) === selectedId) || rows[0] || null;
  const currency = "$";
  return <section className="positions-workbench"><nav className="market-tabs" role="tablist" aria-label="Position sections" onKeyDown={(event) => handleTabListKeyDown(event, ["Open", "History", "P&L"], tab, setTab)}>{["Open", "History", "P&L"].map((item) => <button key={item} type="button" role="tab" aria-selected={tab === item} tabIndex={tab === item ? 0 : -1} className={tab === item ? "active" : ""} onClick={() => setTab(item)}>{item}</button>)}</nav><div className="positions-body"><div className="positions-table"><div className="positions-head"><span>Symbol</span><span>Side</span><span>Quantity</span><span>Entry</span><span>P&L</span></div><div className="positions-rows">{paged.rows.map((item, index) => { const id = item.position_id || item.id || index; return <button key={id} type="button" className={selected === item ? "active" : ""} onClick={() => setSelectedId(id)}><span><strong>{item.symbol || "—"}</strong><small>{item.position_id || item.id}</small></span><span>{item.side || item.direction || "—"}</span><span>{item.quantity || item.size || "—"}</span><span>{money(item.entry_price, currency)}</span><span className={safeNumber(item.unrealized_pnl ?? item.realized_pnl) >= 0 ? "good" : "bad"}>{money(item.unrealized_pnl ?? item.realized_pnl, currency)}</span></button>; })}{!paged.rows.length ? <div className="market-empty">No {tab.toLowerCase()} positions.</div> : null}</div><div className="market-list-footer"><span>{rows.length} records</span><Pager page={paged.page} pageCount={paged.pageCount} onChange={paged.setPage} /></div></div><aside className="position-detail">{selected ? <><div className="market-panel-heading"><div><small>Position detail</small><h2>{selected.symbol}</h2></div><span className={`market-state ${safeNumber(selected.unrealized_pnl ?? selected.realized_pnl) >= 0 ? "success" : "danger"}`}>{display(selected.status || "OPEN")}</span></div><div className="position-detail-grid"><Metric label="Position ID" value={selected.position_id || selected.id} /><Metric label="Side" value={selected.side || selected.direction} /><Metric label="Quantity" value={selected.quantity || selected.size} /><Metric label="Entry price" value={money(selected.entry_price, currency)} /><Metric label="Mark price" value={money(selected.mark_price || selected.current_price, currency)} /><Metric label="P&L" value={money(selected.unrealized_pnl ?? selected.realized_pnl, currency)} tone={safeNumber(selected.unrealized_pnl ?? selected.realized_pnl) >= 0 ? "success" : "danger"} /></div>{tab === "Open" ? <button className="ws-button danger" type="button" onClick={() => onClosePosition(selected)} disabled={closingPositionId === selected.position_id}>{closingPositionId === selected.position_id ? "Closing…" : "Close paper position"}</button> : null}</> : <div className="market-empty">Select a position.</div>}</aside></div></section>;
}
