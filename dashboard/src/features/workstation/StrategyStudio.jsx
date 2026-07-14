import React, { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  Download,
  FilePlus2,
  FlaskConical,
  PauseCircle,
  PlayCircle,
  Plus,
  Save,
  Search,
  ShieldCheck,
  Trash2,
  Upload,
  XCircle,
} from "lucide-react";
import "./strategyStudio.css";
import { handleTabListKeyDown } from "./tabNavigation";

const BUILDER_STEPS = ["Basics", "Filters", "Entry", "Risk", "Exit", "Review"];
const TEST_TABS = ["Overview", "Backtest", "Replay", "Compare", "Evidence"];
const PAPER_TABS = ["Summary", "Positions", "Decisions", "Performance", "Alerts"];
const LIBRARY_TABS = ["Library", "Templates", "Indicators", "Archived"];

function finite(value, fallback = 0) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function text(value, fallback = "—") {
  if (value === null || value === undefined || value === "") return fallback;
  return String(value);
}

function sentenceForRule(rule = {}) {
  if (rule.label) return rule.label;
  if (rule.type === "market_condition") {
    return `${text(rule.metric, "Market metric")} ${text(rule.operator, "meets")} ${text(rule.value, "target")}`;
  }
  if (rule.type === "price_condition") {
    return `${text(rule.timeframe, "Current")} price ${text(rule.operator, "compares with")} ${text(rule.reference, "reference")}`;
  }
  const indicator = text(rule.indicator, "Indicator").replaceAll("_", " ");
  const operator = text(rule.operator, "supports direction").replaceAll("_", " ");
  const target = rule.value === undefined ? "" : ` ${rule.value}`;
  return `${text(rule.timeframe, "Current")} ${indicator} ${operator}${target}`;
}

function usePagination(items, pageSize) {
  const [page, setPage] = useState(0);
  const pageCount = Math.max(1, Math.ceil(items.length / pageSize));
  useEffect(() => {
    if (page >= pageCount) setPage(pageCount - 1);
  }, [page, pageCount]);
  return {
    page,
    pageCount,
    setPage,
    rows: items.slice(page * pageSize, page * pageSize + pageSize),
  };
}

function LocalTabs({ active, items, onChange, label }) {
  return (
    <nav className="studio-tabs" aria-label={label} role="tablist" onKeyDown={(event) => handleTabListKeyDown(event, items, active, onChange)}>
      {items.map((item) => (
        <button
          key={item}
          type="button"
          role="tab"
          aria-selected={active === item}
          tabIndex={active === item ? 0 : -1}
          className={active === item ? "active" : ""}
          onClick={() => onChange(item)}
        >
          {item}
        </button>
      ))}
    </nav>
  );
}

function Pager({ page, pageCount, onChange }) {
  return (
    <div className="studio-pager" aria-label="Pagination">
      <button type="button" onClick={() => onChange(Math.max(0, page - 1))} disabled={page === 0} aria-label="Previous page"><ChevronLeft size={15} /></button>
      <span>{page + 1} / {pageCount}</span>
      <button type="button" onClick={() => onChange(Math.min(pageCount - 1, page + 1))} disabled={page >= pageCount - 1} aria-label="Next page"><ChevronRight size={15} /></button>
    </div>
  );
}

function Metric({ label, value, tone = "neutral", detail }) {
  return (
    <div className={`studio-metric ${tone}`}>
      <small>{label}</small>
      <strong>{text(value)}</strong>
      {detail ? <em>{detail}</em> : null}
    </div>
  );
}

function Field({ label, children, hint }) {
  return (
    <label className="studio-field">
      <span>{label}</span>
      {children}
      {hint ? <small>{hint}</small> : null}
    </label>
  );
}

function BuilderBasics({ builder, marketKey, options, onBuilderChange }) {
  const timeframes = options?.timeframes || ["1m", "5m", "15m"];
  const symbols = Array.isArray(builder?.symbols) ? builder.symbols : [];
  const primaryTimeframe = builder?.primary_timeframe || timeframes[0] || "5m";
  return (
    <section className="studio-form-screen" aria-label="Strategy basics">
      <div className="studio-section-heading">
        <div><small>Step 1</small><h2>Strategy basics</h2><p>Define the market, instrument, direction, timeframe, and session.</p></div>
        <span className="studio-safe-chip"><ShieldCheck size={14} /> Paper only</span>
      </div>
      <div className="studio-form-grid two-column">
        <Field label="Strategy name">
          <input value={builder?.name || ""} onChange={(event) => onBuilderChange({ name: event.target.value })} placeholder="BANKNIFTY Trend Pullback" />
        </Field>
        <Field label="Market">
          <select value={builder?.market || marketKey} onChange={(event) => onBuilderChange({ market: event.target.value })}>
            <option value="crypto">Crypto</option><option value="nse">NSE</option><option value="shared">Shared</option>
          </select>
        </Field>
        <Field label="Instrument" hint="Comma separated symbols are supported.">
          <input value={symbols.join(", ")} onChange={(event) => onBuilderChange({ symbols: event.target.value.split(",").map((item) => item.trim()).filter(Boolean) })} placeholder="BTCUSD" />
        </Field>
        <Field label="Primary timeframe">
          <select value={primaryTimeframe} onChange={(event) => onBuilderChange({ primary_timeframe: event.target.value })}>
            {timeframes.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
        </Field>
        <Field label="Direction">
          <select value={builder?.direction || "both"} onChange={(event) => onBuilderChange({ direction: event.target.value })}>
            <option value="both">Long and short</option><option value="long">Long only</option><option value="short">Short only</option>
          </select>
        </Field>
        <Field label="Trading session">
          <div className="studio-inline-fields">
            <input aria-label="Session start" type="time" value={builder?.session?.start || "09:20"} onChange={(event) => onBuilderChange({ session: { ...(builder?.session || {}), start: event.target.value } })} />
            <span>to</span>
            <input aria-label="Session end" type="time" value={builder?.session?.end || "15:10"} onChange={(event) => onBuilderChange({ session: { ...(builder?.session || {}), end: event.target.value } })} />
          </div>
        </Field>
      </div>
    </section>
  );
}

function stageMatches(group, mode) {
  const stage = String(group?.stage || (group?.id === "trend" ? "entry" : "")).toLowerCase();
  if (mode === "filters") return ["filter", "filters", "avoid", "safety"].includes(stage);
  return ["entry", "trigger", "setup", ""].includes(stage) || group?.id === "trend";
}

function RuleEditor({
  group,
  rule,
  ruleIndex,
  indicatorCatalog,
  timeframes,
  onUpdateGroup,
  onUpdateRule,
  onDeleteRule,
}) {
  if (!group || !rule) {
    return <div className="studio-empty"><div><Search size={28} /><h3>Select a rule</h3><p>Choose a condition from the left to edit it.</p></div></div>;
  }
  const indicators = indicatorCatalog?.length ? indicatorCatalog : [];
  return (
    <div className="studio-editor-pane">
      <div className="studio-editor-heading">
        <div><small>{group.label || group.id}</small><h3>Edit condition</h3></div>
        <button className="studio-icon danger" type="button" onClick={() => onDeleteRule(group.id, ruleIndex)} aria-label="Delete rule"><Trash2 size={15} /></button>
      </div>
      <div className="studio-editor-form">
        <Field label="Condition type">
          <select value={rule.type || "indicator_condition"} onChange={(event) => onUpdateRule(group.id, ruleIndex, { type: event.target.value })}>
            <option value="indicator_condition">Indicator</option><option value="price_condition">Price</option><option value="market_condition">Market</option><option value="time_condition">Time</option>
          </select>
        </Field>
        <Field label="Readable label">
          <input value={rule.label || ""} onChange={(event) => onUpdateRule(group.id, ruleIndex, { label: event.target.value })} placeholder={sentenceForRule(rule)} />
        </Field>
        <div className="studio-form-grid two-column compact">
          <Field label="Timeframe">
            <select value={rule.timeframe || timeframes?.[0] || "5m"} onChange={(event) => onUpdateRule(group.id, ruleIndex, { timeframe: event.target.value })}>
              {(timeframes || ["1m", "5m", "15m"]).map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </Field>
          <Field label="Indicator">
            <select value={rule.indicator || indicators[0]?.id || "ema_9_21"} onChange={(event) => onUpdateRule(group.id, ruleIndex, { indicator: event.target.value })}>
              {indicators.map((item) => <option key={item.id} value={item.id}>{item.label || item.id}</option>)}
              {!indicators.length ? <option value="ema_9_21">EMA 9 / 21</option> : null}
            </select>
          </Field>
          <Field label="Operator">
            <select value={rule.operator || "supports_direction"} onChange={(event) => onUpdateRule(group.id, ruleIndex, { operator: event.target.value })}>
              <option value="supports_direction">Supports direction</option><option value="greater_than">Greater than</option><option value="less_than">Less than</option><option value="crosses_above">Crosses above</option><option value="crosses_below">Crosses below</option><option value="between">Between</option>
            </select>
          </Field>
          <Field label="Target value">
            <input type="number" value={rule.value ?? ""} onChange={(event) => onUpdateRule(group.id, ruleIndex, { value: event.target.value === "" ? null : finite(event.target.value) })} placeholder="35" />
          </Field>
          <Field label="Weight">
            <input type="number" min="0" max="100" value={rule.weight ?? 0} onChange={(event) => onUpdateRule(group.id, ruleIndex, { weight: finite(event.target.value) })} />
          </Field>
          <Field label="Group score">
            <input type="number" min="0" max="100" value={group.minimum_score ?? 0} onChange={(event) => onUpdateGroup(group.id, { minimum_score: finite(event.target.value) })} />
          </Field>
        </div>
        <div className="studio-check-row">
          <label><input type="checkbox" checked={rule.enabled !== false} onChange={(event) => onUpdateRule(group.id, ruleIndex, { enabled: event.target.checked })} /> Enabled</label>
          <label><input type="checkbox" checked={rule.required === true} onChange={(event) => onUpdateRule(group.id, ruleIndex, { required: event.target.checked })} /> Required</label>
        </div>
      </div>
    </div>
  );
}

function RuleBuilder({
  mode,
  conditionGroups,
  activeGroupId,
  onActiveGroupChange,
  indicatorCatalog,
  timeframes,
  onAddGroup,
  onAddRule,
  onDeleteRule,
  onUpdateGroup,
  onUpdateRule,
}) {
  const groups = conditionGroups.filter((group) => stageMatches(group, mode));
  const safeGroups = groups.length ? groups : conditionGroups.slice(0, 1);
  const activeGroup = safeGroups.find((group) => group.id === activeGroupId) || safeGroups[0];
  const rules = activeGroup?.rules || [];
  const [selectedRuleIndex, setSelectedRuleIndex] = useState(0);
  const paged = usePagination(rules, 5);
  useEffect(() => {
    if (selectedRuleIndex >= rules.length) setSelectedRuleIndex(Math.max(0, rules.length - 1));
  }, [rules.length, selectedRuleIndex]);
  const selectedRule = rules[selectedRuleIndex] || null;

  return (
    <section className="studio-rule-screen" aria-label={mode === "filters" ? "Market filters" : "Entry conditions"}>
      <aside className="studio-rule-list-pane">
        <div className="studio-pane-heading">
          <div><small>{mode === "filters" ? "Allowed market" : "Trade trigger"}</small><h2>{mode === "filters" ? "Filters" : "Entry rules"}</h2></div>
          <button className="studio-icon" type="button" onClick={() => onAddGroup(mode === "filters" ? "filter" : "entry")} aria-label="Add group"><Plus size={16} /></button>
        </div>
        <div className="studio-group-tabs" role="tablist" aria-label="Condition groups" onKeyDown={(event) => handleTabListKeyDown(event, safeGroups.slice(0, 4).map((group) => group.id), activeGroup?.id, (id) => { onActiveGroupChange(id); setSelectedRuleIndex(0); paged.setPage(0); })}>
          {safeGroups.slice(0, 4).map((group) => (
            <button key={group.id} type="button" role="tab" aria-selected={group.id === activeGroup?.id} tabIndex={group.id === activeGroup?.id ? 0 : -1} className={group.id === activeGroup?.id ? "active" : ""} onClick={() => { onActiveGroupChange(group.id); setSelectedRuleIndex(0); paged.setPage(0); }}>
              {group.label || group.id}<span>{group.rules?.length || 0}</span>
            </button>
          ))}
        </div>
        <div className="studio-rule-cards">
          {paged.rows.map((rule, localIndex) => {
            const absoluteIndex = paged.page * 5 + localIndex;
            return (
              <button key={rule.id || absoluteIndex} type="button" className={absoluteIndex === selectedRuleIndex ? "active" : ""} onClick={() => setSelectedRuleIndex(absoluteIndex)}>
                <span className={`studio-rule-state ${rule.enabled === false ? "off" : rule.required ? "required" : "on"}`}>{rule.enabled === false ? "Off" : rule.required ? "Req" : "On"}</span>
                <span><strong>{sentenceForRule(rule)}</strong><small>{rule.weight ?? 0}% weight · {rule.timeframe || "current"}</small></span>
              </button>
            );
          })}
          {!rules.length ? <div className="studio-empty compact"><p>No conditions in this group.</p></div> : null}
        </div>
        <div className="studio-list-footer">
          <button className="ws-button" type="button" onClick={() => onAddRule(activeGroup?.id)} disabled={!activeGroup}><Plus size={14} /> Add condition</button>
          <Pager page={paged.page} pageCount={paged.pageCount} onChange={paged.setPage} />
        </div>
      </aside>
      <RuleEditor
        group={activeGroup}
        rule={selectedRule}
        ruleIndex={selectedRuleIndex}
        indicatorCatalog={indicatorCatalog}
        timeframes={timeframes}
        onUpdateGroup={onUpdateGroup}
        onUpdateRule={onUpdateRule}
        onDeleteRule={onDeleteRule}
      />
    </section>
  );
}

function RiskScreen({ risk, onRiskChange }) {
  const fields = [
    ["max_loss_per_trade", "Risk per trade", "₹"],
    ["max_daily_loss", "Maximum daily loss", "₹"],
    ["max_open_positions", "Maximum open positions", ""],
    ["max_positions_per_symbol", "Positions per symbol", ""],
    ["max_open_risk", "Maximum open risk", "₹"],
    ["max_trades_per_day", "Trades per day", ""],
    ["min_risk_reward", "Minimum risk/reward", "R"],
    ["max_stale_data_seconds", "Maximum data age", "sec"],
  ];
  return (
    <section className="studio-risk-screen">
      <div className="studio-section-heading"><div><small>Step 4</small><h2>Risk and safety</h2><p>Set account limits and fail-closed execution boundaries.</p></div></div>
      <div className="studio-split-cards">
        <div className="studio-config-card">
          <h3>Position limits</h3>
          <div className="studio-form-grid two-column compact">
            {fields.slice(0, 4).map(([key, label, suffix]) => (
              <Field key={key} label={label}>
                <div className="studio-suffix-field"><input type="number" min="0" value={risk?.[key] ?? 0} onChange={(event) => onRiskChange({ [key]: finite(event.target.value) })} /><span>{suffix}</span></div>
              </Field>
            ))}
          </div>
        </div>
        <div className="studio-config-card">
          <h3>Account safeguards</h3>
          <div className="studio-form-grid two-column compact">
            {fields.slice(4).map(([key, label, suffix]) => (
              <Field key={key} label={label}>
                <div className="studio-suffix-field"><input type="number" min="0" value={risk?.[key] ?? 0} onChange={(event) => onRiskChange({ [key]: finite(event.target.value) })} /><span>{suffix}</span></div>
              </Field>
            ))}
          </div>
        </div>
      </div>
      <div className="studio-risk-summary">
        <Metric label="Per trade" value={`₹${finite(risk?.max_loss_per_trade).toLocaleString()}`} />
        <Metric label="Daily loss" value={`₹${finite(risk?.max_daily_loss).toLocaleString()}`} tone={finite(risk?.max_daily_loss) < finite(risk?.max_loss_per_trade) ? "danger" : "success"} />
        <Metric label="Open risk" value={`₹${finite(risk?.max_open_risk).toLocaleString()}`} />
        <Metric label="Minimum R:R" value={`${finite(risk?.min_risk_reward, 1.5)}R`} />
      </div>
    </section>
  );
}

function ExitScreen({ exit, onExitChange }) {
  const [tab, setTab] = useState("Target");
  return (
    <section className="studio-exit-screen">
      <div className="studio-section-heading"><div><small>Step 5</small><h2>Exit plan</h2><p>Configure target, protection, and forced-exit rules.</p></div></div>
      <LocalTabs active={tab} items={["Target", "Protection", "Forced Exit"]} onChange={setTab} label="Exit configuration" />
      <div className="studio-config-card fill">
        {tab === "Target" ? (
          <div className="studio-form-grid two-column">
            <Field label="Exit strategy"><select value={exit?.name || "fixed"} onChange={(event) => onExitChange({ name: event.target.value })}><option value="fixed">Fixed target</option><option value="atr_trailing">ATR trailing</option><option value="supertrend_reversal">Supertrend reversal</option><option value="ema_reversal">EMA reversal</option></select></Field>
            <Field label="Timeframe"><select value={exit?.timeframe || "5m"} onChange={(event) => onExitChange({ timeframe: event.target.value })}><option>1m</option><option>5m</option><option>15m</option></select></Field>
            <Field label="Reward mode"><select value={exit?.risk_reward_mode || "fixed"} onChange={(event) => onExitChange({ risk_reward_mode: event.target.value })}><option value="fixed">Fixed risk/reward</option><option value="dynamic_exit">Dynamic exit</option></select></Field>
            <Field label="Target multiplier"><input type="number" step="0.1" value={exit?.parameters?.atr_target_multiplier ?? 3} onChange={(event) => onExitChange({ parameters: { ...(exit?.parameters || {}), atr_target_multiplier: finite(event.target.value, 3) } })} /></Field>
          </div>
        ) : tab === "Protection" ? (
          <div className="studio-form-grid two-column">
            <Field label="Stop multiplier"><input type="number" step="0.1" value={exit?.parameters?.atr_stop_multiplier ?? 2} onChange={(event) => onExitChange({ parameters: { ...(exit?.parameters || {}), atr_stop_multiplier: finite(event.target.value, 2) } })} /></Field>
            <Field label="Minimum hold bars"><input type="number" min="0" value={exit?.parameters?.min_hold_bars ?? 5} onChange={(event) => onExitChange({ parameters: { ...(exit?.parameters || {}), min_hold_bars: finite(event.target.value, 5) } })} /></Field>
            <Field label="Breakeven at"><div className="studio-suffix-field"><input type="number" step="0.1" value={exit?.parameters?.breakeven_r ?? 1} onChange={(event) => onExitChange({ parameters: { ...(exit?.parameters || {}), breakeven_r: finite(event.target.value, 1) } })} /><span>R</span></div></Field>
            <Field label="Trail after"><div className="studio-suffix-field"><input type="number" step="0.1" value={exit?.parameters?.trail_after_r ?? 1.5} onChange={(event) => onExitChange({ parameters: { ...(exit?.parameters || {}), trail_after_r: finite(event.target.value, 1.5) } })} /><span>R</span></div></Field>
          </div>
        ) : (
          <div className="studio-form-grid two-column">
            <Field label="Session close"><input type="time" value={exit?.force_exit_time || "15:10"} onChange={(event) => onExitChange({ force_exit_time: event.target.value })} /></Field>
            <Field label="Opposite signal"><select value={exit?.opposite_signal_action || "close"} onChange={(event) => onExitChange({ opposite_signal_action: event.target.value })}><option value="close">Close immediately</option><option value="protect">Tighten stop</option><option value="ignore">Ignore</option></select></Field>
            <Field label="Stale-data action"><select value={exit?.stale_data_action || "protect"} onChange={(event) => onExitChange({ stale_data_action: event.target.value })}><option value="protect">Protect position</option><option value="close">Close position</option><option value="hold">Hold</option></select></Field>
          </div>
        )}
      </div>
    </section>
  );
}

function ReviewScreen({ builder, conditionGroups, risk, exit, preview, previewing, onPreview, onSave, onBacktest, onStartPaper, saving, backtesting, paperBusy }) {
  const enabledRules = conditionGroups.flatMap((group) => group.rules || []).filter((rule) => rule.enabled !== false);
  const blockers = [];
  if (!builder?.name || builder.name.trim().length < 3) blockers.push("Give the strategy a clear name.");
  if (!builder?.symbols?.length) blockers.push("Select at least one instrument.");
  if (!enabledRules.length) blockers.push("Add at least one enabled condition.");
  if (finite(risk?.max_loss_per_trade) <= 0) blockers.push("Configure risk per trade.");
  if (finite(risk?.max_daily_loss) < finite(risk?.max_loss_per_trade)) blockers.push("Daily loss must cover at least one trade.");
  const ready = blockers.length === 0;
  return (
    <section className="studio-review-grid">
      <article className="studio-review-card summary">
        <div><small>Plain-language summary</small><h2>{builder?.name || "Untitled strategy"}</h2></div>
        <p>
          Trades {builder?.symbols?.join(", ") || "the selected instrument"} using {enabledRules.length} enabled conditions.
          Risks up to ₹{finite(risk?.max_loss_per_trade).toLocaleString()} per trade and uses {text(exit?.name, "a fixed")} exit logic.
        </p>
        <div className="studio-summary-tags"><span>{builder?.market || "shared"}</span><span>{builder?.primary_timeframe || "5m"}</span><span>Paper only</span></div>
      </article>
      <article className="studio-review-card">
        <div className="studio-card-heading"><div><small>Readiness</small><h3>Strategy checks</h3></div><span className={`studio-state-pill ${ready ? "success" : "danger"}`}>{ready ? "READY" : `${blockers.length} BLOCKERS`}</span></div>
        <div className="studio-check-list">
          {(ready ? ["Identity configured", "Entry conditions configured", "Risk limits configured", "Execution remains paper-only"] : blockers).slice(0, 5).map((item) => <span key={item}>{ready ? <Check size={15} /> : <XCircle size={15} />} {item}</span>)}
        </div>
      </article>
      <article className="studio-review-card preview">
        <div className="studio-card-heading"><div><small>Current market</small><h3>{preview?.decision || "Not previewed"}</h3></div><span className={`studio-state-pill ${preview?.passed ? "success" : "warning"}`}>{preview ? (preview.execution_blocked === false ? "OPEN" : "LOCKED") : "WAITING"}</span></div>
        <p>{preview?.reasons?.[0] || "Run a preview to evaluate the latest closed candle."}</p>
        <div className="studio-preview-metrics"><Metric label="Score" value={preview ? `${finite(preview.strategy_score)}%` : "—"} /><Metric label="Required" value={preview ? (preview.required_rules_passed ? "Passed" : "Blocked") : "—"} /></div>
      </article>
      <article className="studio-review-card actions">
        <small>Next action</small><h3>Test before paper execution</h3>
        <div className="studio-action-stack">
          <button className="ws-button" type="button" onClick={onPreview} disabled={previewing}>{previewing ? "Previewing…" : "1. Preview market"}</button>
          <button className="ws-button" type="button" onClick={onSave} disabled={saving || !ready}>{saving ? "Saving…" : "2. Save revision"}</button>
          <button className="ws-button" type="button" onClick={onBacktest} disabled={backtesting || !ready}>{backtesting ? "Testing…" : "3. Run backtest"}</button>
          <button className="ws-button primary" type="button" onClick={onStartPaper} disabled={paperBusy || !ready || !preview}>{paperBusy ? "Starting…" : "4. Start paper"}</button>
        </div>
      </article>
    </section>
  );
}

function LibraryScreen({ strategies, templates, indicators, activeBuilder, onSelect, onCreate, onClone, onArchive, onApplyTemplate, onExport, onImport }) {
  const [tab, setTab] = useState("Library");
  const [query, setQuery] = useState("");
  const activeRows = strategies.filter((item) => item.status !== "archived" && `${item.name} ${item.id}`.toLowerCase().includes(query.toLowerCase()));
  const archivedRows = strategies.filter((item) => item.status === "archived");
  const source = tab === "Archived" ? archivedRows : activeRows;
  const paged = usePagination(source, 6);
  return (
    <section className="studio-library-screen">
      <LocalTabs active={tab} items={LIBRARY_TABS} onChange={setTab} label="Strategy library sections" />
      {tab === "Library" || tab === "Archived" ? (
        <div className="studio-library-grid">
          <div className="studio-library-table">
            <div className="studio-toolbar">
              <div className="studio-search"><Search size={14} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search strategies" /></div>
              <button className="ws-button primary" type="button" onClick={onCreate}><FilePlus2 size={14} /> New</button>
            </div>
            <div className="studio-table-head"><span>Name</span><span>Market</span><span>Status</span><span>Rules</span></div>
            <div className="studio-table-body">
              {paged.rows.map((item) => (
                <button type="button" key={item.id} className={item.id === activeBuilder?.id ? "active" : ""} onClick={() => onSelect(item)}>
                  <span><strong>{item.name || item.id}</strong><small>{item.id}</small></span>
                  <span>{item.market || "shared"}</span><span>{item.status || "draft"}</span><span>{(item.condition_groups || []).reduce((sum, group) => sum + (group.rules?.length || 0), 0)}</span>
                </button>
              ))}
              {!paged.rows.length ? <div className="studio-empty compact"><p>No strategies found.</p></div> : null}
            </div>
            <div className="studio-list-footer"><span>{source.length} strategies</span><Pager page={paged.page} pageCount={paged.pageCount} onChange={paged.setPage} /></div>
          </div>
          <aside className="studio-library-detail">
            <div><small>Selected strategy</small><h2>{activeBuilder?.name || "Select a strategy"}</h2><p>{activeBuilder?.description || "Inspect, duplicate, export, or archive this strategy."}</p></div>
            {activeBuilder ? <div className="studio-detail-metrics"><Metric label="Schema" value={activeBuilder.schema_version || "v1"} /><Metric label="Mode" value={activeBuilder.execution?.mode || "paper"} /><Metric label="Symbols" value={activeBuilder.symbols?.join(", ") || "—"} /></div> : null}
            <div className="studio-detail-actions">
              <button className="ws-button" type="button" onClick={onClone} disabled={!activeBuilder}><Copy size={14} /> Duplicate</button>
              <button className="ws-button" type="button" onClick={onExport} disabled={!activeBuilder}><Download size={14} /> Export</button>
              <label className="ws-button"><Upload size={14} /> Import<input type="file" accept="application/json" onChange={(event) => onImport(event.target.files?.[0])} hidden /></label>
              <button className="ws-button danger" type="button" onClick={onArchive} disabled={!activeBuilder}><Trash2 size={14} /> Archive</button>
            </div>
          </aside>
        </div>
      ) : tab === "Templates" ? (
        <div className="studio-template-grid">
          {(templates || []).slice(0, 8).map((item) => <article key={item.id || item.name}><small>{item.market || "Multi-market"}</small><h3>{item.name || item.id}</h3><p>{item.description || "Preconfigured strategy starting point."}</p><button className="ws-button" type="button" onClick={() => onApplyTemplate(item.id)}>Use template</button></article>)}
          {!templates?.length ? <div className="studio-empty"><p>No templates are currently available.</p></div> : null}
        </div>
      ) : (
        <div className="studio-indicator-grid">
          {(indicators || []).slice(0, 12).map((item) => <article key={item.id}><span className={`studio-indicator-dot ${item.implemented ? "ready" : "planned"}`} /><div><strong>{item.label || item.id}</strong><small>{item.category || "General"} · {item.implemented ? "Ready" : "Planned"}</small></div></article>)}
        </div>
      )}
    </section>
  );
}

function TestLab({ activeBuilder, preview, backtestReport, replayReport, compareReport, backtesting, replaying, comparing, onBacktest, onReplay, onCompare, fillMode, fundingBps, onFillModeChange, onFundingChange }) {
  const [tab, setTab] = useState("Overview");
  const evidence = (preview?.groups || []).flatMap((group) => (group.rules || []).map((rule) => ({ ...rule, group: group.label || group.id })));
  const evidencePage = usePagination(evidence, 5);
  const metrics = backtestReport?.historical?.metrics || {};
  const oos = backtestReport?.out_of_sample?.metrics || {};
  return (
    <section className="studio-surface">
      <LocalTabs active={tab} items={TEST_TABS} onChange={setTab} label="Test Lab sections" />
      <div className="studio-surface-body">
        {tab === "Overview" ? (
          <div className="studio-test-overview">
            <div className="studio-metric-grid six"><Metric label="Trades" value={metrics.total_trades} /><Metric label="Win rate" value={metrics.win_rate_pct ? `${metrics.win_rate_pct}%` : "—"} /><Metric label="Expectancy" value={oos.expectancy ?? metrics.expectancy} /><Metric label="Max drawdown" value={metrics.max_drawdown_pct ? `${metrics.max_drawdown_pct}%` : "—"} /><Metric label="Profit factor" value={metrics.profit_factor} /><Metric label="Promotion" value={backtestReport?.promotion_gate?.passed ? "Passed" : "Blocked"} tone={backtestReport?.promotion_gate?.passed ? "success" : "warning"} /></div>
            <div className="studio-test-grid">
              <div className="studio-config-card"><small>Active revision</small><h2>{activeBuilder?.name || "No strategy"}</h2><p>{backtestReport?.promotion_gate?.reason || "Run a backtest to establish baseline evidence."}</p><button className="ws-button primary" type="button" onClick={onBacktest} disabled={backtesting}>{backtesting ? "Running…" : "Run backtest"}</button></div>
              <div className="studio-config-card"><small>Current preview</small><h2>{preview?.decision || "Not tested"}</h2><p>{preview?.reasons?.[0] || "No current-market evidence yet."}</p><div className="studio-detail-metrics"><Metric label="Score" value={preview ? `${finite(preview.strategy_score)}%` : "—"} /><Metric label="Execution" value={preview?.execution_blocked === false ? "Open" : "Locked"} /></div></div>
            </div>
          </div>
        ) : tab === "Backtest" ? (
          <div className="studio-backtest-screen">
            <div className="studio-config-card controls"><h3>Backtest setup</h3><Field label="Fill model"><select value={fillMode} onChange={(event) => onFillModeChange(event.target.value)}><option value="next_open">Next open</option><option value="worst">Worst case</option></select></Field><Field label="Funding (bps)"><input type="number" value={fundingBps} onChange={(event) => onFundingChange(finite(event.target.value))} /></Field><button className="ws-button primary" type="button" onClick={onBacktest} disabled={backtesting}>{backtesting ? "Running…" : "Backtest stored candles"}</button></div>
            <div className="studio-config-card fill"><h3>Results</h3><div className="studio-metric-grid four"><Metric label="Historical trades" value={metrics.total_trades} /><Metric label="OOS expectancy" value={oos.expectancy} /><Metric label="Walk-forward" value={backtestReport?.walk_forward?.stable ? "Stable" : "Not proven"} /><Metric label="Promotion" value={backtestReport?.promotion_gate?.passed ? "Passed" : "Blocked"} tone={backtestReport?.promotion_gate?.passed ? "success" : "warning"} /></div><p className="studio-result-note">{backtestReport?.promotion_gate?.reason || "No backtest report loaded."}</p></div>
          </div>
        ) : tab === "Replay" ? (
          <div className="studio-replay-screen"><div className="studio-config-card"><h3>Historical replay</h3><p>Inspect one candle and strategy decision at a time.</p><button className="ws-button primary" type="button" onClick={() => onReplay(null)} disabled={replaying}>{replaying ? "Loading…" : "Load replay"}</button></div><div className="studio-replay-card"><Metric label="Index" value={replayReport?.index} /><Metric label="Decision" value={replayReport?.preview?.decision || replayReport?.decision} /><Metric label="Score" value={replayReport?.preview?.strategy_score} /><p>{replayReport?.preview?.reasons?.[0] || replayReport?.reason || "No replay loaded."}</p><div className="studio-replay-controls"><button className="studio-icon" type="button" onClick={() => onReplay(Math.max(0, finite(replayReport?.index) - 1))}><ChevronLeft size={16} /></button><button className="studio-icon" type="button" onClick={() => onReplay(finite(replayReport?.index) + 1)}><ChevronRight size={16} /></button></div></div></div>
        ) : tab === "Compare" ? (
          <div className="studio-compare-screen"><div className="studio-config-card"><h3>Parameter comparison</h3><p>Run bounded comparisons against the same stored dataset.</p><button className="ws-button primary" type="button" onClick={onCompare} disabled={comparing}>{comparing ? "Comparing…" : "Compare configurations"}</button></div><div className="studio-compare-grid">{(compareReport?.results || compareReport?.comparisons || []).slice(0, 4).map((row, index) => <article key={row.id || index}><small>Candidate {index + 1}</small><strong>{row.minimum_score ?? row.parameters?.minimum_score ?? "—"}% score</strong><span>Expectancy {row.metrics?.expectancy ?? row.expectancy ?? "—"}</span><span>Drawdown {row.metrics?.max_drawdown_pct ?? "—"}</span></article>)}{!compareReport ? <div className="studio-empty"><p>No comparison has been run.</p></div> : null}</div></div>
        ) : (
          <div className="studio-evidence-screen"><div className="studio-table-head evidence"><span>Group / rule</span><span>Observed</span><span>Status</span><span>Reason</span></div><div className="studio-table-body evidence">{evidencePage.rows.map((row, index) => <div key={row.rule_id || row.id || index}><span><strong>{row.group}</strong><small>{row.rule_id || row.id}</small></span><span>{text(row.actual?.value ?? row.actual?.direction ?? row.direction)}</span><span className={row.passed ? "good" : "bad"}>{row.passed ? "PASS" : "BLOCK"}</span><span>{row.reason || "—"}</span></div>)}{!evidence.length ? <div className="studio-empty compact"><p>No preview evidence available.</p></div> : null}</div><div className="studio-list-footer"><span>{evidence.length} rows</span><Pager page={evidencePage.page} pageCount={evidencePage.pageCount} onChange={evidencePage.setPage} /></div></div>
        )}
      </div>
    </section>
  );
}

function PaperTrading({ paperStatus, preview, backtestReport, onStart, onStop, busy }) {
  const [tab, setTab] = useState("Summary");
  const runner = paperStatus?.runner || {};
  const monitor = paperStatus?.monitor || {};
  const positions = monitor.open_positions || [];
  const decisions = monitor.latest_decisions || [];
  const alerts = monitor.alerts || [];
  const positionPage = usePagination(positions, 5);
  const decisionPage = usePagination(decisions, 5);
  const alertPage = usePagination(alerts, 5);
  return (
    <section className="studio-surface">
      <LocalTabs active={tab} items={PAPER_TABS} onChange={setTab} label="Paper trading sections" />
      <div className="studio-surface-body">
        {tab === "Summary" ? <div className="studio-paper-summary"><div className="studio-runner-card"><div><small>Strategy runner</small><h2>{runner.active ? "Paper running" : "Paper stopped"}</h2><p>{runner.reason || "Paper execution uses the saved strategy revision only."}</p></div><button className={`ws-button ${runner.active ? "danger" : "primary"}`} type="button" onClick={runner.active ? onStop : onStart} disabled={busy}>{busy ? "Working…" : runner.active ? <><PauseCircle size={15} /> Stop runner</> : <><PlayCircle size={15} /> Start runner</>}</button></div><div className="studio-metric-grid six"><Metric label="Decisions" value={monitor.decisions ?? decisions.length} /><Metric label="Accepted" value={monitor.accepted_decisions} /><Metric label="Rejected" value={monitor.rejected_decisions} /><Metric label="Open positions" value={positions.length} /><Metric label="Unrealised P&L" value={monitor.mtm?.total_unrealized_pnl} /><Metric label="Reconciliation" value={monitor.reconciliation?.clean ? "Clean" : "Check"} tone={monitor.reconciliation?.clean ? "success" : "warning"} /></div><div className="studio-test-grid"><div className="studio-config-card"><small>Latest decision</small><h2>{preview?.decision || decisions[0]?.status || "Waiting"}</h2><p>{preview?.reasons?.[0] || decisions[0]?.reason || "No recent paper decision."}</p></div><div className="studio-config-card"><small>Validation status</small><h2>{backtestReport?.promotion_gate?.passed ? "Promotion evidence ready" : "Paper evidence required"}</h2><p>{backtestReport?.promotion_gate?.reason || "Run and retain forward-paper evidence before any promotion."}</p></div></div></div>
        : tab === "Positions" ? <SimpleDataTable rows={positionPage.rows} total={positions.length} page={positionPage.page} pageCount={positionPage.pageCount} onPage={positionPage.setPage} columns={["symbol", "side", "quantity", "entry_price", "unrealized_pnl"]} empty="No open paper positions." />
        : tab === "Decisions" ? <SimpleDataTable rows={decisionPage.rows} total={decisions.length} page={decisionPage.page} pageCount={decisionPage.pageCount} onPage={decisionPage.setPage} columns={["timestamp", "symbol", "status", "decision", "reason"]} empty="No paper decisions recorded." />
        : tab === "Performance" ? <div className="studio-performance"><div className="studio-metric-grid four"><Metric label="Closed trades" value={paperStatus?.forward_paper?.closed_trades} /><Metric label="Duration" value={paperStatus?.forward_paper?.duration_days ? `${paperStatus.forward_paper.duration_days} days` : "—"} /><Metric label="Runtime errors" value={paperStatus?.forward_paper?.runtime_errors} /><Metric label="Reconciliation errors" value={paperStatus?.forward_paper?.reconciliation_errors} /></div><div className="studio-empty"><p>Performance charts appear after closed paper trades are recorded.</p></div></div>
        : <SimpleDataTable rows={alertPage.rows} total={alerts.length} page={alertPage.page} pageCount={alertPage.pageCount} onPage={alertPage.setPage} columns={["timestamp", "severity", "code", "message"]} empty="No execution alerts." />}
      </div>
    </section>
  );
}

function SimpleDataTable({ rows, columns, empty, total, page, pageCount, onPage }) {
  return <div className="studio-simple-table"><div className="studio-table-head simple">{columns.map((column) => <span key={column}>{column.replaceAll("_", " ")}</span>)}</div><div className="studio-table-body simple">{rows.map((row, index) => <div key={row.id || row.position_id || row.journal_id || index}>{columns.map((column) => <span key={column}>{text(row[column])}</span>)}</div>)}{!rows.length ? <div className="studio-empty compact"><p>{empty}</p></div> : null}</div><div className="studio-list-footer"><span>{total} records</span><Pager page={page} pageCount={pageCount} onChange={onPage} /></div></div>;
}

export function StrategyStudio({ surface = "strategies", model, actions, status }) {
  const [strategyTab, setStrategyTab] = useState("Builder");
  const [builderStep, setBuilderStep] = useState(0);
  const {
    builder,
    conditionGroups = [],
    indicatorCatalog = [],
    builderTimeframes = [],
    options = {},
    risk = {},
    exit = {},
    preview,
    backtestReport,
    replayReport,
    compareReport,
    paperStatus,
    strategyLibrary = [],
    strategyTemplates = [],
    marketKey,
    activeGroupId,
    backtestFillMode,
    backtestFundingBps,
  } = model;

  if (surface === "test-lab") {
    return <TestLab activeBuilder={builder} preview={preview} backtestReport={backtestReport} replayReport={replayReport} compareReport={compareReport} backtesting={status.backtesting} replaying={status.replaying} comparing={status.comparing} onBacktest={actions.runBacktest} onReplay={actions.runReplay} onCompare={actions.runCompare} fillMode={backtestFillMode} fundingBps={backtestFundingBps} onFillModeChange={actions.setBacktestFillMode} onFundingChange={actions.setBacktestFundingBps} />;
  }
  if (surface === "paper") {
    return <PaperTrading paperStatus={paperStatus} preview={preview} backtestReport={backtestReport} onStart={actions.startPaper} onStop={actions.stopPaper} busy={status.paperBusy} />;
  }

  return (
    <section className="strategy-studio">
      <LocalTabs active={strategyTab} items={["Library", "Builder"]} onChange={setStrategyTab} label="Strategy workspace" />
      <div className="strategy-studio-body">
        {strategyTab === "Library" ? (
          <LibraryScreen strategies={strategyLibrary} templates={strategyTemplates} indicators={indicatorCatalog} activeBuilder={builder} onSelect={(item) => { actions.selectBuilder(item); setStrategyTab("Builder"); }} onCreate={() => { actions.createBlank(); setStrategyTab("Builder"); }} onClone={actions.clone} onArchive={actions.archive} onApplyTemplate={(id) => { actions.applyTemplate(id); setStrategyTab("Builder"); }} onExport={actions.export} onImport={actions.import} />
        ) : (
          <div className="studio-builder-layout">
            <nav className="studio-step-tabs" aria-label="Builder steps" role="tablist" onKeyDown={(event) => handleTabListKeyDown(event, BUILDER_STEPS, BUILDER_STEPS[builderStep], (step) => setBuilderStep(BUILDER_STEPS.indexOf(step)))}>
              {BUILDER_STEPS.map((step, index) => <button key={step} type="button" role="tab" aria-selected={builderStep === index} tabIndex={builderStep === index ? 0 : -1} className={builderStep === index ? "active" : ""} onClick={() => setBuilderStep(index)}><span>{index + 1}</span>{step}</button>)}
            </nav>
            <div className="studio-builder-panel">
              {builderStep === 0 ? <BuilderBasics builder={builder} marketKey={marketKey} options={options} onBuilderChange={actions.updateBuilder} />
              : builderStep === 1 ? <RuleBuilder mode="filters" conditionGroups={conditionGroups} activeGroupId={activeGroupId} onActiveGroupChange={actions.setActiveGroupId} indicatorCatalog={indicatorCatalog} timeframes={builderTimeframes} onAddGroup={actions.addGroup} onAddRule={actions.addRule} onDeleteRule={actions.deleteRule} onUpdateGroup={actions.updateGroup} onUpdateRule={actions.updateRule} />
              : builderStep === 2 ? <RuleBuilder mode="entry" conditionGroups={conditionGroups} activeGroupId={activeGroupId} onActiveGroupChange={actions.setActiveGroupId} indicatorCatalog={indicatorCatalog} timeframes={builderTimeframes} onAddGroup={actions.addGroup} onAddRule={actions.addRule} onDeleteRule={actions.deleteRule} onUpdateGroup={actions.updateGroup} onUpdateRule={actions.updateRule} />
              : builderStep === 3 ? <RiskScreen risk={risk} onRiskChange={actions.updateRisk} />
              : builderStep === 4 ? <ExitScreen exit={exit} onExitChange={actions.updateExit} />
              : <ReviewScreen builder={builder} conditionGroups={conditionGroups} risk={risk} exit={exit} preview={preview} previewing={status.previewing} onPreview={actions.preview} onSave={actions.save} onBacktest={actions.runBacktest} onStartPaper={actions.startPaper} saving={status.saving} backtesting={status.backtesting} paperBusy={status.paperBusy} />}
            </div>
            <footer className="studio-builder-footer">
              <button className="ws-button" type="button" onClick={() => setBuilderStep(Math.max(0, builderStep - 1))} disabled={builderStep === 0}><ChevronLeft size={14} /> Back</button>
              <span>Step {builderStep + 1} of {BUILDER_STEPS.length}</span>
              <div><button className="ws-button" type="button" onClick={actions.save} disabled={status.saving}><Save size={14} /> {status.saving ? "Saving…" : "Save draft"}</button><button className="ws-button primary" type="button" onClick={() => setBuilderStep(Math.min(BUILDER_STEPS.length - 1, builderStep + 1))} disabled={builderStep === BUILDER_STEPS.length - 1}>Continue <ChevronRight size={14} /></button></div>
            </footer>
          </div>
        )}
      </div>
      {status.error ? <div className="studio-toast"><AlertTriangle size={15} /> {status.error}</div> : null}
    </section>
  );
}
