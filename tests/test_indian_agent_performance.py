from datetime import datetime, timedelta

from tools.indian_agent_performance import build_report
from trading_ai.data_engine.advisory_performance import (
    AdvisoryPerformanceEvaluator,
    JsonlAgentPerformanceLedgerStore,
)
from trading_ai.reporting import build_react_dashboard_data
from trading_ai.data_engine.indian_market_data import JsonlOhlcCandleStore, OhlcCandle


def _candle(timestamp: datetime, close: float) -> OhlcCandle:
    return OhlcCandle(
        symbol="BANKNIFTY",
        interval_start=timestamp,
        interval_seconds=60,
        open=close,
        high=close,
        low=close,
        close=close,
        volume_delta=0,
        oi=0,
        vwap=close,
    )


def test_agent_performance_scores_directional_rows_and_keeps_unscored_rows(tmp_path):
    start = datetime(2026, 6, 2, 9, 15)
    observations = [
        {
            "captured_at": start.isoformat(),
            "symbol": "BANKNIFTY",
            "features": {"regime_hint": "range_bound"},
            "advisory_signals": [
                {
                    "agent_name": "technical_trend_advisory_agent",
                    "opinion": "technical_trend_bullish",
                    "confidence": 65,
                    "data_status": "complete",
                },
                {
                    "agent_name": "sentiment_agent",
                    "opinion": "abstain",
                    "confidence": 0,
                    "data_status": "missing",
                },
            ],
        }
    ]
    rows = AdvisoryPerformanceEvaluator(horizon_candles=2).evaluate(
        observations,
        [_candle(start + timedelta(minutes=index), 100 + index) for index in range(3)],
    )

    assert rows[0].evaluation_status == "scored"
    assert rows[0].correct is True
    assert rows[0].return_pct == 2.0
    assert rows[1].evaluation_status == "unscored_non_directional"

    ledger = JsonlAgentPerformanceLedgerStore(str(tmp_path / "ledger.jsonl"))
    ledger.replace(rows)
    assert len(ledger.file_path.read_text(encoding="utf-8").splitlines()) == 2


def test_agent_performance_report_groups_accuracy_by_agent_symbol_and_regime(tmp_path):
    start = datetime(2026, 6, 2, 9, 15)
    advisory_file = tmp_path / "advisories.jsonl"
    advisory_file.write_text(
        """{"captured_at":"2026-06-02T09:15:00","symbol":"BANKNIFTY","features":{"regime_hint":"range_bound"},"advisory_signals":[{"agent_name":"microstructure_agent","opinion":"ask_depth_dominant","confidence":55,"data_status":"partial"}]}
""",
        encoding="utf-8",
    )
    candle_store = JsonlOhlcCandleStore(str(tmp_path / "candles.jsonl"))
    for index, close in enumerate((100, 99, 98)):
        candle_store.append(_candle(start + timedelta(minutes=index), close))

    report = build_report(
        advisory_file=str(advisory_file),
        candle_file=str(candle_store.file_path),
        horizon_candles=2,
    )

    assert report["scored_rows"] == 1
    assert report["agents"]["microstructure_agent"]["accuracy_pct"] == 100.0
    assert report["symbols"]["BANKNIFTY"]["accuracy_pct"] == 100.0
    assert report["regimes"]["range_bound"]["accuracy_pct"] == 100.0


def test_dashboard_feed_includes_saved_agent_performance_ledger(tmp_path):
    start = datetime(2026, 6, 2, 9, 15)
    rows = AdvisoryPerformanceEvaluator(horizon_candles=1).evaluate(
        [
            {
                "captured_at": start.isoformat(),
                "symbol": "BANKNIFTY",
                "features": {"regime_hint": "range_bound"},
                "advisory_signals": [
                    {
                        "agent_name": "microstructure_agent",
                        "opinion": "bid_depth_dominant",
                        "confidence": 55,
                        "data_status": "partial",
                    }
                ],
            }
        ],
        [_candle(start, 100), _candle(start + timedelta(minutes=1), 101)],
    )
    ledger = JsonlAgentPerformanceLedgerStore(str(tmp_path / "ledger.jsonl"))
    ledger.replace(rows)

    data = build_react_dashboard_data(
        journal_file=str(tmp_path / "missing-journal.jsonl"),
        positions_file=str(tmp_path / "missing-positions.json"),
        reports_dir=str(tmp_path / "missing-reports"),
        agent_performance_file=str(ledger.file_path),
    )

    assert data["agent_performance"]["agents"]["microstructure_agent"]["accuracy_pct"] == 100.0
