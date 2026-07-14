from __future__ import annotations

from types import SimpleNamespace

from trading_ai.config import AppConfig, JournalConfig, PositionConfig
from trading_ai.indian_paper_runner import IndianContinuousConfig, IndianContinuousPaperRunner
from trading_ai.watchlist import WatchlistRunResult


class MutableProvider:
    last_price = 85.0

    def get_latest_context(self, symbol: str):
        return SimpleNamespace(snapshot=SimpleNamespace(last_price=self.last_price))


class StubPipeline:
    def __init__(self) -> None:
        self.market_data_provider = MutableProvider()
        self.session_stop_reason = None

    def run_watchlist(self, symbols: list[str]) -> WatchlistRunResult:
        return WatchlistRunResult(results=[], errors={})


def test_indian_continuous_runner_applies_paper_exit_and_session_gate(tmp_path):
    positions_file = tmp_path / "paper_positions.json"
    positions_file.write_text(
        """[
  {
    "position_id": "position-000001",
    "opened_at": "2026-06-02T10:00:00",
    "symbol": "NIFTY",
    "strategy": "futures_momentum",
    "direction": "bullish",
    "legs": [{"symbol": "NIFTY", "side": "BUY", "quantity": 1, "entry_price": 100}],
    "entry_confidence": 80,
    "risk_level": "low",
    "position_size": 1,
    "entry_prices": {"NIFTY": 100},
    "status": "open"
  }
]""",
        encoding="utf-8",
    )
    pipeline = StubPipeline()
    runner = IndianContinuousPaperRunner(
        AppConfig(
            journal=JournalConfig(enabled=False),
            positions=PositionConfig(enabled=True, file_path=str(positions_file)),
        ),
        IndianContinuousConfig(
            symbols=("NIFTY",),
            interval_seconds=0,
            iterations=2,
            stop_loss=10,
            target=20,
            apply_exits=True,
        ),
        pipeline=pipeline,
        sleep=lambda seconds: None,
    )

    closed = runner.run_iteration(1)
    stopped = runner.run_iteration(2)

    assert closed.exits.applied == ["position-000001"]
    assert closed.open_positions == []
    assert closed.session_risk.realized_pnl == -15.0
    assert stopped.session_risk.stop_trading is True
    assert pipeline.session_stop_reason == "session_loss_hit_10"
