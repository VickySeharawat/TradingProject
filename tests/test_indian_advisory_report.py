from datetime import datetime

from tools.indian_advisory_report import build_report
from trading_ai.agents.advisory import AdvisoryEngine
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.data_engine.indian_market_data import JsonlAdvisoryObservationStore
from trading_ai.models import MarketContext, MarketSnapshot


def test_advisory_report_summarizes_latest_agent_observations(tmp_path):
    captured_at = datetime(2026, 6, 2, 9, 15)
    context = MarketContext(
        snapshot=MarketSnapshot(
            symbol="BANKNIFTY",
            timestamp=captured_at,
            last_price=55620,
            open=55600,
            high=55650,
            low=55590,
            close=55620,
            volume=1000,
            vwap=55610,
        )
    )
    features = FeatureEngine().build(context)
    store = JsonlAdvisoryObservationStore(str(tmp_path / "advisories.jsonl"))
    store.append(
        captured_at=captured_at,
        features=features,
        advisory_signals=AdvisoryEngine().analyze(context, features),
    )

    report = build_report(advisory_file=str(store.file_path))
    summary = report["symbols"]["BANKNIFTY"]

    assert report["observation_count"] == 1
    assert summary["technical_history_count"] == 0
    assert summary["agents"]["technical_trend_advisory_agent"]["influenced_decision"] is False
    assert "short_term_advisory_memory" in summary["agents"]
    assert "crypto_market_context_agent" not in summary["agents"]
    assert summary["agents"]["short_term_advisory_memory"]["opinion"] == "short_term_memory_started"

