from datetime import datetime, timedelta

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder.research import candle_integrity_report, run_research_protocol
from trading_ai.strategy_builder.schema import migrate_profile_to_strategy


def _candles(count: int, *, gap_at: int | None = None) -> list[OhlcCandle]:
    start = datetime(2026, 1, 1)
    rows = []
    for index in range(count):
        minute = index + (1 if gap_at is not None and index >= gap_at else 0)
        price = 100 + index * 0.1
        rows.append(OhlcCandle(
            symbol="BTCUSD",
            interval_start=start + timedelta(minutes=minute),
            interval_seconds=60,
            open=price,
            high=price + 1,
            low=price - 1,
            close=price + 0.25,
            volume_delta=10,
            oi=0,
            vwap=price + 0.1,
            tick_count=1,
        ))
    return rows


def test_candle_integrity_report_detects_missing_bucket() -> None:
    clean = candle_integrity_report(_candles(200), symbol="BTCUSD")
    gapped = candle_integrity_report(_candles(200, gap_at=100), symbol="BTCUSD")

    assert clean["passed"] is True
    assert clean["completeness"] == 1.0
    assert gapped["gap_count"] == 1
    assert gapped["completeness"] < 1.0


def test_research_protocol_returns_chronological_oos_and_walk_forward() -> None:
    strategy = migrate_profile_to_strategy(
        "research",
        {
            "name": "Research",
            "market": "crypto",
            "entry_gate_enabled": True,
            "min_trend_score": 100,
            "trend_rules": [
                {"id": "ema", "timeframe": "15m", "indicator": "ema_fast_slow", "weight": 100, "required": True},
            ],
            "risk_limits": {"stop_loss": 10, "target": 20},
        },
        symbols=["BTCUSD"],
    )
    strategy["condition_groups"][0]["rules"][0]["params"] = {"fast": 2, "slow": 3}

    report = run_research_protocol(
        strategy,
        _candles(900),
        symbol="BTCUSD",
        warmup_frames=3,
        walk_forward_segments=4,
    )

    assert report["integrity"]["passed"] is True
    assert report["frame_count"] == 60
    assert report["historical"]["frame_count"] + report["out_of_sample"]["frame_count"] == 57
    assert report["walk_forward"]["segment_count"] >= 4
