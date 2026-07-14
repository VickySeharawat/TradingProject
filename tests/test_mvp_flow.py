import gzip
import json
import runpy
import sys
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

from trading_ai.agents.advisory import (
    ExpiryBehaviorAgent,
    LiquidityAgent,
    MicrostructureAgent,
    SmartMoneyOiAgent,
)
from trading_ai.config import (
    AppConfig,
    ExecutionBrokerName,
    ExecutionConfig,
    JournalConfig,
    MarketDataConfig,
    MarketDataProviderName,
    PositionConfig,
)
from trading_ai.contract_selection import ZerodhaContractSelector
from trading_ai.dashboard import render_dashboard_html
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.data_engine.instruments import ZerodhaInstrumentResolver, ZerodhaInstrumentStore
from trading_ai.data_engine.providers import (
    DeltaExchangeMarketDataProvider,
    KotakMarketDataProvider,
    ZerodhaMarketDataProvider,
    build_market_data_provider,
)
from trading_ai.daily_run import DailyPaperRunner, DailyRunConfig
from trading_ai.execution_engine.entry_pricing import PaperEntryPricer
from trading_ai.execution_engine.daily_artifacts import write_daily_run_artifact
from trading_ai.execution_engine.exit_rules import (
    ExitRuleConfig,
    ExitRuleEngine,
    ExitSignalContext,
)
from trading_ai.execution_engine.journal import TradeJournal
from trading_ai.execution_engine.mark_to_market import (
    LegMark,
    MarkToMarketEngine,
    MarkToMarketReport,
    PositionMark,
)
from trading_ai.execution_engine.paper import PaperExecutionEngine
from trading_ai.execution_engine.position_report import summarize_positions
from trading_ai.execution_engine.positions import PaperPositionStore
from trading_ai.execution_engine.report import summarize_journal
from trading_ai.execution_engine.risk_config_summary import RiskConfigSummary
from trading_ai.execution_engine.session_risk import summarize_session_risk
from trading_ai.execution_engine.shoonya import IntendedOrderStore, ShoonyaExecutionAdapter
from trading_ai.kotak_health import (
    KotakHealthChecker,
    KotakSessionConfig,
    _normalize_mobile_number,
    _summarize_scrip_search,
)
from trading_ai.kotak_session_service import KotakSessionManager
from trading_ai.models import (
    Bias,
    MarketContext,
    MarketSnapshot,
    OptionChainSnapshot,
    RiskLevel,
    Strategy,
    TradeLeg,
    TradeRecommendation,
)
from trading_ai.reporting import build_react_dashboard_data, write_react_dashboard_data
from trading_ai.risk_engine.gate import RiskGate
from trading_ai.strategy_legs import DynamicStrikeSelector
from trading_ai.watchlist import PaperDecisionPipeline, parse_watchlist
from trading_ai.zerodha_health import ZerodhaHealthChecker


ROOT_PATH = Path(__file__).resolve().parents[1]


def _paper_recommendation(context: MarketContext) -> TradeRecommendation:
    return TradeRecommendation(
        symbol=context.snapshot.symbol,
        strategy=Strategy.FUTURES_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[
            TradeLeg(
                symbol=context.snapshot.symbol,
                side="BUY",
                quantity=1,
                entry_price=context.snapshot.last_price,
            )
        ],
        confidence=75.0,
        risk_level=RiskLevel.LOW_MODERATE,
        position_size=context.snapshot.last_price,
        reasons=["Strategy-only test recommendation."],
        agent_consensus={"strategy_profile": "bullish"},
        approved=True,
    )


def test_kotak_market_data_and_shoonya_execution_are_configurable_and_safe(monkeypatch):
    monkeypatch.setenv("KOTAK_TOKEN", "kotak-key")
    monkeypatch.setenv("KOTAK_ACCESS_TOKEN", "kotak-token")
    monkeypatch.setenv("SHOONYA_API_KEY", "shoonya-key")
    monkeypatch.setenv("SHOONYA_ACCESS_TOKEN", "shoonya-token")

    market_data = MarketDataConfig(provider=MarketDataProviderName.KOTAK)
    execution = ExecutionConfig(broker=ExecutionBrokerName.SHOONYA)

    assert market_data.resolved_api_key() == "kotak-key"
    assert market_data.resolved_access_token() == "kotak-token"
    assert execution.resolved_api_key() == "shoonya-key"
    assert execution.resolved_access_token() == "shoonya-token"
    assert execution.live_order_placement_enabled is False


def test_kotak_token_can_be_loaded_from_local_secrets(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KOTAK_API_KEY", raising=False)
    monkeypatch.delenv("KOTAK_CONSUMER_KEY", raising=False)
    monkeypatch.delenv("KOTAK_TOKEN", raising=False)
    (tmp_path / "local_secrets.json").write_text(
        '{"KOTAK_TOKEN": "local-test-token"}',
        encoding="utf-8",
    )

    market_data = MarketDataConfig(provider=MarketDataProviderName.KOTAK)

    assert market_data.resolved_api_key() == "local-test-token"


def test_mvp_paper_flow_returns_result():
    provider = build_market_data_provider(
        MarketDataConfig(provider=MarketDataProviderName.MOCK)
    )
    context = provider.get_latest_context("BANKNIFTY")
    recommendation = _paper_recommendation(context)
    approved = RiskGate().evaluate(recommendation)
    result = PaperExecutionEngine().execute(approved)

    assert result.status in {"PAPER_ORDER_CREATED", "REJECTED"}
    assert result.recommendation.execution_mode == "PAPER"


def test_mock_provider_returns_requested_symbol():
    provider = build_market_data_provider(
        MarketDataConfig(provider=MarketDataProviderName.MOCK)
    )

    context = provider.get_latest_context("NIFTY")

    assert context.snapshot.symbol == "NIFTY"
    assert context.option_chain is not None
    assert context.option_chain.underlying == "NIFTY"


def test_replay_provider_reads_latest_symbol_row(tmp_path):
    replay_file = tmp_path / "replay.csv"
    replay_file.write_text(
        "\n".join(
            [
                "symbol,timestamp,last_price,open,high,low,close,volume,vwap,oi,iv,india_vix,regime_hint,expiry,spot_price,pcr,max_pain,call_oi,put_oi,call_iv,put_iv,call_volume,put_volume,call_ltp,put_ltp",
                "BANKNIFTY,2026-05-28T09:15:00,55500,55400,55550,55380,55500,100000,55480,0,18.0,13.0,range_bound,weekly,55500,1.05,55500,56000:1000,55200:1200,56000:18.1,55200:17.9,56000:500,55200:600,56000:140,55200:115",
                "NIFTY,2026-05-28T09:15:00,23000,22980,23020,22960,23000,100000,22990,0,15.0,13.0,range_bound,weekly,23000,1.10,23000,23100:900,22900:1100,23100:15.1,22900:14.9,23100:450,22900:550,23100:48,22900:52",
                "BANKNIFTY,2026-05-28T09:16:00,55620,55400,55740,55320,55620,2450000,55510,0,18.5,13.2,range_bound,weekly,55620,1.18,55600,56000:890000|56200:610000,55200:760000|55000:680000,56000:18.7|56200:19.1,55200:18.2|55000:18.9,56000:120000|56200:95000,55200:104000|55000:88000,56000:110|56200:72,55200:125|55000:86",
            ]
        ),
        encoding="utf-8",
    )

    provider = build_market_data_provider(
        MarketDataConfig(
            provider=MarketDataProviderName.REPLAY,
            replay_file=str(replay_file),
        )
    )

    context = provider.get_latest_context("BANKNIFTY")

    assert context.snapshot.last_price == 55620
    assert context.option_chain is not None
    assert context.option_chain.pcr == 1.18
    assert context.option_chain.call_oi[56000.0] == 890000
    assert context.option_chain.call_ltp[56000.0] == 110.0


def test_replay_provider_prices_option_symbol_from_option_chain_ltp(tmp_path):
    replay_file = tmp_path / "replay.csv"
    replay_file.write_text(
        "\n".join(
            [
                "symbol,timestamp,last_price,open,high,low,close,volume,vwap,oi,iv,india_vix,regime_hint,expiry,spot_price,pcr,max_pain,call_oi,put_oi,call_iv,put_iv,call_volume,put_volume,call_ltp,put_ltp",
                "BANKNIFTY,2026-05-28T09:16:00,55620,55400,55740,55320,55620,2450000,55510,0,18.5,13.2,range_bound,weekly,55620,1.18,55600,56000:890000,55200:760000,56000:18.7,55200:18.2,56000:120000,55200:104000,56000:110,55200:125",
            ]
        ),
        encoding="utf-8",
    )
    provider = build_market_data_provider(
        MarketDataConfig(
            provider=MarketDataProviderName.REPLAY,
            replay_file=str(replay_file),
        )
    )

    call_context = provider.get_latest_context("NFO:BANKNIFTY26JUN56000CE")
    put_context = provider.get_latest_context("BANKNIFTY 55200 PE")

    assert call_context.snapshot.last_price == 110.0
    assert call_context.snapshot.oi == 890000
    assert call_context.snapshot.volume == 120000
    assert call_context.snapshot.regime_hint == "replay_option_premium"
    assert put_context.snapshot.last_price == 125.0


def test_paper_execution_writes_trade_journal(tmp_path):
    provider = build_market_data_provider(
        MarketDataConfig(provider=MarketDataProviderName.MOCK)
    )
    context = provider.get_latest_context("BANKNIFTY")
    recommendation = _paper_recommendation(context)
    approved = RiskGate().evaluate(recommendation)

    journal = TradeJournal(str(tmp_path / "trade_journal.jsonl"))
    result = PaperExecutionEngine(journal=journal).execute(approved)
    rows = journal.read_all()

    assert result.journal_id == "paper-000001"
    assert len(rows) == 1
    assert rows[0]["symbol"] == "BANKNIFTY"
    assert rows[0]["execution_mode"] == "PAPER"


def test_zerodha_provider_requires_credentials(monkeypatch):
    monkeypatch.delenv("KITE_API_KEY", raising=False)
    monkeypatch.delenv("KITE_ACCESS_TOKEN", raising=False)

    try:
        build_market_data_provider(
            MarketDataConfig(provider=MarketDataProviderName.ZERODHA)
        )
    except ValueError as exc:
        assert "Kite credentials" in str(exc)
    else:
        raise AssertionError("Expected missing Zerodha credentials to fail clearly.")


def test_zerodha_provider_normalizes_quote_payload(monkeypatch):
    provider = ZerodhaMarketDataProvider(
        MarketDataConfig(
            provider=MarketDataProviderName.ZERODHA,
            instrument_file=None,
            api_key="test-api-key",
            access_token="test-access-token",
        )
    )

    def fake_fetch_quote(instrument_key):
        assert instrument_key == "NSE:NIFTY BANK"
        return {
            "timestamp": "2026-05-28 10:15:00",
            "last_price": 55620.0,
            "ohlc": {
                "open": 55400.0,
                "high": 55740.0,
                "low": 55320.0,
                "close": 55580.0,
            },
            "volume": 2450000,
            "average_price": 55510.0,
            "oi": 123456,
        }

    monkeypatch.setattr(provider, "_fetch_quote", fake_fetch_quote)

    context = provider.get_latest_context("BANKNIFTY")

    assert context.snapshot.symbol == "BANKNIFTY"
    assert context.snapshot.last_price == 55620.0
    assert context.snapshot.vwap == 55510.0
    assert context.snapshot.oi == 123456
    assert context.snapshot.regime_hint == "live_zerodha"
    assert context.option_chain is None


def test_kotak_provider_requires_credentials(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KOTAK_API_KEY", raising=False)
    monkeypatch.delenv("KOTAK_CONSUMER_KEY", raising=False)
    monkeypatch.delenv("KOTAK_TOKEN", raising=False)
    monkeypatch.delenv("KOTAK_ACCESS_TOKEN", raising=False)

    try:
        build_market_data_provider(
            MarketDataConfig(provider=MarketDataProviderName.KOTAK)
        )
    except ValueError as exc:
        assert "Kotak credentials" in str(exc)
    else:
        raise AssertionError("Expected missing Kotak credentials to fail clearly.")


def test_delta_provider_normalizes_public_ticker_and_orderbook(monkeypatch):
    provider = DeltaExchangeMarketDataProvider(
        MarketDataConfig(provider=MarketDataProviderName.DELTA)
    )
    monkeypatch.setattr(provider, "_fetch_stream_snapshot", lambda symbol: None)

    def fake_fetch_public_json(path, query=None):
        if path == "/v2/tickers/BTCUSD":
            return {
                "mark_price": "67000.0",
                "spot_price": "66980.0",
                "open": "66000.0",
                "high": "68000.0",
                "low": "65500.0",
                "close": "66800.0",
                "volume": "12000",
                "oi": "15000",
                "funding_rate": "0.0001",
                "timestamp": "2026-06-01T10:15:00Z",
            }
        assert path == "/v2/l2orderbook/BTCUSD"
        assert query == {"depth": 1}
        return {
            "buy": [{"price": "66999.5", "size": 180}],
            "sell": [{"price": "67000.5", "size": 120}],
        }

    monkeypatch.setattr(provider, "_fetch_public_json", fake_fetch_public_json)

    context = provider.get_latest_context("btcusd")
    features = FeatureEngine().build(context)
    advisory = MicrostructureAgent().analyze(context, features)

    assert context.snapshot.symbol == "BTCUSD"
    assert context.snapshot.last_price == 67000.0
    assert context.snapshot.spot_price == 66980.0
    assert context.snapshot.oi == 15000
    assert context.snapshot.best_bid == 66999.5
    assert context.snapshot.bid_quantity == 180
    assert features.market_depth_available is True
    assert advisory.opinion == "bid_depth_dominant"
    assert advisory.influenced_decision is False


def test_delta_provider_is_public_and_limited_to_btc_eth():
    provider = build_market_data_provider(
        MarketDataConfig(provider=MarketDataProviderName.DELTA)
    )

    assert isinstance(provider, DeltaExchangeMarketDataProvider)
    assert provider.base_url == "https://api.india.delta.exchange"
    try:
        provider.get_latest_context("SOLUSD")
    except ValueError as exc:
        assert "BTCUSD, ETHUSD" in str(exc)
    else:
        raise AssertionError("Expected unsupported Delta symbol to fail clearly.")


def test_kotak_provider_normalizes_quote_payload(monkeypatch):
    provider = KotakMarketDataProvider(
        MarketDataConfig(
            provider=MarketDataProviderName.KOTAK,
            instrument_file=None,
            api_key="test-api-key",
            access_token="test-access-token",
        )
    )

    def fake_fetch_stream_quote(instrument_key):
        assert instrument_key == "nse_cm:26009"
        return {
            "timestamp": "2026-05-29T10:15:00",
            "ltp": 55620.0,
            "open": 55400.0,
            "high": 55740.0,
            "low": 55320.0,
            "close": 55580.0,
            "volume": 2450000,
            "vwap": 55510.0,
            "oi": 123456,
        }

    monkeypatch.setattr(provider, "_fetch_stream_quote", fake_fetch_stream_quote)
    monkeypatch.setattr(provider, "_fetch_stream_option_chain", lambda symbol, snapshot: None)

    context = provider.get_latest_context("BANKNIFTY")

    assert context.snapshot.symbol == "BANKNIFTY"
    assert context.snapshot.last_price == 55620.0
    assert context.snapshot.vwap == 55510.0
    assert context.snapshot.oi == 123456
    assert context.snapshot.regime_hint == "live_kotak"
    assert context.option_chain is None


def test_kotak_provider_normalizes_live_sdk_quote_fields(monkeypatch):
    provider = KotakMarketDataProvider(
        MarketDataConfig(
            provider=MarketDataProviderName.KOTAK,
            instrument_file=None,
            api_key="test-api-key",
            instrument_map={"TCS": "nse_cm:11536"},
        )
    )

    monkeypatch.setattr(
        provider,
        "_fetch_cash_quote",
        lambda instrument_key: {
            "ltp": "2319.5000",
            "last_volume": "1556479",
            "avg_cost": "2304.9100",
            "open_int": "42",
            "lstup_time": "1780290165",
            "ohlc": {
                "open": "2284.0000",
                "high": "2329.0000",
                "low": "2280.0000",
                "close": "2258.9000",
            },
        },
    )

    context = provider.get_latest_context("TCS")

    assert context.snapshot.last_price == 2319.5
    assert context.snapshot.volume == 1556479
    assert context.snapshot.vwap == 2304.91
    assert context.snapshot.oi == 42


def test_kotak_provider_marks_paper_option_leg_from_stream_token(monkeypatch):
    provider = KotakMarketDataProvider(
        MarketDataConfig(
            provider=MarketDataProviderName.KOTAK,
            api_key="test-api-key",
        )
    )
    monkeypatch.setattr(
        provider,
        "_resolve_stream_option_key",
        lambda symbol: "nse_fo:57721",
    )
    monkeypatch.setattr(
        provider,
        "_fetch_stream_quote",
        lambda instrument_key: {
            "timestamp": "2026-06-10T11:22:00",
            "ltp": "928.85",
        },
    )

    context = provider.get_latest_context("BANKNIFTY 55500 CE")

    assert context.snapshot.last_price == 928.85
    assert context.option_chain is None


def test_kotak_provider_reports_invalid_neosymbol():
    provider = KotakMarketDataProvider(
        MarketDataConfig(
            provider=MarketDataProviderName.KOTAK,
            instrument_file=None,
            api_key="test-api-key",
        )
    )

    try:
        provider._extract_quote_payload(
            {
                "fault": {
                    "code": "400",
                    "message": "Invalid neosymbol values",
                }
            }
        )
    except ValueError as exc:
        assert "Invalid neosymbol values" in str(exc)
    else:
        raise AssertionError("Expected invalid Kotak neosymbol to fail clearly.")


def test_kotak_provider_rejects_stale_index_stream_quote(monkeypatch):
    provider = KotakMarketDataProvider(
        MarketDataConfig(
            provider=MarketDataProviderName.KOTAK,
            api_key="test-api-key",
            kotak_stream_max_age_seconds=1.0,
        )
    )
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return json.dumps(
                {
                    "nse_cm:26009": {
                        "received_at": "2026-05-29T10:15:00",
                        "data": {"ltp": "55620.0"},
                    }
                }
            ).encode("utf-8")

    monkeypatch.setattr(
        "trading_ai.data_engine.providers.urlopen",
        lambda request, timeout: FakeResponse(),
    )

    try:
        provider.get_latest_context("BANKNIFTY")
    except ValueError as exc:
        assert "stale" in str(exc)
    else:
        raise AssertionError("Expected stale Kotak stream quote to fail clearly.")


def test_kotak_provider_builds_stream_option_chain(monkeypatch):
    provider = KotakMarketDataProvider(
        MarketDataConfig(provider=MarketDataProviderName.KOTAK, api_key="test-api-key")
    )
    monkeypatch.setattr(
        provider,
        "_fetch_stream_quote",
        lambda instrument_key: {"timestamp": datetime.now().isoformat(), "ltp": "54120.0"},
    )
    monkeypatch.setattr(
        provider,
        "_fetch_stream_option_chain",
        lambda symbol, snapshot: provider._build_stream_option_chain(
            symbol,
            snapshot,
            {
                "expiry": "30Jun2026",
                "future": {
                    "quote": {
                        "data": {
                            "ltp": "54200.0",
                            "oi": "9000",
                            "v": "125000",
                        }
                    }
                },
                "options": [
                    {
                        "strike": 54100.0,
                        "option_type": "CE",
                        "quote": {"data": {"ltp": "100.0", "oi": "200", "v": "300", "bp": "99.5", "sp": "100.5", "bq": "120", "bs": "80"}},
                    },
                    {
                        "strike": 54100.0,
                        "option_type": "PE",
                        "quote": {"data": {"ltp": "120.0", "oi": "400", "v": "500", "bp": "119.0", "sp": "121.0", "bq": "90", "bs": "110"}},
                    },
                ],
            },
        ),
    )

    context = provider.get_latest_context("BANKNIFTY")

    assert context.option_chain is not None
    assert context.option_chain.expiry == "30Jun2026"
    assert context.option_chain.pcr == 2.0
    assert context.option_chain.call_ltp == {54100.0: 100.0}
    assert context.option_chain.put_oi == {54100.0: 400}
    assert context.option_chain.call_best_bid == {54100.0: 99.5}
    assert context.option_chain.put_best_ask == {54100.0: 121.0}
    assert context.option_chain.call_bid_quantity == {54100.0: 120}
    assert context.option_chain.future_volume == 125000
    assert context.snapshot.volume == 125000
    assert context.snapshot.oi == 9000
    assert context.snapshot.volume_source == "near_month_future"


def test_kotak_option_chain_discovery_subscribes_depth_for_selected_options():
    subscriptions = []
    client = SimpleNamespace(
        subscribe=lambda instrument_tokens, isIndex, isDepth: subscriptions.append(
            (instrument_tokens[0]["instrument_token"], isIndex, isDepth)
        ),
        search_scrip=lambda exchange_segment, symbol: [
            {
                "pInstType": "OPTIDX",
                "lExpiryDate": "1782777600",
                "pExpiryDate": "30Jun2026",
                "dStrikePrice;": "5410000",
                "pSymbol": "banknifty-54100-ce",
                "pTrdSymbol": "BANKNIFTY30JUN2654100CE",
                "pOptionType": "CE",
                "lLotSize": "30",
            },
            {
                "pInstType": "OPTIDX",
                "lExpiryDate": "1782777600",
                "pExpiryDate": "30Jun2026",
                "dStrikePrice;": "5410000",
                "pSymbol": "banknifty-54100-pe",
                "pTrdSymbol": "BANKNIFTY30JUN2654100PE",
                "pOptionType": "PE",
                "lLotSize": "30",
            },
        ],
    )
    manager = KotakSessionManager(client_factory=lambda **kwargs: client, auto_startup=False)
    manager.client = client
    manager.quotes["nse_cm:26009"] = {"data": {"ltp": "54120.0"}}

    manager.discover_option_chain("BANKNIFTY", "26009", strikes_each_side=0)

    assert subscriptions == [
        ("banknifty-54100-ce", False, False),
        ("banknifty-54100-ce", False, True),
        ("banknifty-54100-pe", False, False),
        ("banknifty-54100-pe", False, True),
    ]


def test_kotak_health_check_reports_missing_credentials(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("KOTAK_API_KEY", raising=False)
    monkeypatch.delenv("KOTAK_CONSUMER_KEY", raising=False)
    monkeypatch.delenv("KOTAK_TOKEN", raising=False)
    monkeypatch.delenv("KOTAK_ACCESS_TOKEN", raising=False)

    report = KotakHealthChecker(
        MarketDataConfig(provider=MarketDataProviderName.KOTAK),
        symbols=["NIFTY"],
    ).run()

    assert report.ok is False
    assert "Kotak Market Data Health Check" in report.to_text()
    assert "Missing KOTAK_CONSUMER_KEY, KOTAK_TOKEN, or KOTAK_API_KEY" in report.to_text()


def test_kotak_health_check_reports_missing_session_fields():
    report = KotakHealthChecker(
        MarketDataConfig(
            provider=MarketDataProviderName.KOTAK,
            api_key="kotak-key",
        ),
        symbols=["NIFTY"],
        session_config=KotakSessionConfig(mobile_number="9999999999"),
    ).run()

    assert report.ok is False
    assert "[OK] credentials" in report.to_text()
    assert "[FAIL] session" in report.to_text()
    assert "KOTAK_UCC" in report.to_text()
    assert "KOTAK_TOTP" in report.to_text()
    assert "KOTAK_MPIN" in report.to_text()


def test_kotak_mobile_number_is_normalized_with_country_code():
    assert _normalize_mobile_number("9876543210") == "+919876543210"
    assert _normalize_mobile_number("919876543210") == "+919876543210"
    assert _normalize_mobile_number("+919876543210") == "+919876543210"


def test_kotak_websocket_session_readiness_and_scrip_search_summary():
    checker = KotakHealthChecker(
        MarketDataConfig(provider=MarketDataProviderName.KOTAK, api_key="kotak-key"),
        symbols=[],
        scrip_searches=[("nse_cm", "BANKNIFTY")],
    )
    client = SimpleNamespace(
        configuration=SimpleNamespace(
            edit_token="edit-token",
            edit_sid="edit-sid",
            serverId="server-id",
        ),
        search_scrip=lambda exchange_segment, symbol: [
            {"pTrdSymbol": "NIFTY BANK", "pSymbol": "26009"}
        ],
    )

    assert checker._check_websocket_ready(client).ok is True
    assert "NIFTY BANK=26009" in checker._check_scrip_searches(client)[0].message
    assert _summarize_scrip_search([]) == "No matching Kotak scrips found."


def test_kotak_index_stream_probe_reports_received_message():
    checker = KotakHealthChecker(
        MarketDataConfig(provider=MarketDataProviderName.KOTAK, api_key="kotak-key"),
        symbols=[],
        index_stream_probes=[("nse_cm", "26009")],
        stream_timeout_seconds=0.01,
    )
    client = SimpleNamespace(NeoWebSocket=None)

    def subscribe(instrument_tokens, isIndex):
        assert instrument_tokens == [
            {"exchange_segment": "nse_cm", "instrument_token": "26009"}
        ]
        assert isIndex is True
        client.on_message({"token": "26009", "ltp": "55555.00"})

    client.subscribe = subscribe

    item = checker._check_index_streams(client)[0]

    assert item.ok is True
    assert "26009" in item.message


def test_kotak_index_stream_probe_closes_socket_transport():
    checker = KotakHealthChecker(
        MarketDataConfig(provider=MarketDataProviderName.KOTAK, api_key="kotak-key"),
        symbols=[],
        index_stream_probes=[("nse_cm", "26009")],
        stream_timeout_seconds=0.01,
    )
    transport = SimpleNamespace(closed=False)
    transport.close = lambda: setattr(transport, "closed", True)
    client = SimpleNamespace(
        NeoWebSocket=SimpleNamespace(
            hsWebsocket=transport,
            hsiWebsocket=None,
        ),
        subscribe=lambda instrument_tokens, isIndex: None,
        un_subscribe=lambda instrument_tokens, isIndex: None,
    )

    checker._check_index_streams(client)

    assert transport.closed is True


def test_zerodha_provider_builds_option_chain_from_quote_batch(tmp_path, monkeypatch):
    instrument_file = tmp_path / "instruments.csv"
    instrument_file.write_text(
        "\n".join(
            [
                "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange",
                "260105,1002,NIFTY BANK,BANKNIFTY,0,,,0.05,1,EQ,NSE-INDICES,NSE",
                "999001,9901,BANKNIFTY26JUN55200CE,BANKNIFTY,0,2026-06-25,55200,0.05,15,CE,NFO-OPT,NFO",
                "999002,9902,BANKNIFTY26JUN55200PE,BANKNIFTY,0,2026-06-25,55200,0.05,15,PE,NFO-OPT,NFO",
                "999003,9903,BANKNIFTY26JUN56000CE,BANKNIFTY,0,2026-06-25,56000,0.05,15,CE,NFO-OPT,NFO",
                "999004,9904,BANKNIFTY26JUN56000PE,BANKNIFTY,0,2026-06-25,56000,0.05,15,PE,NFO-OPT,NFO",
                "999005,9905,BANKNIFTY26JUN56200CE,BANKNIFTY,0,2026-06-25,56200,0.05,15,CE,NFO-OPT,NFO",
                "999006,9906,BANKNIFTY26JUN56200PE,BANKNIFTY,0,2026-06-25,56200,0.05,15,PE,NFO-OPT,NFO",
            ]
        ),
        encoding="utf-8",
    )
    provider = ZerodhaMarketDataProvider(
        MarketDataConfig(
            provider=MarketDataProviderName.ZERODHA,
            instrument_file=str(instrument_file),
            api_key="test-api-key",
            access_token="test-access-token",
            zerodha_option_chain_strikes_each_side=1,
        )
    )

    def fake_fetch_quotes(instrument_keys):
        payload = {}
        for instrument_key in instrument_keys:
            if instrument_key == "NSE:NIFTY BANK":
                payload[instrument_key] = {
                    "timestamp": "2026-05-28 10:15:00",
                    "last_price": 55620.0,
                    "ohlc": {},
                    "volume": 2450000,
                    "average_price": 55510.0,
                }
            elif instrument_key.endswith("55200CE"):
                payload[instrument_key] = {"oi": 100, "volume": 10, "last_price": 450, "depth": {"buy": [{"price": 449, "quantity": 50}], "sell": [{"price": 451, "quantity": 40}]}}
            elif instrument_key.endswith("55200PE"):
                payload[instrument_key] = {"oi": 1200, "volume": 120, "last_price": 80}
            elif instrument_key.endswith("56000CE"):
                payload[instrument_key] = {"oi": 900, "volume": 90, "last_price": 110}
            elif instrument_key.endswith("56000PE"):
                payload[instrument_key] = {"oi": 300, "volume": 30, "last_price": 300}
        return payload

    monkeypatch.setattr(provider, "_fetch_quotes", fake_fetch_quotes)

    context = provider.get_latest_context("BANKNIFTY")

    assert context.option_chain is not None
    assert context.option_chain.expiry == "2026-06-25"
    assert context.option_chain.spot_price == 55620.0
    assert context.option_chain.call_oi == {55200.0: 100, 56000.0: 900}
    assert context.option_chain.put_oi == {55200.0: 1200, 56000.0: 300}
    assert context.option_chain.call_volume == {55200.0: 10, 56000.0: 90}
    assert context.option_chain.put_volume == {55200.0: 120, 56000.0: 30}
    assert context.option_chain.call_ltp == {55200.0: 450.0, 56000.0: 110.0}
    assert context.option_chain.put_ltp == {55200.0: 80.0, 56000.0: 300.0}
    assert context.option_chain.call_best_bid == {55200.0: 449.0}
    assert context.option_chain.call_best_ask == {55200.0: 451.0}
    assert context.option_chain.call_bid_quantity == {55200.0: 50}
    assert context.option_chain.pcr == 1.5
    assert context.option_chain.max_pain == 56000.0


def test_zerodha_instrument_resolver_supports_core_contract_types(tmp_path):
    instrument_file = tmp_path / "instruments.csv"
    instrument_file.write_text(
        "\n".join(
            [
                "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange",
                "256265,1001,NIFTY 50,NIFTY,0,,,0.05,1,EQ,NSE-INDICES,NSE",
                "260105,1002,NIFTY BANK,BANKNIFTY,0,,,0.05,1,EQ,NSE-INDICES,NSE",
                "408065,1594,INFY,INFOSYS,0,,,0.05,1,EQ,NSE,NSE",
                "999001,9901,BANKNIFTY26JUNFUT,BANKNIFTY,0,2026-06-25,0,0.05,15,FUT,NFO-FUT,NFO",
                "999002,9902,BANKNIFTY26JUN56000CE,BANKNIFTY,0,2026-06-25,56000,0.05,15,CE,NFO-OPT,NFO",
                "999003,9903,BANKNIFTY26JUN55200PE,BANKNIFTY,0,2026-06-25,55200,0.05,15,PE,NFO-OPT,NFO",
            ]
        ),
        encoding="utf-8",
    )

    resolver = ZerodhaInstrumentResolver.from_csv_file(instrument_file)

    assert resolver.resolve("BANKNIFTY") == "NSE:NIFTY BANK"
    assert resolver.resolve_equity("INFY") == "NSE:INFY"
    assert resolver.resolve_future("BANKNIFTY") == "NFO:BANKNIFTY26JUNFUT"
    assert resolver.resolve_option("BANKNIFTY", 56000, "CE") == "NFO:BANKNIFTY26JUN56000CE"
    assert resolver.resolve_option("BANKNIFTY", 55200, "PE") == "NFO:BANKNIFTY26JUN55200PE"


def test_zerodha_provider_uses_instrument_file_for_symbol_resolution(tmp_path, monkeypatch):
    instrument_file = tmp_path / "instruments.csv"
    instrument_file.write_text(
        "\n".join(
            [
                "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange",
                "260105,1002,NIFTY BANK,BANKNIFTY,0,,,0.05,1,EQ,NSE-INDICES,NSE",
            ]
        ),
        encoding="utf-8",
    )
    provider = ZerodhaMarketDataProvider(
        MarketDataConfig(
            provider=MarketDataProviderName.ZERODHA,
            instrument_file=str(instrument_file),
            api_key="test-api-key",
            access_token="test-access-token",
        )
    )

    def fake_fetch_quote(instrument_key):
        assert instrument_key == "NSE:NIFTY BANK"
        return {
            "timestamp": "2026-05-28 10:15:00",
            "last_price": 55620.0,
            "ohlc": {},
        }

    monkeypatch.setattr(provider, "_fetch_quote", fake_fetch_quote)

    context = provider.get_latest_context("BANKNIFTY")

    assert context.snapshot.symbol == "BANKNIFTY"


def test_zerodha_instrument_store_downloads_and_decompresses_csv(tmp_path, monkeypatch):
    csv_payload = (
        "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
        "260105,1002,NIFTY BANK,BANKNIFTY,0,,,0.05,1,EQ,NSE-INDICES,NSE\n"
    ).encode("utf-8")
    requests = []

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def read(self):
            return gzip.compress(csv_payload)

    def fake_urlopen(request, timeout):
        requests.append((request, timeout))
        return FakeResponse()

    monkeypatch.setattr("trading_ai.data_engine.instruments.urlopen", fake_urlopen)

    output_file = tmp_path / "zerodha_instruments.csv"
    store = ZerodhaInstrumentStore(
        file_path=output_file,
        api_key="test-api-key",
        access_token="test-access-token",
    )

    downloaded = store.download()

    assert downloaded == output_file
    assert output_file.read_bytes() == csv_payload
    assert requests[0][0].full_url == "https://api.kite.trade/instruments"
    assert requests[0][1] == 20
    assert requests[0][0].headers["Authorization"] == "token test-api-key:test-access-token"
    assert store.load().resolve("BANKNIFTY") == "NSE:NIFTY BANK"


def test_zerodha_instrument_store_rejects_invalid_download(tmp_path, monkeypatch):
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def read(self):
            return b"status,error\nfailed,bad credentials\n"

    monkeypatch.setattr(
        "trading_ai.data_engine.instruments.urlopen",
        lambda request, timeout: FakeResponse(),
    )

    store = ZerodhaInstrumentStore(
        file_path=tmp_path / "zerodha_instruments.csv",
        api_key="test-api-key",
        access_token="test-access-token",
    )

    try:
        store.download()
    except ValueError as exc:
        assert "missing columns" in str(exc)
    else:
        raise AssertionError("Expected invalid instrument download to fail validation.")


def test_zerodha_health_check_reports_missing_credentials(tmp_path, monkeypatch):
    monkeypatch.delenv("KITE_API_KEY", raising=False)
    monkeypatch.delenv("KITE_ACCESS_TOKEN", raising=False)

    report = ZerodhaHealthChecker(
        config=MarketDataConfig(
            provider=MarketDataProviderName.ZERODHA,
            instrument_file=str(tmp_path / "missing_instruments.csv"),
        ),
        symbols=["NIFTY"],
    ).run()

    assert report.ok is False
    assert report.items[0].name == "credentials"
    assert report.items[0].status == "FAIL"
    assert any(item.name == "quote_fetch" and item.status == "SKIP" for item in report.items)
    assert "Zerodha Kite Health Check" in report.to_text()
    assert '"ok": false' in report.to_json()


def test_zerodha_health_check_resolves_symbols_and_fetches_quotes(tmp_path, monkeypatch):
    instrument_file = tmp_path / "instruments.csv"
    instrument_file.write_text(
        "\n".join(
            [
                "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange",
                "256265,1001,NIFTY 50,NIFTY,0,,,0.05,1,EQ,NSE-INDICES,NSE",
                "260105,1002,NIFTY BANK,BANKNIFTY,0,,,0.05,1,EQ,NSE-INDICES,NSE",
            ]
        ),
        encoding="utf-8",
    )
    fetched_keys = []

    def fake_fetch_quote(self, instrument_key):
        fetched_keys.append(instrument_key)
        return {
            "timestamp": "2026-05-28 10:15:00",
            "last_price": 55620.0,
            "ohlc": {"open": 55500, "high": 55700, "low": 55400, "close": 55600},
            "volume": 2450000,
            "average_price": 55580.0,
        }

    monkeypatch.setattr(ZerodhaMarketDataProvider, "_fetch_quote", fake_fetch_quote)

    report = ZerodhaHealthChecker(
        config=MarketDataConfig(
            provider=MarketDataProviderName.ZERODHA,
            instrument_file=str(instrument_file),
            api_key="test-api-key",
            access_token="test-access-token",
        ),
        symbols=["NIFTY", "BANKNIFTY"],
    ).run()

    assert report.ok is True
    assert fetched_keys == ["NSE:NIFTY 50", "NSE:NIFTY BANK"]
    assert any(item.name == "resolve:NIFTY" and item.status == "PASS" for item in report.items)
    assert any(item.name == "quote:BANKNIFTY" and item.status == "PASS" for item in report.items)


def test_contract_selector_replaces_placeholder_option_and_future_legs(tmp_path):
    instrument_file = write_sample_contract_file(tmp_path)
    selector = ZerodhaContractSelector.from_market_data_config(
        MarketDataConfig(instrument_file=str(instrument_file))
    )
    strangle = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.SHORT_STRANGLE,
        direction=Bias.NEUTRAL,
        legs=[
            TradeLeg(symbol="BANKNIFTY 56000 CE", side="SELL", quantity=1),
            TradeLeg(symbol="BANKNIFTY 55200 PE", side="SELL", quantity=1),
        ],
        confidence=82,
        risk_level=RiskLevel.LOW_MODERATE,
        position_size=1.0,
        reasons=["Test strangle."],
        agent_consensus={"test_agent": "neutral"},
    )
    future = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.FUTURES_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[TradeLeg(symbol="BANKNIFTY FUT", side="BUY", quantity=1)],
        confidence=82,
        risk_level=RiskLevel.LOW,
        position_size=1.0,
        reasons=["Test future."],
        agent_consensus={"test_agent": "bullish"},
    )

    selected_strangle = selector.select(strangle)
    selected_future = selector.select(future)

    assert [leg.symbol for leg in selected_strangle.legs] == [
        "NFO:BANKNIFTY26JUN56000CE",
        "NFO:BANKNIFTY26JUN55200PE",
    ]
    assert selected_strangle.rejected_reasons == []
    assert selected_future.legs[0].symbol == "NFO:BANKNIFTY26JUNFUT"


def test_dynamic_strike_selector_uses_option_chain_oi_and_max_pain():
    recommendation = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.SHORT_STRANGLE,
        direction=Bias.NEUTRAL,
        legs=[
            TradeLeg(symbol="BANKNIFTY 56000 CE", side="SELL", quantity=1),
            TradeLeg(symbol="BANKNIFTY 55200 PE", side="SELL", quantity=1),
        ],
        confidence=82,
        risk_level=RiskLevel.LOW_MODERATE,
        position_size=1.0,
        reasons=["Test strangle."],
        agent_consensus={"test_agent": "neutral"},
    )
    context = market_context_with_option_chain(
        spot_price=55620,
        max_pain=55600,
        call_oi={56000.0: 1000, 56200.0: 5000},
        put_oi={55200.0: 4000, 55000.0: 2000},
    )

    selected = DynamicStrikeSelector().select(recommendation, context)

    assert [leg.symbol for leg in selected.legs] == [
        "BANKNIFTY 56200 CE",
        "BANKNIFTY 55200 PE",
    ]
    assert "Dynamic strike selection chose 56200 CE and 55200 PE" in selected.reasons[-1]


def test_dynamic_strike_selector_snaps_to_nearest_available_contract(tmp_path):
    recommendation = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.SHORT_STRANGLE,
        direction=Bias.NEUTRAL,
        legs=[
            TradeLeg(symbol="BANKNIFTY 56000 CE", side="SELL", quantity=1),
            TradeLeg(symbol="BANKNIFTY 55200 PE", side="SELL", quantity=1),
        ],
        confidence=82,
        risk_level=RiskLevel.LOW_MODERATE,
        position_size=1.0,
        reasons=["Test strangle."],
        agent_consensus={"test_agent": "neutral"},
    )
    context = market_context_with_option_chain(
        spot_price=55620,
        max_pain=55600,
        call_oi={56200.0: 5000},
        put_oi={55200.0: 4000},
    )
    selector = DynamicStrikeSelector.from_market_data_config(
        MarketDataConfig(instrument_file=str(write_sample_contract_file(tmp_path)))
    )

    selected = selector.select(recommendation, context)

    assert [leg.symbol for leg in selected.legs] == [
        "BANKNIFTY 56000 CE",
        "BANKNIFTY 55200 PE",
    ]
    assert selected.rejected_reasons == []


def test_contract_selector_rejects_when_contract_is_missing(tmp_path):
    instrument_file = write_sample_contract_file(tmp_path)
    selector = ZerodhaContractSelector.from_market_data_config(
        MarketDataConfig(instrument_file=str(instrument_file))
    )
    recommendation = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.SHORT_STRANGLE,
        direction=Bias.NEUTRAL,
        legs=[TradeLeg(symbol="BANKNIFTY 60000 CE", side="SELL", quantity=1)],
        confidence=82,
        risk_level=RiskLevel.LOW_MODERATE,
        position_size=1.0,
        reasons=["Missing contract test."],
        agent_consensus={"test_agent": "neutral"},
    )

    selected = selector.select(recommendation)

    assert selected.approved is False
    assert "Contract selection failed" in selected.rejected_reasons[0]


def test_pipeline_uses_zerodha_contract_selector_before_position_open(tmp_path):
    # Verify the unified pipeline wires ZerodhaContractSelector: when the instrument
    # file is present the selector is constructed and consulted; when data is too thin
    # to generate a trade the pipeline still completes without error.
    replay_file = tmp_path / "replay.csv"
    replay_file.write_text(
        "\n".join(
            [
                "symbol,timestamp,last_price,open,high,low,close,volume,vwap,oi,iv,india_vix,regime_hint,expiry,spot_price,pcr,max_pain,call_oi,put_oi,call_iv,put_iv,call_volume,put_volume,call_ltp,put_ltp",
                "BANKNIFTY,2026-05-28T09:16:00,55620,55400,55740,55320,55620,2450000,55510,0,18.5,13.2,range_bound,weekly,55620,1.18,55600,56200:999000|56000:890000,55200:760000,56200:19.1|56000:18.7,55200:18.2,56200:95000|56000:120000,55200:104000,56200:72|56000:110,55200:125",
            ]
        ),
        encoding="utf-8",
    )
    positions_file = tmp_path / "positions.json"
    pipeline = PaperDecisionPipeline(
        config=AppConfig(
            market_data=MarketDataConfig(
                provider=MarketDataProviderName.REPLAY,
                replay_file=str(replay_file),
                instrument_file=str(write_sample_contract_file(tmp_path)),
            ),
            journal=JournalConfig(enabled=False),
            positions=PositionConfig(enabled=True, file_path=str(positions_file)),
        )
    )

    # ZerodhaContractSelector must be wired (not None resolver when file exists)
    assert pipeline.contract_selector.resolver is not None

    # Pipeline must run without raising even when the strategy abstains on thin data
    result = pipeline.run_symbol("BANKNIFTY")
    assert result.status in {"PAPER_ORDER_CREATED", "REJECTED"}


def test_parse_watchlist_trims_blank_symbols():
    assert parse_watchlist("NIFTY, BANKNIFTY,,FINNIFTY ") == [
        "NIFTY",
        "BANKNIFTY",
        "FINNIFTY",
    ]


def test_pipeline_reports_non_influencing_advisory_engine():
    pipeline = PaperDecisionPipeline(
        config=AppConfig(
            journal=JournalConfig(enabled=False),
            positions=PositionConfig(enabled=False),
        )
    )

    result = pipeline.run_symbol("BANKNIFTY")
    signals = {signal.agent_name: signal for signal in result.advisory_signals}

    assert all(signal.influenced_decision is False for signal in signals.values())
    assert signals["expiry_behavior_agent"].data_status == "partial"
    assert signals["liquidity_agent"].data_status == "partial"
    assert signals["smart_money_oi_agent"].data_status == "partial"
    assert signals["sentiment_agent"].data_status == "missing"


def test_feature_engine_derives_calendar_days_to_expiry():
    context = MarketContext(
        snapshot=MarketSnapshot(
            symbol="BANKNIFTY",
            timestamp=datetime(2026, 6, 22, 9, 15),
            last_price=55620,
            open=55400,
            high=55740,
            low=55320,
            close=55620,
            volume=2450000,
            vwap=55510,
        ),
        option_chain=OptionChainSnapshot(
            underlying="BANKNIFTY",
            expiry="25Jun2026",
            spot_price=55620,
            pcr=1.18,
            max_pain=55600,
        ),
    )

    features = FeatureEngine(
        exchange_closed_dates=frozenset({date(2026, 6, 23)}),
        exchange_holiday_calendar_configured=True,
    ).build(context)
    advisory = ExpiryBehaviorAgent().analyze(context, features)

    assert features.calendar_days_to_expiry == 3
    assert features.trading_days_to_expiry == 2
    assert features.exchange_holiday_calendar_configured is True
    assert features.expiry_phase == "near_expiry"
    assert advisory.opinion == "near_expiry"
    assert advisory.missing_data == []
    assert advisory.influenced_decision is False


def test_feature_engine_tracks_intraday_option_flow_changes():
    def context(call_oi: int, put_oi: int, call_volume: int, put_volume: int) -> MarketContext:
        return MarketContext(
            snapshot=MarketSnapshot(
                symbol="BANKNIFTY",
                timestamp=datetime(2026, 6, 22, 9, 15),
                last_price=55620,
                open=55400,
                high=55740,
                low=55320,
                close=55620,
                volume=2450000,
                vwap=55510,
            ),
            option_chain=OptionChainSnapshot(
                underlying="BANKNIFTY",
                expiry="25Jun2026",
                spot_price=55620,
                pcr=1.18,
                max_pain=55600,
                call_oi={56000.0: call_oi},
                put_oi={55200.0: put_oi},
                call_volume={56000.0: call_volume},
                put_volume={55200.0: put_volume},
            ),
        )

    engine = FeatureEngine()
    baseline = engine.build(context(1000, 1200, 500, 600))
    current_context = context(1150, 1600, 650, 900)
    current = engine.build(current_context)

    assert baseline.option_flow_baseline_available is False
    assert current.call_oi_change == 150
    assert current.put_oi_change == 400
    assert current.call_volume_change == 150
    assert current.put_volume_change == 300
    assert LiquidityAgent().analyze(current_context, current).opinion == "liquidity_change_observed"
    assert SmartMoneyOiAgent().analyze(current_context, current).opinion == "put_oi_building_faster"


def test_feature_engine_builds_top_of_book_microstructure_advisory():
    context = MarketContext(
        snapshot=MarketSnapshot(
            symbol="BANKNIFTY",
            timestamp=datetime(2026, 6, 22, 9, 15),
            last_price=55620,
            open=55400,
            high=55740,
            low=55320,
            close=55620,
            volume=2450000,
            vwap=55510,
        ),
        option_chain=OptionChainSnapshot(
            underlying="BANKNIFTY",
            expiry="25Jun2026",
            spot_price=55620,
            pcr=1.18,
            max_pain=55600,
            call_best_bid={56000.0: 99.0},
            call_best_ask={56000.0: 101.0},
            put_best_bid={55200.0: 119.0},
            put_best_ask={55200.0: 121.0},
            call_bid_quantity={56000.0: 180},
            call_ask_quantity={56000.0: 80},
            put_bid_quantity={55200.0: 120},
            put_ask_quantity={55200.0: 120},
        ),
    )

    features = FeatureEngine().build(context)
    advisory = MicrostructureAgent().analyze(context, features)

    assert features.market_depth_available is True
    assert round(features.average_bid_ask_spread_pct or 0, 3) == 1.833
    assert round(features.order_book_imbalance or 0, 3) == 0.2
    assert features.liquidity_map_available is True
    assert (features.strongest_bid_liquidity_strike, features.strongest_bid_liquidity_quantity) == (56000.0, 180)
    assert (features.strongest_ask_liquidity_strike, features.strongest_ask_liquidity_quantity) == (55200.0, 120)
    assert advisory.opinion == "bid_depth_dominant"
    assert advisory.influenced_decision is False


def test_watchlist_runner_writes_one_journal_row_per_symbol(tmp_path):
    journal_file = tmp_path / "watchlist_journal.jsonl"
    pipeline = PaperDecisionPipeline(
        config=AppConfigForTest.mock_with_journal(str(journal_file))
    )

    result = pipeline.run_watchlist(["NIFTY", "BANKNIFTY"])
    rows = TradeJournal(str(journal_file)).read_all()

    assert result.errors == {}
    assert [item.recommendation.symbol for item in result.results] == ["NIFTY", "BANKNIFTY"]
    assert [item.journal_id for item in result.results] == ["paper-000001", "paper-000002"]
    assert [row["symbol"] for row in rows] == ["NIFTY", "BANKNIFTY"]


def test_watchlist_runner_keeps_going_when_one_symbol_fails(tmp_path):
    replay_file = tmp_path / "replay.csv"
    replay_file.write_text(
        "\n".join(
            [
                "symbol,timestamp,last_price,open,high,low,close,volume,vwap",
                "BANKNIFTY,2026-05-28T09:16:00,55620,55400,55740,55320,55620,2450000,55510",
            ]
        ),
        encoding="utf-8",
    )
    pipeline = PaperDecisionPipeline(
        config=AppConfigForTest.replay_no_journal(str(replay_file))
    )

    result = pipeline.run_watchlist(["BANKNIFTY", "MISSING"])

    assert [item.recommendation.symbol for item in result.results] == ["BANKNIFTY"]
    assert "MISSING" in result.errors
    assert "No replay rows found" in result.errors["MISSING"]


def test_journal_summary_reports_counts_and_symbol_breakdown():
    rows = [
        {
            "status": "REJECTED",
            "symbol": "NIFTY",
            "strategy": "watchlist",
            "confidence": 72.5,
            "approved": False,
        },
        {
            "status": "PAPER_ORDER_CREATED",
            "symbol": "BANKNIFTY",
            "strategy": "short_strangle",
            "confidence": 75.2,
            "approved": True,
        },
        {
            "status": "PAPER_ORDER_CREATED",
            "symbol": "BANKNIFTY",
            "strategy": "short_strangle",
            "confidence": 80.0,
            "approved": True,
        },
    ]

    summary = summarize_journal(rows)

    assert summary.total == 3
    assert summary.accepted == 2
    assert summary.rejected == 1
    assert summary.average_confidence == 75.9
    assert summary.by_status == {"REJECTED": 1, "PAPER_ORDER_CREATED": 2}
    assert summary.by_strategy == {"watchlist": 1, "short_strangle": 2}
    assert [item.symbol for item in summary.by_symbol] == ["BANKNIFTY", "NIFTY"]
    assert summary.by_symbol[0].average_confidence == 77.6
    assert summary.by_symbol[0].latest_status == "PAPER_ORDER_CREATED"
    assert "Paper Journal Summary" in summary.to_text()
    assert '"total": 3' in summary.to_json()


def test_empty_journal_summary_is_zeroed():
    summary = summarize_journal([])

    assert summary.total == 0
    assert summary.accepted == 0
    assert summary.rejected == 0
    assert summary.average_confidence == 0.0
    assert summary.by_symbol == []


def test_paper_execution_opens_position_for_approved_trade(tmp_path):
    position_store = PaperPositionStore(str(tmp_path / "positions.json"))
    recommendation = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.SHORT_STRANGLE,
        direction=Bias.NEUTRAL,
        legs=[
            TradeLeg(symbol="BANKNIFTY 56000 CE", side="SELL", quantity=1, entry_price=100),
            TradeLeg(symbol="BANKNIFTY 55200 PE", side="SELL", quantity=1, entry_price=120),
        ],
        confidence=82,
        risk_level=RiskLevel.LOW_MODERATE,
        position_size=1.0,
        reasons=["Test approved paper trade."],
        agent_consensus={"test_agent": "neutral"},
        approved=True,
    )

    result = PaperExecutionEngine(position_store=position_store).execute(recommendation)
    positions = position_store.read_all()

    assert result.position_id == "position-000001"
    assert len(positions) == 1
    assert positions[0]["symbol"] == "BANKNIFTY"
    assert positions[0]["status"] == "open"
    assert positions[0]["legs"][0]["side"] == "SELL"
    assert positions[0]["entry_prices"]["BANKNIFTY 56000 CE"] == 100.0


def test_shoonya_execution_records_intended_order_without_live_placement(tmp_path):
    intended_orders = IntendedOrderStore(str(tmp_path / "intended_orders.jsonl"))
    recommendation = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.SHORT_STRANGLE,
        direction=Bias.NEUTRAL,
        legs=[
            TradeLeg(symbol="BANKNIFTY 56000 CE", side="SELL", quantity=1, entry_price=100),
            TradeLeg(symbol="BANKNIFTY 55200 PE", side="SELL", quantity=1, entry_price=120),
        ],
        confidence=82,
        risk_level=RiskLevel.LOW_MODERATE,
        position_size=1.0,
        reasons=["Test approved paper trade."],
        agent_consensus={"test_agent": "neutral"},
        approved=True,
    )

    result = PaperExecutionEngine(
        broker_execution=ShoonyaExecutionAdapter(
            ExecutionConfig(broker=ExecutionBrokerName.SHOONYA)
        ),
        intended_order_store=intended_orders,
    ).execute(recommendation)
    rows = intended_orders.read_all()

    assert result.status == "PAPER_ORDER_CREATED"
    assert "Shoonya intended order recorded" in result.message
    assert rows[0]["broker"] == "shoonya"
    assert rows[0]["live_order_placement_enabled"] is False
    assert rows[0]["legs"][0]["symbol"] == "BANKNIFTY 56000 CE"


def test_shoonya_execution_blocks_live_order_placement_until_implemented():
    recommendation = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.SHORT_STRANGLE,
        direction=Bias.NEUTRAL,
        legs=[TradeLeg(symbol="BANKNIFTY 56000 CE", side="SELL", quantity=1, entry_price=100)],
        confidence=82,
        risk_level=RiskLevel.LOW_MODERATE,
        position_size=1.0,
        reasons=["Test approved paper trade."],
        agent_consensus={"test_agent": "neutral"},
        approved=True,
    )
    adapter = ShoonyaExecutionAdapter(
        ExecutionConfig(
            broker=ExecutionBrokerName.SHOONYA,
            live_order_placement_enabled=True,
        )
    )

    try:
        adapter.prepare_order(recommendation)
    except NotImplementedError as exc:
        assert "intentionally blocked" in str(exc)
    else:
        raise AssertionError("Expected live Shoonya placement to be blocked.")


def test_paper_entry_pricer_adds_missing_leg_prices():
    pricer = PaperEntryPricer(
        StaticPriceProvider(
            {
                "BANKNIFTY 56000 CE": 100.0,
                "BANKNIFTY 55200 PE": 120.0,
            }
        )
    )
    recommendation = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.SHORT_STRANGLE,
        direction=Bias.NEUTRAL,
        legs=[
            TradeLeg(symbol="BANKNIFTY 56000 CE", side="SELL", quantity=1),
            TradeLeg(symbol="BANKNIFTY 55200 PE", side="SELL", quantity=1),
        ],
        confidence=82,
        risk_level=RiskLevel.LOW_MODERATE,
        position_size=1.0,
        reasons=["Test approved paper trade."],
        agent_consensus={"test_agent": "neutral"},
        approved=True,
    )

    priced = pricer.price(recommendation)

    assert [leg.entry_price for leg in priced.legs] == [100.0, 120.0]


def test_paper_entry_pricer_preserves_existing_prices_and_skips_rejected():
    pricer = PaperEntryPricer(StaticPriceProvider({"BANKNIFTY FUT": 55700.0}))
    approved = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.FUTURES_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[TradeLeg(symbol="BANKNIFTY FUT", side="BUY", quantity=1, entry_price=55600)],
        confidence=80,
        risk_level=RiskLevel.LOW,
        position_size=1.0,
        reasons=["Test futures trade."],
        agent_consensus={"test_agent": "bullish"},
        approved=True,
    )
    rejected = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.WATCHLIST,
        direction=Bias.NEUTRAL,
        legs=[TradeLeg(symbol="BANKNIFTY FUT", side="BUY", quantity=1)],
        confidence=40,
        risk_level=RiskLevel.MODERATE,
        position_size=0.0,
        reasons=["Rejected."],
        agent_consensus={"test_agent": "neutral"},
        approved=False,
    )

    assert pricer.price(approved).legs[0].entry_price == 55600
    assert pricer.price(rejected).legs[0].entry_price is None


def test_paper_execution_uses_entry_pricer_before_opening_position(tmp_path):
    position_store = PaperPositionStore(str(tmp_path / "positions.json"))
    recommendation = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.FUTURES_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[TradeLeg(symbol="BANKNIFTY FUT", side="BUY", quantity=1)],
        confidence=80,
        risk_level=RiskLevel.LOW,
        position_size=1.0,
        reasons=["Test futures trade."],
        agent_consensus={"test_agent": "bullish"},
        approved=True,
    )

    result = PaperExecutionEngine(
        position_store=position_store,
        entry_pricer=PaperEntryPricer(StaticPriceProvider({"BANKNIFTY FUT": 55700.0})),
    ).execute(recommendation)

    positions = position_store.read_all()
    assert result.recommendation.legs[0].entry_price == 55700.0
    assert positions[0]["entry_prices"]["BANKNIFTY FUT"] == 55700.0


def test_paper_execution_does_not_open_position_for_rejected_trade(tmp_path):
    position_store = PaperPositionStore(str(tmp_path / "positions.json"))
    recommendation = TradeRecommendation(
        symbol="NIFTY",
        strategy=Strategy.WATCHLIST,
        direction=Bias.NEUTRAL,
        legs=[],
        confidence=52,
        risk_level=RiskLevel.MODERATE,
        position_size=0.0,
        reasons=["Rejected test trade."],
        agent_consensus={"test_agent": "neutral"},
        approved=False,
    )

    result = PaperExecutionEngine(position_store=position_store).execute(recommendation)

    assert result.position_id is None
    assert position_store.read_all() == []


def test_position_store_can_close_open_position(tmp_path):
    position_store = PaperPositionStore(str(tmp_path / "positions.json"))
    recommendation = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.FUTURES_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[TradeLeg(symbol="BANKNIFTY FUT", side="BUY", quantity=1)],
        confidence=80,
        risk_level=RiskLevel.LOW,
        position_size=1.0,
        reasons=["Test futures trade."],
        agent_consensus={"test_agent": "bullish"},
        approved=True,
    )
    result = PaperExecutionEngine(position_store=position_store).execute(recommendation)

    closed = position_store.close(result.position_id, "manual_test_exit")

    assert closed.status.value == "closed"
    assert closed.exit_reason == "manual_test_exit"
    assert position_store.open_positions() == []


def test_position_store_rejects_double_close(tmp_path):
    position_store = PaperPositionStore(str(tmp_path / "positions.json"))
    recommendation = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.FUTURES_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[TradeLeg(symbol="BANKNIFTY FUT", side="BUY", quantity=1)],
        confidence=80,
        risk_level=RiskLevel.LOW,
        position_size=1.0,
        reasons=["Test futures trade."],
        agent_consensus={"test_agent": "bullish"},
        approved=True,
    )
    result = PaperExecutionEngine(position_store=position_store).execute(recommendation)
    position_store.close(result.position_id, "first_exit")

    try:
        position_store.close(result.position_id, "second_exit")
    except ValueError as exc:
        assert "already closed" in str(exc)
    else:
        raise AssertionError("Expected closing an already closed position to fail.")


def test_position_store_reports_missing_position_on_close(tmp_path):
    position_store = PaperPositionStore(str(tmp_path / "positions.json"))

    try:
        position_store.close("position-missing", "manual_exit")
    except ValueError as exc:
        assert "not found" in str(exc)
    else:
        raise AssertionError("Expected closing a missing position to fail.")


def test_close_position_tool_records_explicit_realized_pnl(tmp_path, monkeypatch, capsys):
    positions_file = tmp_path / "positions.json"
    position_store = PaperPositionStore(str(positions_file))
    recommendation = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.FUTURES_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[TradeLeg(symbol="BANKNIFTY", side="BUY", quantity=1, entry_price=55500)],
        confidence=80,
        risk_level=RiskLevel.LOW,
        position_size=1.0,
        reasons=["Test futures trade."],
        agent_consensus={"test_agent": "bullish"},
        approved=True,
    )
    result = PaperExecutionEngine(position_store=position_store).execute(recommendation)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "tools/close_position.py",
            result.position_id,
            "--positions-file",
            str(positions_file),
            "--reason",
            "manual_target",
            "--realized-pnl",
            "125.5",
        ],
    )

    runpy.run_path("tools/close_position.py", run_name="__main__")

    rows = PaperPositionStore(str(positions_file)).read_all()
    assert rows[0]["status"] == "closed"
    assert rows[0]["exit_reason"] == "manual_target"
    assert rows[0]["realized_pnl"] == 125.5
    assert "realized_pnl=125.50" in capsys.readouterr().out


def test_close_position_tool_calculates_realized_pnl_from_market(tmp_path, monkeypatch):
    replay_file = tmp_path / "replay.csv"
    replay_file.write_text(
        "\n".join(
            [
                "symbol,timestamp,last_price,open,high,low,close,volume,vwap",
                "BANKNIFTY,2026-05-28T09:16:00,55620,55400,55740,55320,55620,2450000,55510",
            ]
        ),
        encoding="utf-8",
    )
    positions_file = tmp_path / "positions.json"
    position_store = PaperPositionStore(str(positions_file))
    recommendation = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.FUTURES_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[TradeLeg(symbol="BANKNIFTY", side="BUY", quantity=1, entry_price=55500)],
        confidence=80,
        risk_level=RiskLevel.LOW,
        position_size=1.0,
        reasons=["Test futures trade."],
        agent_consensus={"test_agent": "bullish"},
        approved=True,
    )
    result = PaperExecutionEngine(position_store=position_store).execute(recommendation)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "tools/close_position.py",
            result.position_id,
            "--positions-file",
            str(positions_file),
            "--reason",
            "manual_market_exit",
            "--price-from-market",
            "--provider",
            "replay",
            "--replay-file",
            str(replay_file),
        ],
    )

    runpy.run_path("tools/close_position.py", run_name="__main__")

    rows = PaperPositionStore(str(positions_file)).read_all()
    assert rows[0]["status"] == "closed"
    assert rows[0]["exit_reason"] == "manual_market_exit"
    assert rows[0]["realized_pnl"] == 120.0


def test_archive_daily_state_preserves_and_resets_daily_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    data_dir = tmp_path / "data"
    reports_dir = tmp_path / "reports"
    data_dir.mkdir()
    reports_dir.mkdir()
    journal_file = data_dir / "trade_journal.jsonl"
    positions_file = data_dir / "paper_positions.json"
    dashboard_file = reports_dir / "paper_dashboard.html"
    journal_file.write_text('{"journal_id": "paper-000001"}\n', encoding="utf-8")
    positions_file.write_text('[{"position_id": "position-000001"}]', encoding="utf-8")
    dashboard_file.write_text("<html>dashboard</html>", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "tools/archive_daily_state.py",
            "--journal-file",
            "data/trade_journal.jsonl",
            "--positions-file",
            "data/paper_positions.json",
            "--reports-dir",
            "reports",
            "--archive-root",
            "daily_archives",
            "--archive-name",
            "20260529_test",
        ],
    )

    runpy.run_path(
        str(ROOT_PATH / "tools" / "archive_daily_state.py"),
        run_name="__main__",
    )

    archive_dir = tmp_path / "daily_archives" / "20260529_test"
    assert (archive_dir / "data" / "trade_journal.jsonl").read_text(encoding="utf-8")
    assert (archive_dir / "data" / "paper_positions.json").read_text(encoding="utf-8")
    assert (archive_dir / "reports" / "paper_dashboard.html").read_text(encoding="utf-8")
    assert (archive_dir / "manifest.json").is_file()
    assert journal_file.read_text(encoding="utf-8") == ""
    assert positions_file.read_text(encoding="utf-8") == "[]\n"
    assert dashboard_file.is_file()


def test_position_summary_reports_open_and_closed_counts():
    rows = [
        {"symbol": "BANKNIFTY", "strategy": "short_strangle", "status": "open"},
        {"symbol": "BANKNIFTY", "strategy": "short_strangle", "status": "closed"},
        {"symbol": "NIFTY", "strategy": "watchlist", "status": "open"},
    ]

    summary = summarize_positions(rows)

    assert summary.total == 3
    assert summary.open == 2
    assert summary.closed == 1
    assert summary.by_symbol == {"BANKNIFTY": 2, "NIFTY": 1}
    assert summary.by_strategy == {"short_strangle": 2, "watchlist": 1}
    assert "Paper Position Summary" in summary.to_text()


def test_mark_to_market_calculates_buy_and_sell_leg_pnl():
    provider = StaticPriceProvider(
        {
            "BANKNIFTY 56000 CE": 80.0,
            "BANKNIFTY 55200 PE": 140.0,
            "BANKNIFTY FUT": 55700.0,
        }
    )
    positions = [
        {
            "position_id": "position-000001",
            "symbol": "BANKNIFTY",
            "strategy": "short_strangle",
            "position_size": 1.0,
            "entry_prices": {
                "BANKNIFTY 56000 CE": 100.0,
                "BANKNIFTY 55200 PE": 120.0,
            },
            "legs": [
                {"symbol": "BANKNIFTY 56000 CE", "side": "SELL", "quantity": 1},
                {"symbol": "BANKNIFTY 55200 PE", "side": "SELL", "quantity": 1},
            ],
        },
        {
            "position_id": "position-000002",
            "symbol": "BANKNIFTY",
            "strategy": "futures_momentum",
            "position_size": 0.5,
            "entry_prices": {"BANKNIFTY FUT": 55600.0},
            "legs": [{"symbol": "BANKNIFTY FUT", "side": "BUY", "quantity": 2}],
        },
    ]

    report = MarkToMarketEngine(provider).mark_positions(positions)

    assert report.positions[0].unrealized_pnl == 0.0
    assert report.positions[1].unrealized_pnl == 100.0
    assert report.total_unrealized_pnl == 100.0
    assert report.errors == {}
    assert "Total unrealized PnL: 100.00" in report.to_text()
    assert '"total_unrealized_pnl": 100.0' in report.to_json()


def test_mark_to_market_uses_normalized_crypto_exposure_quantity():
    provider = StaticPriceProvider({"BTCUSD": 71000.0, "ETHUSD": 2100.0})
    positions = [
        {
            "position_id": "btc",
            "symbol": "BTCUSD",
            "strategy": "ma_trend_pullback",
            "position_size": 1.0,
            "legs": [
                {
                    "symbol": "BTCUSD",
                    "side": "BUY",
                    "quantity": 1,
                    "entry_price": 70000.0,
                }
            ],
        },
        {
            "position_id": "eth",
            "symbol": "ETHUSD",
            "strategy": "ma_trend_pullback",
            "position_size": 1.0,
            "legs": [
                {
                    "symbol": "ETHUSD",
                    "side": "SELL",
                    "quantity": 1,
                    "entry_price": 2200.0,
                }
            ],
        },
    ]

    report = MarkToMarketEngine(provider).mark_positions(positions)

    assert report.positions[0].unrealized_pnl == 1000.0
    assert report.positions[1].unrealized_pnl == 100.0
    assert report.total_unrealized_pnl == 1100.0


def test_mark_to_market_reports_missing_entry_price():
    provider = StaticPriceProvider({"NIFTY FUT": 23050.0})
    positions = [
        {
            "position_id": "position-000001",
            "symbol": "NIFTY",
            "strategy": "futures_momentum",
            "position_size": 1.0,
            "legs": [{"symbol": "NIFTY FUT", "side": "BUY", "quantity": 1}],
        }
    ]

    report = MarkToMarketEngine(provider).mark_positions(positions)

    assert report.total_unrealized_pnl == 0.0
    assert report.positions[0].errors == ["NIFTY FUT: Missing entry price."]


def test_mark_to_market_reports_missing_option_price_without_underlying_fallback():
    provider = StaticPriceProvider({"BANKNIFTY": 55620.0})
    positions = [
        {
            "position_id": "position-000001",
            "symbol": "BANKNIFTY",
            "strategy": "short_strangle",
            "position_size": 1.0,
            "entry_prices": {
                "BANKNIFTY 56000 CE": 55620.0,
                "BANKNIFTY 55200 PE": 55620.0,
            },
            "legs": [
                {"symbol": "BANKNIFTY 56000 CE", "side": "SELL", "quantity": 1},
                {"symbol": "BANKNIFTY 55200 PE", "side": "SELL", "quantity": 1},
            ],
        }
    ]

    report = MarkToMarketEngine(provider).mark_positions(positions)

    assert report.total_unrealized_pnl == 0.0
    assert report.positions[0].errors == [
        "BANKNIFTY 56000 CE: 'BANKNIFTY 56000 CE'",
        "BANKNIFTY 55200 PE: 'BANKNIFTY 55200 PE'",
    ]


def test_mark_to_market_uses_replay_option_premiums(tmp_path):
    replay_file = tmp_path / "replay.csv"
    replay_file.write_text(
        "\n".join(
            [
                "symbol,timestamp,last_price,open,high,low,close,volume,vwap,oi,iv,india_vix,regime_hint,expiry,spot_price,pcr,max_pain,call_oi,put_oi,call_iv,put_iv,call_volume,put_volume,call_ltp,put_ltp",
                "BANKNIFTY,2026-05-28T09:16:00,55620,55400,55740,55320,55620,2450000,55510,0,18.5,13.2,range_bound,weekly,55620,1.18,55600,56000:890000,55200:760000,56000:18.7,55200:18.2,56000:120000,55200:104000,56000:110,55200:125",
            ]
        ),
        encoding="utf-8",
    )
    provider = build_market_data_provider(
        MarketDataConfig(
            provider=MarketDataProviderName.REPLAY,
            replay_file=str(replay_file),
        )
    )
    positions = [
        {
            "position_id": "position-000001",
            "symbol": "BANKNIFTY",
            "strategy": "short_strangle",
            "position_size": 1.0,
            "entry_prices": {
                "NFO:BANKNIFTY26JUN56000CE": 120.0,
                "NFO:BANKNIFTY26JUN55200PE": 100.0,
            },
            "legs": [
                {"symbol": "NFO:BANKNIFTY26JUN56000CE", "side": "SELL", "quantity": 1},
                {"symbol": "NFO:BANKNIFTY26JUN55200PE", "side": "SELL", "quantity": 1},
            ],
        }
    ]

    report = MarkToMarketEngine(provider).mark_positions(positions)

    assert report.total_unrealized_pnl == -15.0
    assert [leg.last_price for leg in report.positions[0].legs] == [110.0, 125.0]
    assert report.errors == {}


def test_exit_rules_suggest_stop_loss_target_and_hold():
    report = MarkToMarketReport(
        total_unrealized_pnl=70,
        positions=[
            position_mark("position-loss", "BANKNIFTY", -60),
            position_mark("position-target", "NIFTY", 120),
            position_mark("position-hold", "FINNIFTY", 10),
        ],
        errors={},
    )

    decisions = ExitRuleEngine(ExitRuleConfig(stop_loss=50, target=100)).evaluate(report)

    assert [decision.action for decision in decisions.decisions] == [
        "CLOSE",
        "CLOSE",
        "HOLD",
    ]
    assert decisions.decisions[0].reason == "stop_loss_hit_50"
    assert decisions.decisions[1].reason == "target_hit_100"


def test_exit_rules_ignore_zero_fixed_stop_and_target():
    report = MarkToMarketReport(
        total_unrealized_pnl=25,
        positions=[
            position_mark("position-profit", "BTCUSD", 25),
            position_mark("position-loss", "BTCUSD", -25),
        ],
        errors={},
    )

    decisions = ExitRuleEngine(ExitRuleConfig(stop_loss=0, target=0)).evaluate(report)

    assert [decision.action for decision in decisions.decisions] == ["HOLD", "HOLD"]
    assert [decision.reason for decision in decisions.decisions] == [
        "within_thresholds",
        "within_thresholds",
    ]


def test_exit_rules_hold_when_pricing_has_errors():
    report = MarkToMarketReport(
        total_unrealized_pnl=0,
        positions=[
            position_mark(
                "position-error",
                "BANKNIFTY",
                0,
                errors=["BANKNIFTY FUT: Missing entry price."],
            )
        ],
        errors={"position-error": ["BANKNIFTY FUT: Missing entry price."]},
    )

    decisions = ExitRuleEngine(ExitRuleConfig(stop_loss=50, target=100)).evaluate(report)

    assert decisions.decisions[0].action == "HOLD"
    assert decisions.decisions[0].reason == "pricing_error"


def test_exit_rules_close_on_confirmed_signal_reversal_after_minimum_hold():
    report = MarkToMarketReport(
        total_unrealized_pnl=-10,
        positions=[position_mark("position-reversal", "BTCUSD", -10)],
        errors={},
    )
    context = ExitSignalContext(
        direction="bullish",
        technical_history_count=20,
        entry_technical_history_count=15,
        previous_ema_fast=101,
        previous_ema_slow=100,
        ema_fast=99,
        ema_slow=100,
        supertrend_direction="bearish",
        consensus_strength=0.8,
    )

    decision = ExitRuleEngine(
        ExitRuleConfig(stop_loss=50, target=100)
    ).evaluate(report, {"position-reversal": context}).decisions[0]

    assert decision.action == "CLOSE"
    assert decision.reason == "signal_reversal_after_5_bars"


def test_exit_rules_hold_signal_reversal_before_minimum_hold():
    report = MarkToMarketReport(
        total_unrealized_pnl=-10,
        positions=[position_mark("position-young", "BTCUSD", -10)],
        errors={},
    )
    context = ExitSignalContext(
        direction="bullish",
        technical_history_count=19,
        entry_technical_history_count=15,
        previous_ema_fast=101,
        previous_ema_slow=100,
        ema_fast=99,
        ema_slow=100,
        supertrend_direction="bearish",
    )

    decision = ExitRuleEngine(
        ExitRuleConfig(stop_loss=50, target=100)
    ).evaluate(report, {"position-young": context}).decisions[0]

    assert decision.action == "HOLD"


def test_exit_rules_close_profitable_position_on_consensus_breakdown():
    report = MarkToMarketReport(
        total_unrealized_pnl=10,
        positions=[position_mark("position-profit", "NIFTY", 10)],
        errors={},
    )
    context = ExitSignalContext(
        direction="bullish",
        technical_history_count=20,
        entry_technical_history_count=15,
        consensus_strength=0.2,
    )

    decision = ExitRuleEngine(
        ExitRuleConfig(stop_loss=50, target=100)
    ).evaluate(report, {"position-profit": context}).decisions[0]

    assert decision.action == "CLOSE"
    assert decision.reason == "profitable_consensus_breakdown"


def test_exit_rules_use_atr_limits_for_crypto():
    mark = position_mark("position-crypto", "BTCUSD", -21)
    mark = PositionMark(
        **{**mark.__dict__, "exposure_quantity": 0.25}
    )
    report = MarkToMarketReport(
        total_unrealized_pnl=-21,
        positions=[mark],
        errors={},
    )
    context = ExitSignalContext(
        direction="bullish",
        technical_history_count=20,
        entry_technical_history_count=15,
        atr=40,
        crypto=True,
    )

    decision = ExitRuleEngine(
        ExitRuleConfig(stop_loss=1000, target=2000)
    ).evaluate(report, {"position-crypto": context}).decisions[0]

    assert decision.action == "CLOSE"
    assert decision.reason == "stop_loss_hit_20"


def test_exit_rules_move_to_breakeven_after_configured_r():
    report = MarkToMarketReport(
        total_unrealized_pnl=-1,
        positions=[position_mark("position-protected", "BTCUSD", -1)],
        errors={},
    )
    decision = ExitRuleEngine(
        ExitRuleConfig(
            stop_loss=50,
            target=200,
            move_sl_to_breakeven_at_r=1.0,
        )
    ).evaluate(
        report,
        position_states={"position-protected": {"peak_unrealized_pnl": 55}},
    ).decisions[0]

    assert decision.action == "CLOSE"
    assert decision.reason == "breakeven_protection_after_1R"


def test_exit_rules_apply_persists_peak_and_uses_atr_trailing_stop(tmp_path):
    position_store = PaperPositionStore(str(tmp_path / "positions.json"))
    recommendation = TradeRecommendation(
        symbol="BTCUSD",
        strategy=Strategy.CRYPTO_PERPETUAL_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[TradeLeg(symbol="BTCUSD", side="BUY", quantity=1, entry_price=100)],
        confidence=80,
        risk_level=RiskLevel.LOW,
        position_size=1.0,
        reasons=["Test trailing exit."],
        agent_consensus={"test_agent": "bullish"},
        execution_mode="PAPER_CRYPTO",
        approved=True,
    )
    result = PaperExecutionEngine(position_store=position_store).execute(recommendation)
    engine = ExitRuleEngine(
        ExitRuleConfig(
            stop_loss=20,
            target=0,
            atr_stop_multiplier=2,
            atr_target_multiplier=10,
            exit_strategy="atr_trailing",
            trail_after_r=1,
        )
    )
    context = ExitSignalContext(
        direction="bullish",
        technical_history_count=20,
        entry_technical_history_count=15,
        atr=10,
        crypto=True,
    )

    peak_mark = position_mark(result.position_id, "BTCUSD", 40)
    peak_mark = PositionMark(**{**peak_mark.__dict__, "exposure_quantity": 1})
    peak_report = MarkToMarketReport(
        total_unrealized_pnl=40,
        positions=[peak_mark],
        errors={},
    )
    held = engine.apply(peak_report, position_store, {result.position_id: context})
    assert held.decisions[0].action == "HOLD"
    assert position_store.read_all()[0]["peak_unrealized_pnl"] == 40

    pullback_mark = position_mark(result.position_id, "BTCUSD", 20)
    pullback_mark = PositionMark(
        **{**pullback_mark.__dict__, "exposure_quantity": 1}
    )
    pullback_report = MarkToMarketReport(
        total_unrealized_pnl=20,
        positions=[pullback_mark],
        errors={},
    )
    closed = engine.apply(pullback_report, position_store, {result.position_id: context})

    assert closed.decisions[0].action == "CLOSE"
    assert closed.decisions[0].reason == "atr_trailing_stop_from_peak_40"
    assert position_store.read_all()[0]["status"] == "closed"


def test_exit_rules_apply_closes_matching_positions(tmp_path):
    position_store = PaperPositionStore(str(tmp_path / "positions.json"))
    recommendation = TradeRecommendation(
        symbol="BANKNIFTY",
        strategy=Strategy.FUTURES_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[TradeLeg(symbol="BANKNIFTY FUT", side="BUY", quantity=1, entry_price=55600)],
        confidence=80,
        risk_level=RiskLevel.LOW,
        position_size=1.0,
        reasons=["Test futures trade."],
        agent_consensus={"test_agent": "bullish"},
        approved=True,
    )
    result = PaperExecutionEngine(position_store=position_store).execute(recommendation)
    report = MarkToMarketReport(
        total_unrealized_pnl=150,
        positions=[position_mark(result.position_id, "BANKNIFTY", 150)],
        errors={},
    )

    applied = ExitRuleEngine(ExitRuleConfig(stop_loss=50, target=100)).apply(
        report,
        position_store,
    )

    assert applied.applied == [result.position_id]
    rows = position_store.read_all()
    assert rows[0]["status"] == "closed"
    assert rows[0]["exit_reason"] == "target_hit_100"
    assert rows[0]["realized_pnl"] == 150


def test_daily_paper_runner_runs_watchlist_mtm_and_exit_evaluation(tmp_path):
    replay_file = tmp_path / "replay.csv"
    replay_file.write_text(
        "\n".join(
            [
                "symbol,timestamp,last_price,open,high,low,close,volume,vwap,oi,iv,india_vix,regime_hint,expiry,spot_price,pcr,max_pain,call_oi,put_oi,call_iv,put_iv,call_volume,put_volume",
                "BANKNIFTY,2026-05-28T09:16:00,55620,55400,55740,55320,55620,2450000,55510,0,18.5,13.2,range_bound,weekly,55620,1.18,55600,56000:890000,55200:760000,56000:18.7,55200:18.2,56000:120000,55200:104000",
            ]
        ),
        encoding="utf-8",
    )
    report = DailyPaperRunner(
        app_config=AppConfigForTest.replay_with_state(
            replay_file=str(replay_file),
            journal_file=str(tmp_path / "journal.jsonl"),
            positions_file=str(tmp_path / "positions.json"),
        ),
        run_config=DailyRunConfig(stop_loss=50, target=100),
    ).run(["BANKNIFTY"])

    assert len(report.watchlist.results) == 1
    assert report.watchlist.results[0].status in {"PAPER_ORDER_CREATED", "REJECTED"}
    assert report.mtm.total_unrealized_pnl == 0.0
    assert report.session_risk.accepted + report.session_risk.rejected == 1
    assert "Daily Paper Run" in report.to_text()
    assert "Stop trading: False" in report.to_text()
    assert "Risk config: stop_loss=50, target=100" in report.to_text()
    assert '"total_unrealized_pnl": 0.0' in report.to_json() or '"total_unrealized_pnl": 0' in report.to_json()


def test_daily_run_artifact_writer_saves_timestamped_report(tmp_path):
    replay_file = write_daily_replay_file(tmp_path)
    report = DailyPaperRunner(
        app_config=AppConfigForTest.replay_with_state(
            replay_file=str(replay_file),
            journal_file=str(tmp_path / "journal.jsonl"),
            positions_file=str(tmp_path / "positions.json"),
        ),
        run_config=DailyRunConfig(stop_loss=50, target=100),
    ).run(["BANKNIFTY"])

    output_path = write_daily_run_artifact(
        report,
        output_dir=tmp_path / "reports",
        output_format="json",
        created_at=datetime(2026, 5, 29, 9, 30, 0),
    )

    assert output_path == tmp_path / "reports" / "daily_paper_run_20260529_093000.json"
    assert output_path.is_file()
    content = output_path.read_text(encoding="utf-8")
    assert '"session_risk"' in content
    assert '"risk_config"' in content
    assert content.endswith("\n")


def test_react_dashboard_data_includes_summaries_and_artifacts(tmp_path):
    replay_file = write_daily_replay_file(tmp_path)
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    (reports_dir / "daily_paper_run_20260529_093000.json").write_text(
        "{}",
        encoding="utf-8",
    )
    report = DailyPaperRunner(
        app_config=AppConfigForTest.replay_with_state(
            replay_file=str(replay_file),
            journal_file=str(tmp_path / "journal.jsonl"),
            positions_file=str(tmp_path / "positions.json"),
        ),
        run_config=DailyRunConfig(stop_loss=50, target=100),
    ).run(["BANKNIFTY"])
    assert report.session_risk.accepted + report.session_risk.rejected == 1

    data = build_react_dashboard_data(
        journal_file=str(tmp_path / "journal.jsonl"),
        positions_file=str(tmp_path / "positions.json"),
        reports_dir=str(reports_dir),
        stop_loss=50,
        target=100,
        provider=MarketDataProviderName.REPLAY,
        replay_file=str(replay_file),
        generated_at=datetime(2026, 5, 29, 9, 45, 0),
    )
    output = write_react_dashboard_data(data, tmp_path / "dashboard-data.json")

    assert data["generated_at"] == "2026-05-29T09:45:00"
    assert data["journal"]["accepted"] + data["journal"]["rejected"] == 1
    assert data["risk_config"]["stop_loss"] == 50
    assert data["artifacts"][0]["name"] == "daily_paper_run_20260529_093000.json"
    assert output.read_text(encoding="utf-8").endswith("\n")


def test_daily_paper_run_tool_can_refresh_react_dashboard_data(tmp_path, monkeypatch):
    replay_file = write_daily_replay_file(tmp_path)
    journal_file = tmp_path / "journal.jsonl"
    positions_file = tmp_path / "positions.json"
    reports_dir = tmp_path / "reports"
    dashboard_data = tmp_path / "dashboard-data.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "tools/daily_paper_run.py",
            "--provider",
            "replay",
            "--replay-file",
            str(replay_file),
            "--watchlist",
            "BANKNIFTY",
            "--journal-file",
            str(journal_file),
            "--positions-file",
            str(positions_file),
            "--stop-loss",
            "50",
            "--target",
            "100",
            "--write-report",
            "--report-dir",
            str(reports_dir),
            "--format",
            "json",
            "--refresh-react-dashboard",
            "--react-dashboard-data",
            str(dashboard_data),
        ],
    )

    runpy.run_path(
        str(ROOT_PATH / "tools" / "daily_paper_run.py"),
        run_name="__main__",
    )

    report_files = list(reports_dir.glob("daily_paper_run_*.json"))
    assert len(report_files) == 1
    data = json.loads(dashboard_data.read_text(encoding="utf-8"))
    assert data["journal"]["accepted"] + data["journal"]["rejected"] == 1
    assert data["risk_config"]["stop_loss"] == 50.0
    assert data["artifacts"][0]["name"] == report_files[0].name


def test_zerodha_e2e_paper_tool_runs_health_daily_report_and_dashboard(
    tmp_path,
    monkeypatch,
):
    def fake_fetch_quotes(self, instrument_keys):
        payload = {}
        for instrument_key in instrument_keys:
            if instrument_key == "NSE:NIFTY BANK":
                payload[instrument_key] = {
                    "timestamp": "2026-05-29 10:15:00",
                    "last_price": 55620.0,
                    "ohlc": {
                        "open": 55400.0,
                        "high": 55740.0,
                        "low": 55320.0,
                        "close": 55620.0,
                    },
                    "volume": 2450000,
                    "average_price": 55510.0,
                }
            elif instrument_key.endswith("56000CE"):
                payload[instrument_key] = {
                    "oi": 500000,
                    "volume": 120000,
                    "last_price": 110.0,
                }
            elif instrument_key.endswith("55200PE"):
                payload[instrument_key] = {
                    "oi": 900000,
                    "volume": 104000,
                    "last_price": 125.0,
                }
            else:
                raise AssertionError(f"Unexpected instrument key: {instrument_key}")
        return payload

    monkeypatch.setattr(ZerodhaMarketDataProvider, "_fetch_quotes", fake_fetch_quotes)
    journal_file = tmp_path / "journal.jsonl"
    positions_file = tmp_path / "positions.json"
    reports_dir = tmp_path / "reports"
    dashboard_data = tmp_path / "dashboard-data.json"
    instrument_file = write_sample_contract_file(tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "tools/zerodha_e2e_paper_test.py",
            "--symbols",
            "BANKNIFTY",
            "--instrument-file",
            str(instrument_file),
            "--api-key",
            "test-api-key",
            "--access-token",
            "test-access-token",
            "--journal-file",
            str(journal_file),
            "--positions-file",
            str(positions_file),
            "--report-dir",
            str(reports_dir),
            "--react-dashboard-data",
            str(dashboard_data),
            "--format",
            "json",
        ],
    )

    runpy.run_path(
        str(ROOT_PATH / "tools" / "zerodha_e2e_paper_test.py"),
        run_name="__main__",
    )

    report_files = list(reports_dir.glob("daily_paper_run_*.json"))
    assert len(report_files) == 1
    journal_rows = TradeJournal(str(journal_file)).read_all()
    assert journal_rows[0]["symbol"] == "BANKNIFTY"
    assert journal_rows[0]["status"] == "REJECTED"
    positions = PaperPositionStore(str(positions_file)).read_all()
    assert positions == []
    data = json.loads(dashboard_data.read_text(encoding="utf-8"))
    assert data["journal"]["rejected"] == 1
    assert data["positions"]["open"] == 0
    assert data["artifacts"][0]["name"] == report_files[0].name


def test_daily_paper_runner_can_apply_exit_to_existing_position(tmp_path):
    replay_file = tmp_path / "replay.csv"
    replay_file.write_text(
        "\n".join(
            [
                "symbol,timestamp,last_price,open,high,low,close,volume,vwap",
                "BANKNIFTY,2026-05-28T09:16:00,55620,55400,55740,55320,55620,2450000,55510",
            ]
        ),
        encoding="utf-8",
    )
    positions_file = tmp_path / "positions.json"
    positions_file.write_text(
        """
[
  {
    "position_id": "position-000001",
    "opened_at": "2026-05-28T09:16:00",
    "symbol": "BANKNIFTY",
    "strategy": "futures_momentum",
    "direction": "bullish",
    "legs": [{"symbol": "BANKNIFTY", "side": "BUY", "quantity": 1, "entry_price": 55500}],
    "entry_confidence": 80,
    "risk_level": "low",
    "position_size": 1.0,
    "entry_prices": {"BANKNIFTY": 55500},
    "status": "open"
  }
]
""",
        encoding="utf-8",
    )
    report = DailyPaperRunner(
        app_config=AppConfigForTest.replay_with_state(
            replay_file=str(replay_file),
            journal_file=str(tmp_path / "journal.jsonl"),
            positions_file=str(positions_file),
        ),
        run_config=DailyRunConfig(stop_loss=50, target=100, apply_exits=True),
    ).run([])

    assert report.exits.applied == ["position-000001"]
    rows = PaperPositionStore(str(positions_file)).read_all()
    assert rows[0]["status"] == "closed"
    assert rows[0]["realized_pnl"] == 120.0
    assert report.session_risk.realized_pnl == 120.0


def test_daily_paper_runner_blocks_new_entries_when_session_loss_limit_hit(tmp_path):
    replay_file = tmp_path / "replay.csv"
    replay_file.write_text(
        "\n".join(
            [
                "symbol,timestamp,last_price,open,high,low,close,volume,vwap,oi,iv,india_vix,regime_hint,expiry,spot_price,pcr,max_pain,call_oi,put_oi,call_iv,put_iv,call_volume,put_volume,call_ltp,put_ltp",
                "BANKNIFTY,2026-05-28T09:16:00,55620,55400,55740,55320,55620,2450000,55510,0,18.5,13.2,range_bound,weekly,55620,1.18,55600,56000:890000,55200:760000,56000:18.7,55200:18.2,56000:120000,55200:104000,56000:110,55200:125",
            ]
        ),
        encoding="utf-8",
    )
    positions_file = tmp_path / "positions.json"
    positions_file.write_text(
        """
[
  {
    "position_id": "position-000001",
    "opened_at": "2026-05-28T09:16:00",
    "symbol": "BANKNIFTY",
    "strategy": "short_strangle",
    "direction": "neutral",
    "legs": [{"symbol": "BANKNIFTY", "side": "BUY", "quantity": 1, "entry_price": 55500}],
    "entry_confidence": 80,
    "risk_level": "low",
    "position_size": 1.0,
    "entry_prices": {"BANKNIFTY": 55500},
    "status": "closed",
    "closed_at": "2026-05-28T10:00:00",
    "exit_reason": "stop_loss_hit_50",
    "realized_pnl": -75
  }
]
""",
        encoding="utf-8",
    )
    report = DailyPaperRunner(
        app_config=AppConfigForTest.replay_with_state(
            replay_file=str(replay_file),
            journal_file=str(tmp_path / "journal.jsonl"),
            positions_file=str(positions_file),
        ),
        run_config=DailyRunConfig(stop_loss=50, target=100),
    ).run(["BANKNIFTY"])

    assert len(report.watchlist.results) == 1
    result = report.watchlist.results[0]
    assert result.status == "REJECTED"
    assert result.position_id is None
    assert result.recommendation.approved is False
    rows = PaperPositionStore(str(positions_file)).read_all()
    assert len(rows) == 1
    assert rows[0]["status"] == "closed"
    assert report.session_risk.stop_trading is True
    assert report.session_risk.rejected == 1


def test_daily_paper_runner_blocks_new_entries_at_max_open_positions(tmp_path):
    replay_file = write_daily_replay_file(tmp_path)
    report = DailyPaperRunner(
        app_config=AppConfigForTest.replay_with_state(
            replay_file=str(replay_file),
            journal_file=str(tmp_path / "journal.jsonl"),
            positions_file=str(tmp_path / "positions.json"),
        ),
        run_config=DailyRunConfig(
            stop_loss=50,
            target=100,
            max_open_positions=0,
        ),
    ).run(["BANKNIFTY"])

    result = report.watchlist.results[0]
    assert result.status == "REJECTED"
    assert result.position_id is None
    assert PaperPositionStore(str(tmp_path / "positions.json")).read_all() == []


def test_daily_paper_runner_blocks_new_symbol_entry_at_per_symbol_limit(tmp_path):
    replay_file = write_daily_replay_file(tmp_path)
    positions_file = tmp_path / "positions.json"
    positions_file.write_text(
        """
[
  {
    "position_id": "position-000001",
    "opened_at": "2026-05-28T09:16:00",
    "symbol": "BANKNIFTY",
    "strategy": "short_strangle",
    "direction": "neutral",
    "legs": [{"symbol": "BANKNIFTY", "side": "BUY", "quantity": 1, "entry_price": 55500}],
    "entry_confidence": 80,
    "risk_level": "low",
    "position_size": 1.0,
    "entry_prices": {"BANKNIFTY": 55500},
    "status": "open"
  }
]
""",
        encoding="utf-8",
    )
    report = DailyPaperRunner(
        app_config=AppConfigForTest.replay_with_state(
            replay_file=str(replay_file),
            journal_file=str(tmp_path / "journal.jsonl"),
            positions_file=str(positions_file),
        ),
        run_config=DailyRunConfig(
            stop_loss=50,
            target=100,
            max_positions_per_symbol=1,
        ),
    ).run(["BANKNIFTY"])

    result = report.watchlist.results[0]
    assert result.status == "REJECTED"
    assert result.position_id is None
    assert len(PaperPositionStore(str(positions_file)).read_all()) == 1


def test_daily_paper_runner_blocks_new_entry_when_projected_open_risk_is_too_high(tmp_path):
    replay_file = write_daily_replay_file(tmp_path)
    report = DailyPaperRunner(
        app_config=AppConfigForTest.replay_with_state(
            replay_file=str(replay_file),
            journal_file=str(tmp_path / "journal.jsonl"),
            positions_file=str(tmp_path / "positions.json"),
        ),
        run_config=DailyRunConfig(
            stop_loss=50,
            target=100,
            max_open_risk=49,
        ),
    ).run(["BANKNIFTY"])

    result = report.watchlist.results[0]
    assert result.status == "REJECTED"
    assert result.position_id is None
    assert PaperPositionStore(str(tmp_path / "positions.json")).read_all() == []


def test_dashboard_html_renders_core_sections_and_escapes_content():
    journal = summarize_journal(
        [
            {
                "status": "PAPER_ORDER_CREATED",
                "symbol": "<BANKNIFTY>",
                "strategy": "short_strangle",
                "confidence": 75.2,
                "approved": True,
            }
        ]
    )
    positions = summarize_positions(
        [{"symbol": "<BANKNIFTY>", "strategy": "short_strangle", "status": "open"}]
    )
    mtm = MarkToMarketReport(
        total_unrealized_pnl=120.0,
        positions=[position_mark("position-000001", "<BANKNIFTY>", 120.0)],
        errors={},
    )
    exits = ExitRuleEngine(ExitRuleConfig(stop_loss=50, target=100)).evaluate(mtm)

    session_risk = summarize_session_risk(
        journal=journal,
        positions=[
            {
                "symbol": "<BANKNIFTY>",
                "strategy": "short_strangle",
                "status": "open",
            },
            {
                "symbol": "NIFTY",
                "strategy": "futures_momentum",
                "status": "closed",
                "realized_pnl": -25,
            },
        ],
        mtm=mtm,
        stop_loss=50,
    )

    html = render_dashboard_html(
        journal,
        positions,
        mtm,
        exits,
        session_risk,
        RiskConfigSummary(
            stop_loss=50,
            target=100,
            session_risk_gate=True,
            max_open_positions=3,
            max_positions_per_symbol=1,
            max_open_risk=150,
        ),
    )

    assert "Trading Agent Paper Dashboard" in html
    assert "Session Risk Summary" in html
    assert "Risk Configuration" in html
    assert "Realized PnL" in html
    assert "Open Risk" in html
    assert "Stop Trading" in html
    assert "Journal By Symbol" in html
    assert "Positions By Symbol" in html
    assert "Open Position MTM" in html
    assert "Leg-Level PnL" in html
    assert "Exit Evaluation" in html
    assert "Entry Price" in html
    assert "Latest Price" in html
    assert "Leg PnL" in html
    assert "Exit Action" in html
    assert "&lt;BANKNIFTY&gt;" in html
    assert "<BANKNIFTY>" not in html
    assert "&lt;BANKNIFTY&gt; FUT" in html
    assert "100.00" in html
    assert "220.00" in html
    assert "120.00" in html
    assert "-25.00" in html
    assert "95.00" in html
    assert "50.00" in html
    assert "150" in html
    assert "target_hit_100" in html


class StaticPriceProvider:
    def __init__(self, prices: dict[str, float]) -> None:
        self.prices = prices

    def get_latest_context(self, symbol: str) -> MarketContext:
        price = self.prices[symbol]
        return MarketContext(
            snapshot=MarketSnapshot(
                symbol=symbol,
                timestamp=datetime.now(),
                last_price=price,
                open=price,
                high=price,
                low=price,
                close=price,
                volume=0,
                vwap=price,
            )
        )


def position_mark(
    position_id: str,
    symbol: str,
    unrealized_pnl: float,
    errors: list[str] | None = None,
) -> PositionMark:
    return PositionMark(
        position_id=position_id,
        symbol=symbol,
        strategy="test_strategy",
        unrealized_pnl=unrealized_pnl,
        legs=[
            LegMark(
                symbol=f"{symbol} FUT",
                side="BUY",
                quantity=1,
                entry_price=100,
                last_price=100 + unrealized_pnl,
                unrealized_pnl=unrealized_pnl,
                error=errors[0] if errors else None,
            )
        ],
        errors=errors or [],
    )


def write_sample_contract_file(tmp_path):
    instrument_file = tmp_path / "instruments.csv"
    instrument_file.write_text(
        "\n".join(
            [
                "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange",
                "260105,1002,NIFTY BANK,BANKNIFTY,0,,,0.05,1,EQ,NSE-INDICES,NSE",
                "999001,9901,BANKNIFTY26JUNFUT,BANKNIFTY,0,2026-06-25,0,0.05,15,FUT,NFO-FUT,NFO",
                "999002,9902,BANKNIFTY26JUN56000CE,BANKNIFTY,0,2026-06-25,56000,0.05,15,CE,NFO-OPT,NFO",
                "999003,9903,BANKNIFTY26JUN55200PE,BANKNIFTY,0,2026-06-25,55200,0.05,15,PE,NFO-OPT,NFO",
            ]
        ),
        encoding="utf-8",
    )
    return instrument_file


def write_daily_replay_file(tmp_path):
    replay_file = tmp_path / "replay.csv"
    replay_file.write_text(
        "\n".join(
            [
                "symbol,timestamp,last_price,open,high,low,close,volume,vwap,oi,iv,india_vix,regime_hint,expiry,spot_price,pcr,max_pain,call_oi,put_oi,call_iv,put_iv,call_volume,put_volume,call_ltp,put_ltp",
                "BANKNIFTY,2026-05-28T09:16:00,55620,55400,55740,55320,55620,2450000,55510,0,18.5,13.2,range_bound,weekly,55620,1.18,55600,56000:890000,55200:760000,56000:18.7,55200:18.2,56000:120000,55200:104000,56000:110,55200:125",
            ]
        ),
        encoding="utf-8",
    )
    return replay_file


def market_context_with_option_chain(
    spot_price: float,
    max_pain: float,
    call_oi: dict[float, int],
    put_oi: dict[float, int],
) -> MarketContext:
    return MarketContext(
        snapshot=MarketSnapshot(
            symbol="BANKNIFTY",
            timestamp=datetime.now(),
            last_price=spot_price,
            open=spot_price,
            high=spot_price,
            low=spot_price,
            close=spot_price,
            volume=0,
            vwap=spot_price,
        ),
        option_chain=OptionChainSnapshot(
            underlying="BANKNIFTY",
            expiry="weekly",
            spot_price=spot_price,
            pcr=1.1,
            max_pain=max_pain,
            call_oi=call_oi,
            put_oi=put_oi,
        ),
    )


class AppConfigForTest:
    @staticmethod
    def mock_with_journal(journal_file: str):
        from trading_ai.config import AppConfig, JournalConfig

        return AppConfig(
            market_data=MarketDataConfig(provider=MarketDataProviderName.MOCK),
            journal=JournalConfig(enabled=True, file_path=journal_file),
        )

    @staticmethod
    def replay_no_journal(replay_file: str):
        from trading_ai.config import AppConfig, JournalConfig

        return AppConfig(
            market_data=MarketDataConfig(
                provider=MarketDataProviderName.REPLAY,
                replay_file=replay_file,
            ),
            journal=JournalConfig(enabled=False),
        )

    @staticmethod
    def replay_with_state(replay_file: str, journal_file: str, positions_file: str):
        from trading_ai.config import AppConfig, JournalConfig, PositionConfig

        return AppConfig(
            market_data=MarketDataConfig(
                provider=MarketDataProviderName.REPLAY,
                replay_file=replay_file,
            ),
            journal=JournalConfig(enabled=True, file_path=journal_file),
            positions=PositionConfig(enabled=True, file_path=positions_file),
        )

