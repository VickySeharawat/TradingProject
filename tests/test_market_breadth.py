from datetime import datetime

import pytest

from trading_ai.agents.advisory import SectorRotationAgent
from trading_ai.config import AppConfig, JournalConfig, MarketDataConfig, PositionConfig
from trading_ai.data_engine.breadth import (
    ConstituentDefinition,
    ConstituentQuote,
    JsonlMarketBreadthStore,
    KotakConstituentBreadthCollector,
    MarketBreadthCalculator,
)
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.models import MarketContext, MarketSnapshot
from trading_ai.watchlist import PaperDecisionPipeline
from tools.kotak_breadth_capture import KotakSessionHttpClient


def test_market_breadth_calculates_constituent_sector_and_weighted_internals(tmp_path):
    now = datetime(2026, 6, 8, 10)
    quotes = [
        ConstituentQuote("A", "BANKS", now, 110, 100, 105, 106, 104, 1000, 2),
        ConstituentQuote("B", "BANKS", now, 90, 100, 95, 92, 96, 500, 1),
        ConstituentQuote("C", "IT", now, 105, 100, 101, 102, 103, 700, 1),
    ]
    breadth = MarketBreadthCalculator().calculate("NIFTY", quotes)

    assert breadth is not None
    assert breadth.advancing == 2
    assert breadth.declining == 1
    assert breadth.advance_decline_ratio == 2
    assert breadth.weighted_breadth_score == 0.5
    assert breadth.pct_above_vwap == pytest.approx(200 / 3)

    store = JsonlMarketBreadthStore(str(tmp_path / "breadth.jsonl"))
    store.append(breadth)
    assert store.read_all()[0]["index_symbol"] == "NIFTY"


def test_sector_rotation_agent_consumes_normalized_breadth_advisory_only():
    now = datetime(2026, 6, 8, 10)
    breadth = MarketBreadthCalculator().calculate(
        "NIFTY",
        [
            ConstituentQuote("A", "BANKS", now, 110, 100, 105, 106, weight=2),
            ConstituentQuote("B", "IT", now, 105, 100, 101, 102, weight=1),
        ],
    )
    context = MarketContext(
        snapshot=MarketSnapshot(
            symbol="NIFTY",
            timestamp=now,
            last_price=25000,
            open=24900,
            high=25100,
            low=24800,
            close=25000,
            volume=1000,
            vwap=24950,
        ),
        breadth=breadth,
    )
    features = FeatureEngine().build(context)
    signal = SectorRotationAgent().analyze(context, features)

    assert features.market_breadth_available is True
    assert features.leading_sector == "BANKS"
    assert signal.opinion == "broad_market_strength"
    assert signal.influenced_decision is False


def test_kotak_constituent_collector_subscribes_and_builds_breadth():
    class SessionClient:
        def __init__(self):
            self.subscriptions = []

        def subscribe(self, exchange_segment, instrument_token):
            self.subscriptions.append((exchange_segment, instrument_token))

        def resolve(self, exchange_segment, symbol):
            return {"A": "1", "B": "2"}[symbol]

        def quotes(self):
            return {
                "nse_cm:1": {
                    "received_at": "2026-06-08T10:00:00",
                    "data": {"ltp": "110", "c": "100", "op": "105", "ap": "106", "v": "1000"},
                },
                "nse_cm:2": {
                    "received_at": "2026-06-08T10:00:00",
                    "data": {"ltp": "90", "c": "100", "op": "95", "ap": "92", "v": "500"},
                },
            }

    client = SessionClient()
    collector = KotakConstituentBreadthCollector(session_client=client)
    breadth = collector.capture(
        index_symbol="BANKNIFTY",
        constituents=[
            ConstituentDefinition("A", "BANKS", "nse_cm", "", 2),
            ConstituentDefinition("B", "BANKS", "nse_cm", "2", 1),
        ],
    )

    assert client.subscriptions == [("nse_cm", "1"), ("nse_cm", "2")]
    assert breadth is not None
    assert breadth.advancing == 1
    assert breadth.declining == 1
    assert breadth.expected_constituent_count == 2
    assert breadth.coverage_pct == 100
    assert collector.last_missing_symbols == []


def test_kotak_constituent_collector_reports_zero_price_quotes_as_missing():
    class SessionClient:
        def subscribe(self, exchange_segment, instrument_token):
            pass

        def quotes(self):
            return {
                "nse_cm:1": {
                    "received_at": "2026-06-10T10:00:00",
                    "data": {"ltp": "110", "c": "100"},
                },
                "nse_cm:2": {
                    "received_at": "2026-06-10T10:00:00",
                    "data": {"ltp": "90", "c": "0"},
                },
            }

    collector = KotakConstituentBreadthCollector(session_client=SessionClient())
    breadth = collector.capture(
        index_symbol="BANKNIFTY",
        constituents=[
            ConstituentDefinition("A", "BANKS", "nse_cm", "1", 1),
            ConstituentDefinition("B", "BANKS", "nse_cm", "2", 1),
        ],
    )

    assert breadth is not None
    assert breadth.constituent_count == 1
    assert breadth.coverage_pct == 50
    assert collector.last_missing_symbols == ["B"]


def test_kotak_http_client_prefers_nse_eq_series(monkeypatch):
    client = KotakSessionHttpClient("http://127.0.0.1:8765")
    def request(path, payload=None):
        if path == "/quotes":
            return {}
        return [
            {"pSymbol": 12367, "pTrdSymbol": "FEDERALBNK-BL"},
            {"pSymbol": 1023, "pTrdSymbol": "FEDERALBNK-EQ"},
        ]

    monkeypatch.setattr(client, "_request", request)

    assert client.resolve("nse_cm", "FEDERALBNK") == "1023"


def test_kotak_http_client_reuses_cached_eq_token(monkeypatch):
    client = KotakSessionHttpClient("http://127.0.0.1:8765")
    monkeypatch.setattr(
        client,
        "_request",
        lambda path, payload=None: {
            "nse_cm:1023": {"data": {"ts": "FEDERALBNK-EQ"}}
        },
    )

    assert client.resolve("nse_cm", "FEDERALBNK") == "1023"


def test_paper_pipeline_hydrates_saved_breadth_for_advisory_agents(tmp_path):
    now = datetime(2026, 6, 8, 10)
    breadth = MarketBreadthCalculator().calculate(
        "BANKNIFTY",
        [
            ConstituentQuote("A", "BANKS", now, 110, 100, 105, 106),
            ConstituentQuote("B", "BANKS", now, 105, 100, 101, 102),
        ],
    )
    breadth_file = tmp_path / "breadth.jsonl"
    JsonlMarketBreadthStore(str(breadth_file)).append(breadth)
    pipeline = PaperDecisionPipeline(
        AppConfig(
            market_data=MarketDataConfig(
                indian_breadth_history_file=str(breadth_file),
            ),
            journal=JournalConfig(enabled=False),
            positions=PositionConfig(enabled=False),
        )
    )

    result = pipeline.run_symbol("BANKNIFTY")
    sector = next(
        signal
        for signal in result.advisory_signals
        if signal.agent_name == "sector_rotation_agent"
    )

    assert sector.opinion == "broad_market_strength"
    assert sector.data_status == "complete"
