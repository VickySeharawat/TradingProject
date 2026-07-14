from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from html import escape

from trading_ai.execution_engine.exit_rules import ExitEvaluationReport
from trading_ai.execution_engine.mark_to_market import MarkToMarketReport
from trading_ai.execution_engine.position_report import PositionSummary
from trading_ai.execution_engine.report import JournalSummary
from trading_ai.execution_engine.risk_config_summary import RiskConfigSummary
from trading_ai.execution_engine.session_risk import SessionRiskSummary


def render_dashboard_html(
    journal: JournalSummary,
    positions: PositionSummary,
    mtm: MarkToMarketReport,
    exits: ExitEvaluationReport,
    session_risk: SessionRiskSummary | None = None,
    risk_config: RiskConfigSummary | None = None,
    generated_at: datetime | None = None,
) -> str:
    timestamp = generated_at or datetime.now()
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Trading Agent Paper Dashboard</title>
  <style>
    :root {{
      color-scheme: light;
      --bg: #f4f6f8;
      --panel: #ffffff;
      --text: #17202a;
      --muted: #5f6b7a;
      --line: #d9e0e7;
      --good: #0b7a53;
      --bad: #b42318;
      --warn: #9a6700;
      --info: #1f5f99;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: Arial, Helvetica, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.45;
    }}
    header {{
      padding: 24px 28px 14px;
      border-bottom: 1px solid var(--line);
      background: var(--panel);
    }}
    h1 {{
      margin: 0 0 4px;
      font-size: 28px;
      font-weight: 700;
      letter-spacing: 0;
    }}
    .timestamp {{
      color: var(--muted);
      font-size: 13px;
    }}
    main {{
      max-width: 1180px;
      margin: 0 auto;
      padding: 22px;
    }}
    .metrics {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
      gap: 12px;
      margin-bottom: 18px;
    }}
    .metric {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 14px;
      min-height: 88px;
    }}
    .metric span {{
      display: block;
      color: var(--muted);
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0;
    }}
    .metric strong {{
      display: block;
      margin-top: 6px;
      font-size: 24px;
      letter-spacing: 0;
    }}
    section {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      margin-bottom: 16px;
      overflow: hidden;
    }}
    h2 {{
      margin: 0;
      padding: 14px 16px;
      font-size: 17px;
      border-bottom: 1px solid var(--line);
      letter-spacing: 0;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 14px;
    }}
    th, td {{
      padding: 10px 12px;
      border-bottom: 1px solid var(--line);
      text-align: left;
      vertical-align: top;
    }}
    th {{
      color: var(--muted);
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0;
      background: #fbfcfd;
    }}
    tr:last-child td {{ border-bottom: 0; }}
    .good {{ color: var(--good); font-weight: 700; }}
    .bad {{ color: var(--bad); font-weight: 700; }}
    .warn {{ color: var(--warn); font-weight: 700; }}
    .info {{ color: var(--info); font-weight: 700; }}
    .empty {{
      padding: 16px;
      color: var(--muted);
    }}
    @media (max-width: 720px) {{
      header {{ padding: 18px; }}
      main {{ padding: 14px; }}
      h1 {{ font-size: 22px; }}
      table {{ font-size: 13px; }}
      th, td {{ padding: 8px; }}
    }}
  </style>
</head>
<body>
  <header>
    <h1>Trading Agent Paper Dashboard</h1>
    <div class="timestamp">Generated at {escape(timestamp.isoformat(timespec="seconds"))}</div>
  </header>
  <main>
    <div class="metrics">
      {metric("Decisions", journal.total)}
      {metric("Accepted", journal.accepted, "good")}
      {metric("Rejected", journal.rejected, "bad" if journal.rejected else "")}
      {metric("Open Positions", positions.open, "info" if positions.open else "")}
      {metric("Closed Positions", positions.closed)}
      {metric("Unrealized PnL", f"{mtm.total_unrealized_pnl:.2f}", pnl_class(mtm.total_unrealized_pnl))}
      {session_risk_metrics(session_risk)}
      {metric("Exit Suggestions", close_suggestion_count(exits), "warn" if close_suggestion_count(exits) else "")}
      {metric("Applied Closes", len(exits.applied), "bad" if exits.applied else "")}
    </div>
    {session_risk_section(session_risk)}
    {risk_config_section(risk_config)}
    {journal_section(journal)}
    {positions_section(positions)}
    {mtm_section(mtm)}
    {leg_pnl_section(mtm, exits)}
    {exit_section(exits)}
  </main>
</body>
</html>
"""


def metric(label: str, value, css_class: str = "") -> str:
    class_attr = f' class="{css_class}"' if css_class else ""
    return (
        '<div class="metric">'
        f"<span>{escape(str(label))}</span>"
        f"<strong{class_attr}>{escape(str(value))}</strong>"
        "</div>"
    )


def session_risk_metrics(summary: SessionRiskSummary | None) -> str:
    if summary is None:
        return ""
    return (
        metric("Realized PnL", f"{summary.realized_pnl:.2f}", pnl_class(summary.realized_pnl))
        + metric("Open Risk", f"{summary.open_risk:.2f}", "warn" if summary.open_risk else "")
        + metric(
            "Stop Trading",
            "YES" if summary.stop_trading else "NO",
            "bad" if summary.stop_trading else "good",
        )
    )


def session_risk_section(summary: SessionRiskSummary | None) -> str:
    if summary is None:
        return ""
    return table_section(
        "Session Risk Summary",
        [
            "Realized PnL",
            "Unrealized PnL",
            "Total PnL",
            "Open Risk",
            "Accepted",
            "Rejected",
            "Stop Trading",
            "Reason",
        ],
        [
            (
                f"{summary.realized_pnl:.2f}",
                f"{summary.unrealized_pnl:.2f}",
                f"{summary.total_pnl:.2f}",
                f"{summary.open_risk:.2f}",
                summary.accepted,
                summary.rejected,
                "YES" if summary.stop_trading else "NO",
                summary.stop_reason,
            )
        ],
    )


def risk_config_section(summary: RiskConfigSummary | None) -> str:
    if summary is None:
        return ""
    return table_section(
        "Risk Configuration",
        [
            "Stop Loss",
            "Target",
            "Session Gate",
            "Max Open Positions",
            "Max Per Symbol",
            "Max Open Risk",
        ],
        [
            (
                f"{summary.stop_loss:.2f}",
                f"{summary.target:.2f}",
                "ON" if summary.session_risk_gate else "OFF",
                format_limit(summary.max_open_positions),
                format_limit(summary.max_positions_per_symbol),
                format_limit(summary.max_open_risk),
            )
        ],
    )


def journal_section(summary: JournalSummary) -> str:
    rows = [
        (
            item.symbol,
            item.total,
            item.accepted,
            item.rejected,
            f"{item.average_confidence:.2f}",
            item.latest_status,
            item.latest_strategy,
        )
        for item in summary.by_symbol
    ]
    return table_section(
        "Journal By Symbol",
        ["Symbol", "Total", "Accepted", "Rejected", "Avg Confidence", "Latest Status", "Latest Strategy"],
        rows,
    )


def positions_section(summary: PositionSummary) -> str:
    symbols = sorted(summary.by_symbol)
    rows = [(symbol, summary.by_symbol[symbol]) for symbol in symbols]
    return table_section("Positions By Symbol", ["Symbol", "Positions"], rows)


def mtm_section(report: MarkToMarketReport) -> str:
    rows = [
        (
            item.position_id,
            item.symbol,
            item.strategy,
            f"{item.unrealized_pnl:.2f}",
            " | ".join(item.errors),
        )
        for item in report.positions
    ]
    return table_section(
        "Open Position MTM",
        ["Position ID", "Symbol", "Strategy", "Unrealized PnL", "Errors"],
        rows,
    )


def leg_pnl_section(mtm: MarkToMarketReport, exits: ExitEvaluationReport) -> str:
    exit_by_position = {decision.position_id: decision for decision in exits.decisions}
    rows = []
    for position in mtm.positions:
        decision = exit_by_position.get(position.position_id)
        for leg in position.legs:
            rows.append(
                (
                    position.position_id,
                    position.symbol,
                    leg.symbol,
                    leg.side,
                    leg.quantity,
                    format_price(leg.entry_price),
                    format_optional_price(leg.last_price),
                    format_optional_price(leg.unrealized_pnl),
                    format_price(position.unrealized_pnl),
                    decision.action if decision else "",
                    decision.reason if decision else "",
                    leg.error or "",
                )
            )
    return table_section(
        "Leg-Level PnL",
        [
            "Position ID",
            "Symbol",
            "Leg",
            "Side",
            "Qty",
            "Entry Price",
            "Latest Price",
            "Leg PnL",
            "Position PnL",
            "Exit Action",
            "Exit Reason",
            "Error",
        ],
        rows,
    )


def exit_section(report: ExitEvaluationReport) -> str:
    rows = [
        (
            item.position_id,
            item.symbol,
            f"{item.unrealized_pnl:.2f}",
            item.action,
            item.reason,
            " | ".join(item.errors),
        )
        for item in report.decisions
    ]
    return table_section(
        "Exit Evaluation",
        ["Position ID", "Symbol", "Unrealized PnL", "Action", "Reason", "Errors"],
        rows,
    )


def table_section(title: str, headers: list[str], rows: list[tuple]) -> str:
    if not rows:
        return f"<section><h2>{escape(title)}</h2><div class=\"empty\">No rows.</div></section>"

    header_html = "".join(f"<th>{escape(header)}</th>" for header in headers)
    rows_html = "".join(
        "<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return (
        f"<section><h2>{escape(title)}</h2>"
        f"<table><thead><tr>{header_html}</tr></thead><tbody>{rows_html}</tbody></table>"
        "</section>"
    )


def close_suggestion_count(report: ExitEvaluationReport) -> int:
    return sum(1 for decision in report.decisions if decision.action == "CLOSE")


def pnl_class(value: float) -> str:
    if value > 0:
        return "good"
    if value < 0:
        return "bad"
    return ""


def format_price(value: float) -> str:
    return f"{value:.2f}"


def format_optional_price(value: float | None) -> str:
    if value is None:
        return ""
    return f"{value:.2f}"


def format_limit(value) -> str:
    if value is None:
        return "none"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)
