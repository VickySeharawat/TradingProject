import json
from types import SimpleNamespace

from trading_ai.bybit_derivatives_context import BybitDerivativesContext


def test_bybit_context_subscribes_liquidations_and_merges_ratio():
    sent = []
    context = BybitDerivativesContext(
        ratio_fetcher=lambda symbol: {
            "result": {
                "list": [
                    {
                        "symbol": symbol,
                        "buyRatio": "0.61",
                        "sellRatio": "0.39",
                        "timestamp": "1780317900000",
                    }
                ]
            }
        }
    )
    context.on_open(SimpleNamespace(send=lambda payload: sent.append(json.loads(payload))))
    context.on_message(
        None,
        json.dumps(
            {
                "topic": "allLiquidation.BTCUSDT",
                "data": [
                    {"s": "BTCUSDT", "S": "Buy", "v": "2", "p": "70000"},
                    {"s": "BTCUSDT", "S": "Sell", "v": "1", "p": "71000"},
                ],
            }
        ),
    )

    snapshot = context.snapshot("BTCUSD")

    assert sent[0]["args"] == [
        "allLiquidation.BTCUSDT",
        "allLiquidation.ETHUSDT",
    ]
    assert snapshot["long_account_ratio"] == 0.61
    assert snapshot["short_account_ratio"] == 0.39
    assert snapshot["long_liquidation_notional"] == 140000.0
    assert snapshot["short_liquidation_notional"] == 71000.0
    assert snapshot["liquidation_socket_open"] is True


def test_bybit_context_ignores_unmapped_symbols():
    context = BybitDerivativesContext(ratio_fetcher=lambda symbol: {"result": {"list": []}})
    context.on_message(
        None,
        json.dumps(
            {
                "topic": "allLiquidation.SOLUSDT",
                "data": [{"s": "SOLUSDT", "S": "Buy", "v": "1", "p": "100"}],
            }
        ),
    )

    assert context.snapshot("BTCUSD")["long_liquidation_count"] == 0
