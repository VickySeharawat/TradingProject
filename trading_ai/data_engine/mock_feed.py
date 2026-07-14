from trading_ai.data_engine.providers import MockMarketDataProvider
from trading_ai.models import MarketContext


def build_mock_market_context() -> MarketContext:
    return MockMarketDataProvider().get_latest_context("BANKNIFTY")
