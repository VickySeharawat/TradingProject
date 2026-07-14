from __future__ import annotations

from dataclasses import asdict, dataclass
import json


@dataclass(frozen=True)
class RiskConfigSummary:
    stop_loss: float
    target: float
    session_risk_gate: bool
    max_open_positions: int | None = None
    max_positions_per_symbol: int | None = None
    max_open_risk: float | None = None

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)
