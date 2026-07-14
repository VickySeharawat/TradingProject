from datetime import datetime

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder.historical_features import (
    HistoricalMetric,
    enrich_frames_with_delta_metrics,
)


def test_historical_metrics_are_point_in_time_and_funding_is_event_only() -> None:
    definition = {
        "condition_groups": [{
            "rules": [
                {"id": "funding", "type": "market_condition", "metric": "funding_rate_abs"},
                {"id": "oi", "type": "indicator_condition", "indicator": "open_interest_change"},
            ],
        }],
    }
    metrics = [
        HistoricalMetric("BTCUSD", "mark", datetime(2026, 1, 1, 5, 29), 99),
        HistoricalMetric("BTCUSD", "funding", datetime(2026, 1, 1, 5, 29), 0.01),
        HistoricalMetric("BTCUSD", "oi", datetime(2026, 1, 1, 5, 29), 1000),
        HistoricalMetric("BTCUSD", "mark", datetime(2026, 1, 1, 5, 44), 101),
        HistoricalMetric("BTCUSD", "funding", datetime(2026, 1, 1, 5, 44), 0.02),
        HistoricalMetric("BTCUSD", "oi", datetime(2026, 1, 1, 5, 44), 1100),
    ]
    frames = [
        {"timestamp": "2026-01-01T05:15:00", "price": 100, "rule_values": {}},
        {"timestamp": "2026-01-01T05:30:00", "price": 102, "rule_values": {}},
    ]

    enriched = enrich_frames_with_delta_metrics(definition, frames, metrics, symbol="BTCUSD")

    assert "funding_rate" not in enriched[0]
    assert enriched[1]["funding_rate"] == 0.01
    assert enriched[1]["funding_event_count"] == 1
    assert enriched[1]["mark_price"] == 101
    assert enriched[1]["oi_change"] == 100
    assert enriched[1]["rule_values"]["funding"]["value"] == 0.02
    assert enriched[1]["rule_values"]["oi"]["value"] == 100


def test_four_hour_frame_captures_settlement_inside_candle() -> None:
    metrics = [
        HistoricalMetric("BTCUSD", "funding", datetime(2026, 1, 1, 5, 30), 0.01),
        HistoricalMetric("BTCUSD", "funding", datetime(2026, 1, 1, 9, 30), 0.02),
    ]
    frames = [
        {"timestamp": "2026-01-01T04:00:00", "price": 100},
        {"timestamp": "2026-01-01T08:00:00", "price": 101},
    ]

    enriched = enrich_frames_with_delta_metrics({}, frames, metrics, symbol="BTCUSD")

    assert enriched[0]["funding_rate"] == 0.01
    assert "funding_rate" not in enriched[1]


def test_peer_candles_add_rolling_point_in_time_correlation() -> None:
    frames = [
        {"timestamp": f"2026-01-01T00:0{index}:00", "price": 100 + index}
        for index in range(4)
    ]
    peers = [
        OhlcCandle(
            symbol="ETHUSD", interval_start=datetime(2026, 1, 1, 0, index),
            interval_seconds=60, open=200 + index, high=201 + index,
            low=199 + index, close=200 + index, volume_delta=1, oi=0,
            vwap=200 + index, tick_count=1,
        )
        for index in range(4)
    ]

    enriched = enrich_frames_with_delta_metrics(
        {}, frames, [], symbol="BTCUSD", peer_candles=peers, correlation_lookback=2,
    )

    assert enriched[-1]["btc_eth_correlation"] > 0.99
