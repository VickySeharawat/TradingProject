from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from trading_ai.strategy_builder import (
    chronological_split,
    evaluate_promotion_gate,
    ForwardPaperTracker,
    frames_from_candles,
    migrate_profile_to_strategy,
    run_backtest,
    run_walk_forward,
)
from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder.backtester import frames_with_strategy_signals
from trading_ai.strategy_builder.runtime import StrategyBuilderRuntimeService


def definition() -> dict:
    strategy = migrate_profile_to_strategy(
        "test",
        {
            "name": "Test",
            "market": "crypto",
            "min_trend_score": 50,
            "min_strategy_confirmation": 0,
            "entry_gate_enabled": True,
            "trend_rules": [{"id": "trend", "timeframe": "1m", "indicator": "ema_9_21", "weight": 100, "required": True}],
            "risk_limits": {"stop_loss": 1, "target": 2},
        },
    )
    return strategy


def test_cached_strategy_signals_match_normal_backtest() -> None:
    strategy = definition()
    frames = [
        {
            "timestamp": f"2026-01-01T0{index}:00:00",
            "price": 100 + index,
            "open": 100 + index,
            "high": 102 + index,
            "low": 99 + index,
            "rule_values": {
                "trend": {"available": True, "direction": direction},
            },
        }
        for index, direction in enumerate(("bullish", "bullish", "bearish", "bearish"))
    ]

    normal = run_backtest(strategy, frames)
    cached = run_backtest(strategy, frames_with_strategy_signals(strategy, frames))

    assert cached["metrics"] == normal["metrics"]
    assert cached["trades"] == normal["trades"]


def frame(index: int, price: float, direction: str) -> dict:
    return {
        "timestamp": f"2026-06-20T00:0{index}:00Z",
        "price": price,
        "rule_values": {"trend": {"direction": direction, "reason": direction, "is_stale": False}},
    }


def test_backtest_uses_next_frame_execution_and_cost_model() -> None:
    report = run_backtest(
        definition(),
        [frame(0, 100, "bullish"), frame(1, 101, "bullish"), frame(2, 104, "bearish"), frame(3, 103, "bearish")],
        fee_bps=0,
        slippage_bps=0,
        funding_bps=10,
    )

    assert report["assumptions"]["execution"] == "next_frame"
    assert report["assumptions"]["funding_bps"] == 10
    assert report["trades"][0]["entry_price"] == 101
    assert report["trades"][0]["funding_cost"] == 0.101
    assert report["trades"][0]["exit_reason"] == "target"
    assert report["metrics"]["net_pnl"] > 0
    assert report["equity_curve"][0]["trade"] == 1
    assert report["equity_curve"][0]["equity"] == report["trades"][0]["net_pnl"]
    assert report["distribution"]["wins"] >= 1
    assert report["distribution"]["best_trade"] >= report["distribution"]["worst_trade"]
    assert report["distribution"]["long_trades"] >= 1
    assert report["distribution"]["short_trades"] >= 0
    assert report["distribution"]["average_r"] != 0


def test_backtest_supports_realistic_entry_fill_modes() -> None:
    frames = [
        frame(0, 100, "bullish"),
        {
            **frame(1, 102, "bullish"),
            "open": 100,
            "high": 105,
            "low": 95,
            "close": 102,
            "spread_pct": 0.2,
        },
        frame(2, 103, "bullish"),
    ]

    best = run_backtest(definition(), frames, fee_bps=0, slippage_bps=0, fill_mode="best")
    worst = run_backtest(definition(), frames, fee_bps=0, slippage_bps=0, fill_mode="worst")
    mid = run_backtest(definition(), frames, fee_bps=0, slippage_bps=0, fill_mode="mid")
    spread = run_backtest(definition(), frames, fee_bps=0, slippage_bps=0, fill_mode="spread_adjusted")

    assert best["assumptions"]["fill_mode"] == "best"
    assert best["trades"][0]["entry_price"] == 95
    assert worst["trades"][0]["entry_price"] == 105
    assert mid["trades"][0]["entry_price"] == 101
    assert spread["trades"][0]["entry_price"] == 100.1


def test_backtest_resolves_percent_stop_and_r_multiple_target_at_entry() -> None:
    strategy = definition()
    strategy["risk_policy"].update({
        "stop_loss": 1,
        "stop_unit": "percent",
        "target": 2,
        "target_unit": "r_multiple",
    })
    frames = [
        frame(0, 100, "bullish"),
        {**frame(1, 100, "bullish"), "open": 100, "high": 100.5, "low": 99.5, "close": 100},
        {**frame(2, 103, "bullish"), "open": 100, "high": 103, "low": 100, "close": 103},
    ]

    report = run_backtest(strategy, frames, fee_bps=0, slippage_bps=0)

    assert report["trades"][0]["entry_price"] == 100
    assert report["trades"][0]["exit_price"] == 102
    assert report["trades"][0]["initial_risk"] == 1
    assert report["trades"][0]["r_multiple"] == 2


def test_backtest_resolves_atr_risk_and_equity_position_size() -> None:
    strategy = definition()
    strategy["risk_policy"].update({
        "stop_loss": 2,
        "stop_unit": "atr",
        "target": 1.5,
        "target_unit": "r_multiple",
        "risk_per_trade_pct": 1,
        "lot_size": 0.001,
        "max_leverage": 2,
    })
    frames = [
        frame(0, 100, "bullish"),
        {**frame(1, 100, "bullish"), "atr": 2, "open": 100, "high": 101, "low": 99, "close": 100},
        {**frame(2, 107, "bullish"), "open": 101, "high": 107, "low": 100, "close": 107},
    ]

    report = run_backtest(
        strategy,
        frames,
        fee_bps=0,
        slippage_bps=0,
        initial_capital=10_000,
    )

    trade = report["trades"][0]
    assert trade["quantity"] == 25
    assert trade["initial_risk"] == 100
    assert trade["exit_price"] == 106
    assert trade["net_pnl"] == 150
    assert report["metrics"]["net_return_pct"] == 1.5
    assert report["equity_curve"][0]["account_equity"] == 10_150


def test_backtest_moves_stop_to_breakeven_only_after_activation_candle() -> None:
    strategy = definition()
    strategy["risk_policy"].update({"stop_loss": 10, "target": 0})
    strategy["exit_action"] = {"parameters": {"breakeven_after_r": 0.5}}
    frames = [
        frame(0, 100, "bullish"),
        {**frame(1, 104, "bullish"), "open": 100, "high": 106, "low": 100, "close": 104},
        {**frame(2, 101, "bullish"), "open": 104, "high": 105, "low": 99, "close": 101},
    ]

    report = run_backtest(strategy, frames, fee_bps=0, slippage_bps=0)

    assert report["trades"][0]["exit_reason"] == "breakeven_stop"
    assert report["trades"][0]["exit_price"] == 100


def test_backtest_uses_atr_trailing_stop_from_next_candle() -> None:
    strategy = definition()
    strategy["risk_policy"].update({"stop_loss": 10, "target": 0})
    strategy["exit_action"] = {
        "parameters": {"trailing_after_r": 0.5, "trailing_atr_multiplier": 1},
    }
    frames = [
        frame(0, 100, "bullish"),
        {**frame(1, 108, "bullish"), "atr": 2, "open": 100, "high": 110, "low": 100, "close": 108},
        {**frame(2, 108, "bullish"), "atr": 2, "open": 108, "high": 109, "low": 107, "close": 108},
    ]

    report = run_backtest(strategy, frames, fee_bps=0, slippage_bps=0)

    assert report["trades"][0]["exit_reason"] == "trailing_stop"
    assert report["trades"][0]["exit_price"] == 108


def test_backtest_closes_at_candle_time_stop() -> None:
    strategy = definition()
    strategy["risk_policy"].update({"stop_loss": 0, "target": 0})
    strategy["exit_action"] = {"parameters": {"time_stop_candles": 2}}
    frames = [
        frame(0, 100, "bullish"),
        {**frame(1, 101, "bullish"), "open": 100, "high": 102, "low": 99, "close": 101},
        {**frame(2, 103, "bullish"), "open": 101, "high": 104, "low": 100, "close": 103},
    ]

    report = run_backtest(strategy, frames, fee_bps=0, slippage_bps=0)

    assert report["trades"][0]["exit_reason"] == "time_stop"
    assert report["trades"][0]["exit_price"] == 103


def test_backtest_fills_percent_pullback_limit_on_later_candle() -> None:
    strategy = definition()
    strategy["entry_action"] = {
        "enabled": True,
        "mode": "percent_pullback",
        "max_pullback_value": 1,
        "max_pullback_unit": "percent",
        "timeout_candles": 2,
        "fallback": "skip",
    }
    strategy["risk_policy"].update({"stop_loss": 0, "target": 0})
    frames = [
        {**frame(0, 100, "bullish"), "close": 100},
        {**frame(1, 101, "bullish"), "open": 100, "high": 102, "low": 99.5, "close": 101},
        {**frame(2, 103, "bullish"), "open": 101, "high": 104, "low": 98.5, "close": 103},
    ]

    report = run_backtest(strategy, frames, fee_bps=0, slippage_bps=0)

    assert report["trades"][0]["entry_time"] == frames[2]["timestamp"]
    assert report["trades"][0]["entry_price"] == 99


def test_backtest_pullback_timeout_can_fallback_to_market() -> None:
    strategy = definition()
    strategy["entry_action"] = {
        "enabled": True,
        "mode": "atr_pullback",
        "max_pullback_value": 1,
        "max_pullback_unit": "atr",
        "timeout_candles": 2,
        "fallback": "market_on_timeout",
    }
    strategy["risk_policy"].update({"stop_loss": 0, "target": 0})
    frames = [
        {**frame(0, 100, "bullish"), "atr": 5, "close": 100},
        {**frame(1, 102, "bullish"), "open": 101, "high": 103, "low": 100, "close": 102},
        {**frame(2, 104, "bullish"), "open": 103, "high": 105, "low": 101, "close": 104},
    ]

    report = run_backtest(strategy, frames, fee_bps=0, slippage_bps=0)

    assert report["trades"][0]["entry_time"] == frames[2]["timestamp"]
    assert report["trades"][0]["entry_price"] == 103


def test_backtest_applies_event_time_funding_and_short_receives_positive_rate() -> None:
    strategy = definition()
    strategy["risk_policy"].update({"stop_loss": 0, "target": 0})
    frames = [
        frame(0, 100, "bearish"),
        {**frame(1, 100, "bearish"), "open": 100, "funding_rate": 0.1},
        {**frame(2, 100, "bearish"), "funding_rate": 0.1},
    ]

    report = run_backtest(strategy, frames, fee_bps=0, slippage_bps=0, funding_bps=99)

    trade = report["trades"][0]
    assert trade["funding_cost"] == -0.2
    assert trade["net_pnl"] == 0.2


def test_backtest_aggregates_partial_exit_legs_as_one_trade() -> None:
    strategy = definition()
    strategy["risk_policy"].update({"stop_loss": 10, "target": 0})
    strategy["exit_action"] = {
        "legs": [
            {"type": "take_profit", "qty_pct": 50, "r": 1},
            {"type": "take_profit", "qty_pct": 50, "r": 2},
        ],
    }
    frames = [
        frame(0, 100, "bullish"),
        {**frame(1, 100, "bullish"), "open": 100, "high": 105, "low": 99},
        {**frame(2, 121, "bullish"), "open": 105, "high": 121, "low": 104},
    ]

    report = run_backtest(strategy, frames, fee_bps=0, slippage_bps=0)

    assert report["metrics"]["total_trades"] == 1
    assert report["trades"][0]["partial_exits"] == 2
    assert report["trades"][0]["exit_reason"] == "partial_targets"
    assert report["trades"][0]["net_pnl"] == 15


def test_runtime_replay_scrubs_historical_rule_decisions() -> None:
    runtime = StrategyBuilderRuntimeService(
        strategy_profiles=SimpleNamespace(),
        strategy_builder=SimpleNamespace(),
        indicator_registry=SimpleNamespace(),
        validation_reports=SimpleNamespace(),
        forward_paper_tracker=SimpleNamespace(),
        testnet_validation=SimpleNamespace(),
        candle_file="unused.jsonl",
        intelligence_provider=lambda: {},
    )

    report = runtime.replay({
        "strategy": definition(),
        "frames": [frame(0, 100, "bearish"), frame(1, 101, "bullish")],
        "index": 1,
    })

    assert report["frame_count"] == 2
    assert report["index"] == 1
    assert report["preview"]["passed"] is True
    assert report["timeline"][0]["decision"]


def test_runtime_replay_timeline_tracks_selected_frame_window() -> None:
    runtime = StrategyBuilderRuntimeService(
        strategy_profiles=SimpleNamespace(),
        strategy_builder=SimpleNamespace(),
        indicator_registry=SimpleNamespace(),
        validation_reports=SimpleNamespace(),
        forward_paper_tracker=SimpleNamespace(),
        testnet_validation=SimpleNamespace(),
        candle_file="unused.jsonl",
        intelligence_provider=lambda: {},
    )

    report = runtime.replay({
        "strategy": definition(),
        "frames": [
            frame(0, 100, "bearish"),
            frame(1, 101, "bullish"),
            frame(2, 102, "bullish"),
            frame(3, 103, "bearish"),
        ],
        "index": 1,
        "limit": 2,
    })

    assert [row["index"] for row in report["timeline"]] == [0, 1]
    assert report["timeline"][-1]["price"] == 101
    assert all(row["index"] <= report["index"] for row in report["timeline"])


def test_runtime_parameter_compare_ranks_bounded_variants() -> None:
    runtime = StrategyBuilderRuntimeService(
        strategy_profiles=SimpleNamespace(),
        strategy_builder=SimpleNamespace(),
        indicator_registry=SimpleNamespace(),
        validation_reports=SimpleNamespace(),
        forward_paper_tracker=SimpleNamespace(),
        testnet_validation=SimpleNamespace(),
        candle_file="unused.jsonl",
        intelligence_provider=lambda: {},
    )

    report = runtime.compare({
        "strategy": definition(),
        "frames": [frame(0, 100, "bullish"), frame(1, 101, "bullish"), frame(2, 104, "bullish")],
        "grid": {"minimum_score": [50, 70], "fill_mode": ["next_open", "worst"]},
        "fee_bps": 0,
        "slippage_bps": 0,
        "funding_bps": 3,
    })

    assert report["variant_count"] == 4
    assert [row["rank"] for row in report["rows"]] == [1, 2, 3, 4]
    assert report["rows"][0]["parameters"]["minimum_score"] in {50, 70}
    assert report["rows"][0]["assumptions"]["funding_bps"] == 3
    assert "net_pnl" in report["rows"][0]["metrics"]


def test_runtime_backtest_report_includes_go_live_quality_checklist() -> None:
    saved_reports = []
    runtime = StrategyBuilderRuntimeService(
        strategy_profiles=SimpleNamespace(),
        strategy_builder=SimpleNamespace(),
        indicator_registry=SimpleNamespace(),
        validation_reports=SimpleNamespace(save=lambda _strategy_id, report: saved_reports.append(report) or report),
        forward_paper_tracker=SimpleNamespace(report=lambda: {"duration_days": 0, "reconciliation_errors": 0, "clean": True}),
        testnet_validation=SimpleNamespace(report=lambda: {"passed": False}),
        candle_file="unused.jsonl",
        intelligence_provider=lambda: {},
    )
    frames = [
        {**frame(0, 100, "bullish"), "rule_values": {"trend": {"direction": "bullish", "is_stale": False, "warmup": {"passed": True}}}},
        {**frame(1, 101, "bullish"), "rule_values": {"trend": {"direction": "bullish", "is_stale": False, "warmup": {"passed": True}}}},
        {**frame(2, 104, "bearish"), "rule_values": {"trend": {"direction": "bearish", "is_stale": False, "warmup": {"passed": True}}}},
        {**frame(3, 103, "bearish"), "rule_values": {"trend": {"direction": "bearish", "is_stale": False, "warmup": {"passed": True}}}},
    ]

    report = runtime.backtest({"strategy": definition(), "frames": frames, "fee_bps": 5, "slippage_bps": 2})
    checklist = report["quality_checklist"]

    assert saved_reports == [report]
    assert checklist["checks"]["strategy_schema_validates"]["passed"] is True
    assert checklist["checks"]["rule_evidence_generated"]["passed"] is True
    assert checklist["checks"]["candle_warmup_complete"]["passed"] is True
    assert checklist["checks"]["no_stale_source_data"]["passed"] is True
    assert checklist["checks"]["backtest_fees_slippage"] == {
        "passed": True,
        "source": "historical_assumptions",
        "fee_bps": 5.0,
        "slippage_bps": 2.0,
    }
    assert checklist["checks"]["out_of_sample_completed"]["passed"] is True
    assert checklist["checks"]["product_ids_resolved"]["passed"] is False
    assert checklist["checks"]["testnet_execution_completed"]["passed"] is False
    assert "operator_approval_recorded" in checklist["failed_checks"]


def test_chronological_oos_walk_forward_and_promotion_remain_separate() -> None:
    frames = [frame(index, 100 + index, "bullish") for index in range(8)]
    training, out_of_sample = chronological_split(frames, out_of_sample_fraction=0.25)
    backtest = run_backtest(definition(), training, fee_bps=0, slippage_bps=0)
    oos = run_backtest(definition(), out_of_sample, fee_bps=0, slippage_bps=0)
    walk = run_walk_forward(definition(), frames, window_size=4, fee_bps=0, slippage_bps=0)
    gate = evaluate_promotion_gate(
        backtest,
        oos,
        walk,
        forward_paper_days=7,
        thresholds={"backtest_trades": 1, "out_of_sample_trades": 1, "profit_factor": 0},
    )

    assert len(training) == 6
    assert len(out_of_sample) == 2
    assert walk["segment_count"] == 2
    assert gate["live_eligible"] is False
    assert gate["passed"] is False
    assert "positive_expectancy" in gate["failed_checks"]


def test_live_eligibility_requires_validation_testnet_and_operator_approval() -> None:
    profitable = {"metrics": {"total_trades": 100, "expectancy": 1, "profit_factor": 2, "max_drawdown": 5}}
    oos = {"metrics": {"total_trades": 30, "expectancy": 1, "profit_factor": 2, "max_drawdown": 5}}
    walk = {"stable": True}

    waiting = evaluate_promotion_gate(profitable, oos, walk, forward_paper_days=7)
    eligible = evaluate_promotion_gate(
        profitable,
        oos,
        walk,
        forward_paper_days=7,
        testnet_execution_passed=True,
        operator_approved=True,
    )

    assert waiting["testnet_eligible"] is True
    assert waiting["live_eligible"] is False
    assert eligible["live_eligible"] is True


def test_completed_candles_generate_point_in_time_frames_and_conservative_intrabar_fills() -> None:
    strategy = migrate_profile_to_strategy(
        "vwap",
        {
            "name": "VWAP",
            "market": "crypto",
            "entry_gate_enabled": True,
            "min_trend_score": 0,
            "min_strategy_confirmation": 0,
            "trend_rules": [{"id": "vwap", "timeframe": "1m", "indicator": "vwap", "weight": 100, "required": True}],
            "risk_limits": {"stop_loss": 1, "target": 2},
        },
    )
    start = datetime(2026, 6, 20, 10, 0)
    candles = [
        OhlcCandle(
            symbol="BTCUSD",
            interval_start=start + timedelta(minutes=index),
            interval_seconds=60,
            open=100 + index,
            high=102 + index,
            low=98 + index,
            close=101 + index,
            volume_delta=10,
            oi=1000 + index,
            vwap=100 + index,
        )
        for index in range(6)
    ]

    frames = frames_from_candles(strategy, candles, symbol="BTCUSD")
    report = run_backtest(strategy, frames, fee_bps=0, slippage_bps=0)

    assert len(frames) == 6
    assert frames[0]["rule_values"]["vwap"]["direction"] == "bullish"
    assert report["trades"][0]["entry_price"] == candles[1].open
    assert report["trades"][0]["exit_reason"] == "stop"


def test_homogeneous_15m_strategy_generates_one_frame_per_completed_bucket() -> None:
    strategy = migrate_profile_to_strategy(
        "fifteen_minute",
        {
            "name": "15m strategy",
            "market": "crypto",
            "entry_gate_enabled": True,
            "min_trend_score": 100,
            "trend_rules": [
                {"id": "ema", "timeframe": "15m", "indicator": "ema_fast_slow", "weight": 100, "required": True},
            ],
            "risk_limits": {"stop_loss": 0, "target": 0},
        },
        symbols=["BTCUSD"],
    )
    strategy["condition_groups"][0]["rules"][0]["params"] = {"fast": 2, "slow": 3}
    start = datetime(2026, 1, 1, 0, 0)
    candles = [
        OhlcCandle(
            symbol="BTCUSD",
            interval_start=start + timedelta(minutes=index),
            interval_seconds=60,
            open=100 + index,
            high=101 + index,
            low=99 + index,
            close=100.5 + index,
            volume_delta=1,
            oi=0,
            vwap=100.5 + index,
            tick_count=1,
        )
        for index in range(30)
    ]

    frames = frames_from_candles(strategy, candles, symbol="BTCUSD")

    assert len(frames) == 2
    assert frames[0]["timestamp"] == start.isoformat()
    assert frames[1]["open"] == candles[15].open


def test_forward_paper_tracker_persists_duration_and_cleanliness(tmp_path) -> None:
    tracker = ForwardPaperTracker(str(tmp_path / "forward.json"))
    started = datetime(2026, 6, 1, tzinfo=timezone.utc)
    tracker.record_iteration(
        "strategy",
        decisions=2,
        accepted_decisions=1,
        closed_trades=1,
        now=started,
    )
    tracker.record_iteration(
        "strategy",
        decisions=2,
        accepted_decisions=0,
        reconciliation_errors=1,
        now=started + timedelta(days=8),
    )

    report = ForwardPaperTracker(str(tmp_path / "forward.json")).report(now=started + timedelta(days=8))

    assert report["duration_days"] == 8
    assert report["iterations"] == 2
    assert report["closed_trades"] == 1
    assert report["clean"] is False

