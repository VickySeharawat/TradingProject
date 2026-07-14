from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta
import json

from trading_ai.agents.advisory import HistoricalEodContextAdvisoryAgent
from trading_ai.historical_eod_context import HistoricalEodContextStore
from trading_ai.models import FeatureSet, MarketContext, MarketSnapshot, OptionChainSnapshot


def _features() -> FeatureSet:
    return FeatureSet(
        symbol="NIFTY",
        price_vs_vwap_pct=0,
        intraday_range_pct=0,
        momentum_pct=0,
        pcr=1,
        iv=0,
        india_vix=0,
        regime_hint="test",
    )


def test_enriches_only_from_completed_prior_eod_rows(tmp_path) -> None:
    path = tmp_path / "chains.jsonl"
    start = datetime(2026, 1, 1, 15, 30)
    rows = []
    for index in range(6):
        snapshot = OptionChainSnapshot(
            underlying="NIFTY",
            expiry="2026-01-29",
            spot_price=100 + index,
            pcr=1.2,
            max_pain=100,
            call_oi={100.0: 100},
            put_oi={100.0: 150 + index},
        )
        rows.append(
            {
                "captured_at": (start + timedelta(days=index)).isoformat(),
                "snapshot": asdict(snapshot),
            }
        )
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    store = HistoricalEodContextStore(str(path))
    enriched = store.enrich(
        _features(),
        timestamp=datetime(2026, 1, 7, 10),
    )

    assert enriched.historical_eod_available is True
    assert enriched.historical_eod_date == "2026-01-06"
    assert enriched.historical_eod_return_5d_pct == 5
    signal = HistoricalEodContextAdvisoryAgent().analyze(
        MarketContext(
            snapshot=MarketSnapshot(
                symbol="NIFTY", timestamp=datetime(2026, 1, 7),
                last_price=106, open=106, high=106, low=106, close=106,
                volume=0, vwap=106,
            )
        ),
        enriched,
    )
    assert signal.opinion == "historical_eod_bullish_support"
    assert signal.influenced_decision is False
