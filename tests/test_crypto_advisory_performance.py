from datetime import datetime, timedelta
from pathlib import Path

from tools.delta_agent_performance import build_report
from trading_ai.crypto_advisory_performance import (
    CryptoAdvisoryPerformanceEvaluator,
    JsonlCryptoAgentPerformanceLedgerStore,
)
from trading_ai.crypto_intelligence_capture import JsonlCryptoIntelligenceStore


def _observation(timestamp: datetime, mark_price: float, opinion: str) -> dict:
    return {
        "captured_at": timestamp.isoformat(),
        "symbol": "BTCUSD",
        "features": {"mark_price": mark_price},
        "advisory_signals": [
            {
                "agent_name": "crypto_trend_advisory_agent",
                "opinion": opinion,
                "confidence": 60,
                "data_status": "partial",
            },
            {
                "agent_name": "crypto_correlation_advisory_agent",
                "opinion": "btc_eth_high_positive_correlation",
                "confidence": 55,
                "data_status": "partial",
            },
        ],
    }


def test_crypto_agent_performance_scores_future_observations_and_keeps_context_unscored(tmp_path):
    start = datetime(2026, 6, 2, 17, 0)
    rows = CryptoAdvisoryPerformanceEvaluator(horizon_observations=2).evaluate(
        [
            _observation(start, 100, "positive_short_horizon_trend"),
            _observation(start + timedelta(seconds=5), 101, "positive_short_horizon_trend"),
            _observation(start + timedelta(seconds=10), 102, "positive_short_horizon_trend"),
        ]
    )

    assert rows[0].evaluation_status == "scored"
    assert rows[0].correct is True
    assert rows[0].return_pct == 2.0
    assert rows[1].evaluation_status == "unscored_non_directional"
    assert rows[-2].evaluation_status == "unscored_pending_horizon"

    ledger = JsonlCryptoAgentPerformanceLedgerStore(str(tmp_path / "ledger.jsonl"))
    ledger.replace(rows)
    assert len(ledger.read_all()) == 6


def test_crypto_agent_performance_respects_agent_role_metadata():
    start = datetime(2026, 6, 2, 17, 0)
    observations = [
        {
            "captured_at": start.isoformat(),
            "symbol": "BTCUSD",
            "features": {"mark_price": 100},
            "advisory_signals": [
                {
                    "agent_name": "crypto_funding_advisory_agent",
                    "opinion": "funding_positive",
                    "confidence": 60,
                    "data_status": "complete",
                    "role": "context",
                    "direction": "neutral",
                }
            ],
        },
        {
            "captured_at": (start + timedelta(seconds=5)).isoformat(),
            "symbol": "BTCUSD",
            "features": {"mark_price": 105},
            "advisory_signals": [],
        },
    ]

    row = CryptoAdvisoryPerformanceEvaluator(horizon_observations=1).evaluate(
        observations
    )[0]

    assert row.direction is None
    assert row.evaluation_status == "unscored_non_directional"


def test_crypto_agent_performance_report_persists_summary(tmp_path):
    start = datetime(2026, 6, 2, 17, 0)
    observation_store = JsonlCryptoIntelligenceStore(str(tmp_path / "observations.jsonl"))
    observation_store.append_new(
        [
            _observation(start, 100, "negative_short_horizon_trend"),
            _observation(start + timedelta(seconds=5), 99, "negative_short_horizon_trend"),
        ]
    )
    ledger_file = tmp_path / "ledger.jsonl"

    report = build_report(
        observation_file=str(observation_store.file_path),
        ledger_file=str(ledger_file),
        horizon_observations=1,
    )

    assert report["scored_rows"] == 1
    assert report["agents"]["crypto_trend_advisory_agent"]["accuracy_pct"] == 100.0
    assert len(JsonlCryptoAgentPerformanceLedgerStore(str(ledger_file)).read_all()) == 4


def test_crypto_agent_performance_store_retries_windows_replace(monkeypatch, tmp_path):
    store = JsonlCryptoAgentPerformanceLedgerStore(str(tmp_path / "ledger.jsonl"))
    original_replace = Path.replace
    attempts = {"count": 0}

    def flaky_replace(path, target):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise PermissionError("temporary Windows lock")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", flaky_replace)
    store.replace([])

    assert attempts["count"] == 2
