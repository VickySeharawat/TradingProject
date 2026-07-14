from datetime import datetime

from tools.indian_capture_report import build_report
from trading_ai.agents.advisory import AdvisoryEngine
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.data_engine.indian_market_data import (
    JsonlAdvisoryObservationStore,
    JsonlDepthSnapshotStore,
    JsonlNormalizedTickStore,
    JsonlOhlcCandleStore,
    JsonlOptionChainStore,
    NormalizedTick,
    OhlcCandle,
)
from trading_ai.data_engine.breadth import (
    ConstituentQuote,
    JsonlMarketBreadthStore,
    MarketBreadthCalculator,
)
from trading_ai.models import MarketContext, MarketSnapshot, OptionChainSnapshot


def test_capture_report_summarizes_freshness_depth_and_advisories(tmp_path):
    captured_at = datetime(2026, 6, 2, 9, 15)
    snapshot = MarketSnapshot(
        symbol="BANKNIFTY",
        timestamp=captured_at,
        last_price=55620,
        open=55600,
        high=55650,
        low=55590,
        close=55620,
        volume=1000,
        vwap=55610,
        oi=100,
    )
    chain = OptionChainSnapshot(
        underlying="BANKNIFTY",
        expiry="30Jun2026",
        spot_price=55620,
        pcr=1.2,
        max_pain=55600,
        call_oi={55600.0: 100},
        put_oi={55600.0: 120},
        call_best_bid={55600.0: 200},
        put_best_ask={55600.0: 210},
        call_bid_quantity={55600.0: 50},
        put_ask_quantity={55600.0: 75},
    )
    context = MarketContext(snapshot=snapshot, option_chain=chain)
    tick_file = tmp_path / "ticks.jsonl"
    candle_file = tmp_path / "candles.jsonl"
    chain_file = tmp_path / "chains.jsonl"
    advisory_file = tmp_path / "advisories.jsonl"
    depth_file = tmp_path / "depth.jsonl"
    breadth_file = tmp_path / "breadth.jsonl"

    JsonlNormalizedTickStore(str(tick_file)).append(NormalizedTick.from_snapshot(snapshot))
    JsonlOhlcCandleStore(str(candle_file)).append(
        OhlcCandle(
            symbol="BANKNIFTY",
            interval_start=captured_at,
            interval_seconds=60,
            open=55600,
            high=55650,
            low=55590,
            close=55620,
            volume_delta=100,
            oi=100,
            vwap=55610,
        )
    )
    JsonlOptionChainStore(str(chain_file)).append(chain, captured_at=captured_at)
    features = FeatureEngine().build(context)
    JsonlAdvisoryObservationStore(str(advisory_file)).append(
        captured_at=captured_at,
        features=features,
        advisory_signals=AdvisoryEngine().analyze(context, features),
    )
    JsonlDepthSnapshotStore(str(depth_file)).append_context(context)
    breadth = MarketBreadthCalculator().calculate(
        "BANKNIFTY",
        [
            ConstituentQuote(
                "HDFCBANK",
                "BANKS",
                captured_at,
                101,
                100,
                100,
                100.5,
            )
        ],
    )
    JsonlMarketBreadthStore(str(breadth_file)).append(breadth)

    report = build_report(
        tick_file=str(tick_file),
        candle_file=str(candle_file),
        option_chain_file=str(chain_file),
        advisory_file=str(advisory_file),
        depth_file=str(depth_file),
        breadth_file=str(breadth_file),
        max_age_seconds=30,
        now=datetime(2026, 6, 2, 9, 15, 20),
    )

    assert report["symbols"]["BANKNIFTY"]["fresh"] is True
    assert report["symbols"]["BANKNIFTY"]["completed_candles"] == 1
    assert report["symbols"]["BANKNIFTY"]["advisory_agents"] == 24
    assert report["option_chains"]["BANKNIFTY"]["best_level_depth_available"] is True
    assert report["option_chains"]["BANKNIFTY"]["total_best_level_depth_quantity"] == 125
    assert report["quality"]["status"] == "healthy"
    assert report["quality"]["depth_rows"] == 2
    assert report["quality"]["latest_breadth_coverage"] == 1

