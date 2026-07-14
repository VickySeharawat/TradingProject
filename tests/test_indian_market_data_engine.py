from datetime import date, datetime, timedelta

from trading_ai.config import (
    AppConfig,
    JournalConfig,
    MarketDataConfig,
    MarketDataProviderName,
    PositionConfig,
)
from trading_ai.agents.advisory import AdvisoryEngine
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.data_engine.indian_market_data import (
    IndianExchangeSessionPolicy,
    IndianMarketDataEngine,
    JsonlAdvisoryObservationStore,
    JsonlDepthSnapshotStore,
    JsonlNormalizedTickStore,
    JsonlOhlcCandleStore,
    JsonlOptionChainStore,
    NormalizedTick,
    StaleFeedGuard,
)
from trading_ai.models import MarketContext, MarketSnapshot, OptionChainSnapshot
from trading_ai.watchlist import PaperDecisionPipeline


class StaticProvider:
    def __init__(self, context: MarketContext) -> None:
        self.context = context

    def get_latest_context(self, symbol: str) -> MarketContext:
        return self.context


def snapshot(
    *,
    timestamp: datetime,
    last_price: float,
    volume: int,
    regime_hint: str = "live_kotak",
) -> MarketSnapshot:
    return MarketSnapshot(
        symbol="BANKNIFTY",
        timestamp=timestamp,
        last_price=last_price,
        open=last_price,
        high=last_price,
        low=last_price,
        close=last_price,
        volume=volume,
        vwap=last_price,
        oi=100,
        regime_hint=regime_hint,
    )


def test_indian_engine_builds_bounded_history_candles_and_jsonl_replay_store(tmp_path):
    first = MarketContext(snapshot=snapshot(timestamp=datetime(2026, 6, 2, 9, 15, 1), last_price=100, volume=1000))
    store = JsonlNormalizedTickStore(str(tmp_path / "indian_ticks.jsonl"))
    candle_store = JsonlOhlcCandleStore(str(tmp_path / "indian_candles.jsonl"))
    engine = IndianMarketDataEngine(
        StaticProvider(first),
        tick_history_limit=2,
        tick_store=store,
        candle_store=candle_store,
    )

    engine.process(first)
    engine.process(
        MarketContext(snapshot=snapshot(timestamp=datetime(2026, 6, 2, 9, 15, 25), last_price=102, volume=1030))
    )
    engine.process(
        MarketContext(snapshot=snapshot(timestamp=datetime(2026, 6, 2, 9, 16, 2), last_price=101, volume=1050))
    )

    completed = engine.candles.completed("BANKNIFTY")
    current = engine.candles.current("BANKNIFTY")
    ticks = store.read_symbol("BANKNIFTY")
    stored_candles = candle_store.read_symbol("BANKNIFTY")

    assert [tick.last_price for tick in engine.history.for_symbol("BANKNIFTY")] == [102, 101]
    assert len(completed) == 1
    assert (completed[0].open, completed[0].high, completed[0].low, completed[0].close) == (100, 102, 100, 102)
    assert completed[0].volume_delta == 30
    assert completed[0].vwap == 102
    assert current is not None
    assert current.open == 101
    assert current.volume_delta == 20
    assert [tick.last_price for tick in ticks] == [100, 102, 101]
    assert len(stored_candles) == 1
    assert stored_candles[0].close == 102


def test_ohlc_candle_vwap_uses_volume_weighted_trade_prices():
    engine = IndianMarketDataEngine(
        StaticProvider(
            MarketContext(
                snapshot=snapshot(
                    timestamp=datetime(2026, 6, 2, 9, 15, 1),
                    last_price=100,
                    volume=1000,
                )
            )
        )
    )

    engine.process(
        MarketContext(
            snapshot=snapshot(
                timestamp=datetime(2026, 6, 2, 9, 15, 1),
                last_price=100,
                volume=1000,
            )
        )
    )
    engine.process(
        MarketContext(
            snapshot=snapshot(
                timestamp=datetime(2026, 6, 2, 9, 15, 20),
                last_price=110,
                volume=1010,
            )
        )
    )
    engine.process(
        MarketContext(
            snapshot=snapshot(
                timestamp=datetime(2026, 6, 2, 9, 15, 40),
                last_price=120,
                volume=1030,
            )
        )
    )

    candle = engine.candles.current("BANKNIFTY")

    assert candle is not None
    assert candle.volume_delta == 30
    assert candle.vwap == (110 * 10 + 120 * 20) / 30


def test_indian_engine_partitions_candles_when_derivative_expiry_changes():
    timestamp = datetime(2026, 6, 25, 9, 15, 1)
    first = MarketContext(
        snapshot=snapshot(timestamp=timestamp, last_price=100, volume=1000),
        option_chain=OptionChainSnapshot(
            underlying="BANKNIFTY",
            expiry="25Jun2026",
            spot_price=100,
            pcr=1,
            max_pain=100,
        ),
    )
    engine = IndianMarketDataEngine(StaticProvider(first))
    engine.process(first)
    engine.process(
        MarketContext(
            snapshot=snapshot(
                timestamp=timestamp + timedelta(seconds=10),
                last_price=101,
                volume=1010,
            ),
            option_chain=OptionChainSnapshot(
                underlying="BANKNIFTY",
                expiry="30Jul2026",
                spot_price=101,
                pcr=1,
                max_pain=100,
            ),
        )
    )

    assert engine.candles.completed("BANKNIFTY")[0].derivative_expiry == "25Jun2026"
    assert engine.candles.current("BANKNIFTY").derivative_expiry == "30Jul2026"


def test_normalized_tick_store_reads_older_rows_and_rebuilds_snapshot(tmp_path):
    tick_file = tmp_path / "older_ticks.jsonl"
    tick_file.write_text(
        '{"symbol":"BANKNIFTY","timestamp":"2026-06-02T09:15:00",'
        '"last_price":100.0,"cumulative_volume":1000,"oi":10,"vwap":99.5,'
        '"best_bid":99.0,"best_ask":100.0,"bid_quantity":5,"ask_quantity":6,'
        '"regime_hint":"live_kotak"}\n',
        encoding="utf-8",
    )

    tick = JsonlNormalizedTickStore(str(tick_file)).read_all()[0]
    rebuilt = tick.to_snapshot()

    assert (rebuilt.open, rebuilt.high, rebuilt.low, rebuilt.close) == (100, 100, 100, 100)
    assert rebuilt.vwap == 99.5
    assert rebuilt.iv == 0.0
    assert rebuilt.india_vix == 0.0


def test_indian_engine_rejects_stale_live_ticks_but_allows_replay_ticks():
    stale_at = datetime.now() - timedelta(seconds=31)
    live = MarketContext(snapshot=snapshot(timestamp=stale_at, last_price=100, volume=1000))
    replay = MarketContext(
        snapshot=snapshot(
            timestamp=stale_at,
            last_price=100,
            volume=1000,
            regime_hint="replay",
        )
    )
    engine = IndianMarketDataEngine(
        StaticProvider(live),
        stale_feed_max_age_seconds=30,
        session_aware_stale_guard=False,
    )

    try:
        engine.process(live)
    except ValueError as exc:
        assert "stale" in str(exc)
    else:
        raise AssertionError("Expected a stale Indian live tick to be rejected.")

    assert engine.process(replay) is replay


def test_indian_session_policy_rejects_stale_ticks_only_during_weekday_market_hours():
    tick = NormalizedTick.from_snapshot(
        snapshot(timestamp=datetime(2026, 6, 2, 9, 15), last_price=100, volume=1000)
    )
    during_market = StaleFeedGuard(
        30,
        now=lambda: datetime(2026, 6, 2, 10, 0),
        session_policy=IndianExchangeSessionPolicy(),
    )
    after_market = StaleFeedGuard(
        30,
        now=lambda: datetime(2026, 6, 2, 16, 0),
        session_policy=IndianExchangeSessionPolicy(),
    )
    weekend = StaleFeedGuard(
        30,
        now=lambda: datetime(2026, 6, 6, 10, 0),
        session_policy=IndianExchangeSessionPolicy(),
    )

    try:
        during_market.validate(tick)
    except ValueError as exc:
        assert "stale" in str(exc)
    else:
        raise AssertionError("Expected a stale weekday market-hours tick to be rejected.")

    after_market.validate(tick)
    weekend.validate(tick)


def test_indian_session_policy_loads_json_holiday_closures(tmp_path):
    holiday_file = tmp_path / "nse_holidays.json"
    holiday_file.write_text('["2026-06-02"]', encoding="utf-8")

    policy = IndianExchangeSessionPolicy.from_json_file(str(holiday_file))

    assert policy.closed_dates == frozenset({date(2026, 6, 2)})
    assert not policy.expects_live_ticks(datetime(2026, 6, 2, 10, 0))


def test_indian_engine_persists_option_chain_snapshots_for_replay(tmp_path):
    captured_at = datetime(2026, 6, 2, 9, 15, 1)
    chain = OptionChainSnapshot(
        underlying="BANKNIFTY",
        expiry="30Jun2026",
        spot_price=55620,
        pcr=1.25,
        max_pain=55600,
        call_oi={55600.0: 100},
        put_ltp={55600.0: 210.5},
        call_best_bid={55600.0: 199.5},
        put_ask_quantity={55600.0: 75},
    )
    store = JsonlOptionChainStore(str(tmp_path / "indian_option_chains.jsonl"))
    context = MarketContext(
        snapshot=snapshot(timestamp=captured_at, last_price=55620, volume=1000),
        option_chain=chain,
    )
    engine = IndianMarketDataEngine(StaticProvider(context), option_chain_store=store)

    engine.process(context)

    captures = store.read_underlying("BANKNIFTY")
    assert len(captures) == 1
    assert captures[0].captured_at == captured_at
    assert captures[0].snapshot == chain


def test_indian_engine_persists_underlying_and_option_depth_history(tmp_path):
    captured_at = datetime(2026, 6, 8, 9, 15)
    context = MarketContext(
        snapshot=MarketSnapshot(
            symbol="BANKNIFTY",
            timestamp=captured_at,
            last_price=100,
            open=100,
            high=100,
            low=100,
            close=100,
            volume=0,
            vwap=100,
            best_bid=99,
            best_ask=101,
            bid_quantity=20,
            ask_quantity=30,
        ),
        option_chain=OptionChainSnapshot(
            underlying="BANKNIFTY",
            expiry="25Jun2026",
            spot_price=100,
            pcr=1,
            max_pain=100,
            call_best_bid={100.0: 9.5},
            call_best_ask={100.0: 10.5},
            call_bid_quantity={100.0: 40},
            call_ask_quantity={100.0: 50},
        ),
    )
    store = JsonlDepthSnapshotStore(str(tmp_path / "depth.jsonl"))

    IndianMarketDataEngine(StaticProvider(context), depth_store=store).process(context)

    rows = store.read_all()
    assert len(rows) == 2
    assert rows[0].instrument_kind == "underlying"
    assert rows[1].option_type == "CE"
    assert rows[1].expiry == "25Jun2026"
    assert rows[1].bid_quantity == 40


def test_indian_capture_persists_advisory_observations_without_decisions(tmp_path):
    captured_at = datetime(2026, 6, 2, 9, 15, 1)
    context = MarketContext(
        snapshot=snapshot(timestamp=captured_at, last_price=55620, volume=1000),
        option_chain=OptionChainSnapshot(
            underlying="BANKNIFTY",
            expiry="30Jun2026",
            spot_price=55620,
            pcr=1.25,
            max_pain=55600,
        ),
    )
    store = JsonlAdvisoryObservationStore(str(tmp_path / "indian_advisory.jsonl"))
    features = FeatureEngine().build(context)
    advisory_signals = AdvisoryEngine().analyze(context, features)

    store.append(
        captured_at=captured_at,
        features=features,
        advisory_signals=advisory_signals,
    )

    rows = store.read_symbol("BANKNIFTY")
    assert len(rows) == 1
    assert rows[0]["captured_at"] == captured_at.isoformat()
    assert rows[0]["features"]["symbol"] == "BANKNIFTY"
    assert len(rows[0]["advisory_signals"]) == len(advisory_signals)
    assert rows[0]["advisory_signals"][0]["influenced_decision"] is False


def test_pipeline_wraps_indian_providers_but_keeps_delta_separate():
    indian_pipeline = PaperDecisionPipeline(
        AppConfig(
            journal=JournalConfig(enabled=False),
            positions=PositionConfig(enabled=False),
        )
    )
    delta_pipeline = PaperDecisionPipeline(
        AppConfig(
            market_data=MarketDataConfig(provider=MarketDataProviderName.DELTA),
            journal=JournalConfig(enabled=False),
            positions=PositionConfig(enabled=False),
        )
    )

    assert isinstance(indian_pipeline.market_data_provider, IndianMarketDataEngine)
    assert not isinstance(delta_pipeline.market_data_provider, IndianMarketDataEngine)


def test_pipeline_primes_read_only_feature_and_advisory_history(tmp_path):
    started_at = datetime(2026, 6, 2, 9, 15)
    tick_store = JsonlNormalizedTickStore(str(tmp_path / "ticks.jsonl"))
    for index in range(34):
        tick_store.append(
            NormalizedTick.from_snapshot(
                snapshot(
                    timestamp=started_at + timedelta(minutes=index),
                    last_price=100 + index,
                    volume=1000 + index,
                )
            )
        )
    advisory_store = JsonlAdvisoryObservationStore(str(tmp_path / "advisories.jsonl"))
    context = MarketContext(
        snapshot=snapshot(timestamp=started_at, last_price=100, volume=1000)
    )
    features = FeatureEngine().build(context)
    advisory_store.append(
        captured_at=started_at,
        features=features,
        advisory_signals=AdvisoryEngine().analyze(context, features),
    )
    pipeline = PaperDecisionPipeline(
        AppConfig(
            market_data=MarketDataConfig(
                indian_feature_history_file=str(tick_store.file_path),
                indian_advisory_history_file=str(advisory_store.file_path),
            ),
            journal=JournalConfig(enabled=False),
            positions=PositionConfig(enabled=False),
        )
    )

    warmed = pipeline.feature_engine.build(
        MarketContext(
            snapshot=snapshot(
                timestamp=started_at + timedelta(minutes=34),
                last_price=134,
                volume=1034,
            )
        )
    )

    assert warmed.technical_history_count == 34
    assert pipeline.advisory_engine.memory._history["BANKNIFTY"]

