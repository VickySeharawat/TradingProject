from __future__ import annotations

from dataclasses import asdict, dataclass
import json

from trading_ai.execution_engine.mark_to_market import MarkToMarketReport
from trading_ai.execution_engine.report import JournalSummary


@dataclass(frozen=True)
class SessionRiskSummary:
    realized_pnl: float
    unrealized_pnl: float
    open_risk: float
    accepted: int
    rejected: int
    stop_trading: bool
    stop_reason: str

    @property
    def total_pnl(self) -> float:
        return round(self.realized_pnl + self.unrealized_pnl, 2)

    def to_json(self) -> str:
        return json.dumps(asdict(self) | {"total_pnl": self.total_pnl}, indent=2)


def summarize_session_risk(
    journal: JournalSummary,
    positions: list[dict],
    mtm: MarkToMarketReport,
    stop_loss: float,
) -> SessionRiskSummary:
    open_count = sum(1 for row in positions if row.get("status") == "open")
    realized_pnl = round(
        sum(
            float(row.get("realized_pnl") or 0.0)
            for row in positions
            if row.get("status") == "closed"
        ),
        2,
    )
    unrealized_pnl = round(mtm.total_unrealized_pnl, 2)
    open_risk = round(open_count * abs(stop_loss), 2)
    session_pnl = realized_pnl + unrealized_pnl
    stop_trading = session_pnl <= -abs(stop_loss)
    stop_reason = (
        f"session_loss_hit_{abs(stop_loss):g}"
        if stop_trading
        else "within_session_limits"
    )
    return SessionRiskSummary(
        realized_pnl=realized_pnl,
        unrealized_pnl=unrealized_pnl,
        open_risk=open_risk,
        accepted=journal.accepted,
        rejected=journal.rejected,
        stop_trading=stop_trading,
        stop_reason=stop_reason,
    )
