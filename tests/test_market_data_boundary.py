from __future__ import annotations

import pytest

from trading_ai.market_data import DeltaPublicWebSocketConfig, DeltaRestMarketData, FeatureBus


class FakeDeltaClient:
    def __init__(self):
        self.calls = []

    def get_products(self):
        self.calls.append(("GET_PRODUCTS", None, None))
        return {
            "result": [
                {
                    "id": 27,
                    "symbol": "BTCUSD",
                    "state": "live",
                    "tick_size": "0.5",
                    "contract_value": "0.001",
                    "minimum_order_size": 1,
                    "contract_type": "perpetual_futures",
                    "settling_asset": {"symbol": "INR"},
                }
            ]
        }

    def request(self, method, path, query=None):
        self.calls.append((method, path, query))
        return {"path": path, "query": query or {}}


def test_delta_rest_market_data_wraps_products_tickers_and_history(tmp_path) -> None:
    client = FakeDeltaClient()
    market = DeltaRestMarketData(client, product_catalog_store=_catalog_store(tmp_path))

    catalog = market.refresh_products()
    ticker = market.ticker("btcusd")
    candles = market.history_candles("BTCUSD", resolution="1m", start=10, end=20)

    assert catalog.by_symbol["BTCUSD"].product_id == 27
    assert ticker["path"] == "/v2/tickers/BTCUSD"
    assert candles["path"] == "/v2/history/candles"
    assert candles["query"] == {"symbol": "BTCUSD", "resolution": "1m", "start": 10, "end": 20}


def test_delta_rest_market_data_rejects_invalid_history_window(tmp_path) -> None:
    market = DeltaRestMarketData(FakeDeltaClient(), product_catalog_store=_catalog_store(tmp_path))

    with pytest.raises(ValueError, match="end must be after start"):
        market.history_candles("BTCUSD", resolution="1m", start=20, end=20)


def test_delta_public_ws_config_builds_current_india_subscription() -> None:
    payload = DeltaPublicWebSocketConfig().subscribe_payload(["candlestick_1m", "l2_orderbook"], ["ethusd", "BTCUSD"])

    assert DeltaPublicWebSocketConfig().url == "wss://public-socket.india.delta.exchange"
    assert payload == {
        "type": "subscribe",
        "payload": {
            "channels": [
                {"name": "candlestick_1m", "symbols": ["BTCUSD", "ETHUSD"]},
                {"name": "l2_orderbook", "symbols": ["BTCUSD", "ETHUSD"]},
            ]
        },
    }


def test_delta_public_ws_config_supports_symbolless_channels() -> None:
    payload = DeltaPublicWebSocketConfig().subscribe_payload(
        ["ticker"],
        ["BTCUSD"],
        symbolless_channels=["system_status", ""],
    )

    assert payload == {
        "type": "subscribe",
        "payload": {
            "channels": [
                {"name": "ticker", "symbols": ["BTCUSD"]},
                {"name": "system_status"},
            ]
        },
    }


def test_feature_bus_tracks_latest_symbol_timeframe_features() -> None:
    bus = FeatureBus()

    one_minute = bus.publish("btcusd", "1m", {"rsi": 55})
    bus.publish("BTCUSD", "5m", {"rsi": 61})

    assert bus.latest("BTCUSD", "1m") == one_minute
    assert [row.timeframe for row in bus.latest_for_symbol("btcusd")] == ["1m", "5m"]
    assert one_minute.to_dict()["features"] == {"rsi": 55}


def _catalog_store(tmp_path):
    from trading_ai.execution_engine.delta_product_catalog import DeltaProductCatalogStore

    return DeltaProductCatalogStore(str(tmp_path / "catalog.json"))
