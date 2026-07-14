from __future__ import annotations

from types import SimpleNamespace
import time

import pytest

from trading_ai.config import MarketDataConfig, MarketDataProviderName
from trading_ai.kotak_session_service import (
    KotakSessionManager,
    KotakSessionRequestHandler,
    KotakSubscription,
    serve_kotak_session,
)


class FakeKotakClient:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.configuration = SimpleNamespace(
            edit_token=None,
            edit_sid=None,
            serverId=None,
        )
        self.NeoWebSocket = None
        self.on_message = None
        self.on_error = None
        self.on_open = None
        self.on_close = None
        self.subscribe_calls = []
        self.unsubscribe_calls = []

    def totp_login(self, mobile_number, ucc, totp):
        self.login_args = (mobile_number, ucc, totp)
        return {"data": {"token": "view-token", "sid": "view-sid"}}

    def totp_validate(self, mpin):
        self.validate_mpin = mpin
        self.configuration.edit_token = "edit-token"
        self.configuration.edit_sid = "edit-sid"
        self.configuration.serverId = "server-id"
        return {"data": {"token": "edit-token", "sid": "edit-sid"}}

    def subscribe(self, instrument_tokens, isIndex, isDepth):
        self.subscribe_calls.append((instrument_tokens, isIndex, isDepth))
        self.on_open("opened")

    def un_subscribe(self, instrument_tokens, isIndex, isDepth):
        self.unsubscribe_calls.append((instrument_tokens, isIndex, isDepth))

    def search_scrip(self, exchange_segment, symbol):
        if exchange_segment == "nse_fo":
            return [
                {
                    "pInstType": "FUTIDX",
                    "pSymbol": 900,
                    "pTrdSymbol": "BANKNIFTY26JUNFUT",
                    "pExpiryDate": "30Jun2026",
                    "lExpiryDate": 100,
                    "lLotSize": 30,
                },
                *[
                    {
                        "pInstType": "OPTIDX",
                        "pSymbol": token,
                        "pTrdSymbol": f"BANKNIFTY26JUN{strike}{option_type}",
                        "pOptionType": option_type,
                        "pExpiryDate": "30Jun2026",
                        "lExpiryDate": 100,
                        "lLotSize": 30,
                        "dStrikePrice;": strike * 100,
                    }
                    for strike, option_type, token in [
                        (54000, "CE", 101),
                        (54000, "PE", 102),
                        (54100, "CE", 103),
                        (54100, "PE", 104),
                        (54200, "CE", 105),
                        (54200, "PE", 106),
                    ]
                ],
            ]
        return [{"pTrdSymbol": symbol, "pSymbol": "26009"}]


def _manager(**manager_kwargs):
    clients = []

    def factory(**kwargs):
        client = FakeKotakClient(**kwargs)
        clients.append(client)
        return client

    manager = KotakSessionManager(
        MarketDataConfig(provider=MarketDataProviderName.KOTAK, api_key="consumer-token"),
        mobile_number="9876543210",
        ucc="CLIENT",
        mpin="123456",
        client_factory=factory,
        auto_startup=False,
        **manager_kwargs,
    )
    return manager, clients


def test_kotak_http_cors_allows_separate_nse_dashboard_origin():
    handler = object.__new__(KotakSessionRequestHandler)
    handler.headers = {"Origin": "http://127.0.0.1:5174"}
    sent_headers = []
    handler.send_header = lambda name, value: sent_headers.append((name, value))

    handler._write_cors_headers()

    assert ("Access-Control-Allow-Origin", "http://127.0.0.1:5174") in sent_headers


def test_kotak_manual_exit_records_displayed_paper_pnl(tmp_path):
    positions_file = tmp_path / "positions.json"
    positions_file.write_text(
        """[
  {
    "position_id": "position-000001",
    "opened_at": "2026-06-12T10:00:00",
    "symbol": "BANKNIFTY",
    "strategy": "option_selling",
    "direction": "bearish",
    "legs": [
      {
        "symbol": "BANKNIFTY 55500 CE",
        "side": "SELL",
        "quantity": 30,
        "entry_price": 100
      }
    ],
    "entry_confidence": 70,
    "risk_level": "moderate",
    "position_size": 1,
    "entry_prices": {"BANKNIFTY 55500 CE": 100},
    "status": "open"
  }
]""",
        encoding="utf-8",
    )
    manager, _ = _manager(positions_file=str(positions_file))

    closed = manager.close_paper_position("position-000001", 375.5)

    assert closed["status"] == "closed"
    assert closed["exit_reason"] == "manual_exit"
    assert closed["realized_pnl"] == 375.5


def test_kotak_session_manager_authenticates_once_and_keeps_client_in_memory():
    manager, clients = _manager()

    health = manager.login("654321")

    assert health["authenticated"] is True
    assert health["websocket_session_ready"] is True
    assert clients[0].login_args == ("+919876543210", "CLIENT", "654321")
    assert clients[0].validate_mpin == "123456"


def test_kotak_session_manager_auto_subscribes_indices_after_login(monkeypatch):
    manager, clients = _manager()
    manager.auto_startup = True
    monkeypatch.setattr(manager, "_discover_default_chain_when_ready", lambda: None)

    manager.login("654321")

    assert [
        call[0][0]["instrument_token"] for call in clients[0].subscribe_calls
    ] == ["26000", "26009", "26037"]
    assert all(call[1] is False for call in clients[0].subscribe_calls)


def test_kotak_session_manager_subscribes_and_caches_live_tick():
    manager, clients = _manager()
    manager.login("654321")
    subscription = KotakSubscription("nse_cm", "11536")

    manager.subscribe(subscription)
    clients[0].on_message(
        {
            "type": "stock_feed",
            "data": [{"tk": "11536", "ltp": "2313.30"}],
        }
    )

    assert manager.health()["socket_open"] is True
    assert manager.health()["cached_quote_count"] == 1
    assert manager.cached_quotes()["nse_cm:11536"]["data"]["ltp"] == "2313.30"
    assert clients[0].subscribe_calls == [
        ([{"exchange_segment": "nse_cm", "instrument_token": "11536"}], False, False)
    ]


def test_kotak_session_manager_caches_tick_emitted_during_subscribe():
    manager, clients = _manager()
    manager.login("654321")

    def subscribe(instrument_tokens, isIndex, isDepth):
        clients[0].on_message(
            {
                "type": "stock_feed",
                "data": [{"tk": instrument_tokens[0]["instrument_token"], "ltp": "2313.30"}],
            }
        )

    clients[0].subscribe = subscribe
    manager.subscribe(KotakSubscription("nse_cm", "11536"))

    assert manager.cached_quotes()["nse_cm:11536"]["data"]["ltp"] == "2313.30"


def test_kotak_session_manager_merges_partial_live_ticks():
    manager, clients = _manager()
    manager.login("654321")
    manager.subscribe(KotakSubscription("nse_cm", "11536"))

    clients[0].on_message({"type": "stock_feed", "data": [{"tk": "11536", "ltp": "2313.30"}]})
    clients[0].on_message({"type": "stock_feed", "data": [{"tk": "11536", "tbq": "100"}]})

    data = manager.cached_quotes()["nse_cm:11536"]["data"]
    assert data["ltp"] == "2313.30"
    assert data["tbq"] == "100"


def test_kotak_session_manager_builds_dashboard_overview():
    manager, clients = _manager()
    manager.login("654321")
    manager.subscribe(KotakSubscription("nse_cm", "26009"))
    clients[0].on_message(
        {
            "type": "stock_feed",
            "data": [{"tk": "26009", "ltp": "54120.00", "cng": "-10.00", "nc": "-0.02"}],
        }
    )

    overview = manager.overview()

    assert overview["health"]["authenticated"] is True
    assert overview["indices"]["BANKNIFTY"]["ltp"] == "54120.00"
    assert overview["banknifty_chain"]["ready"] is False


def test_kotak_session_manager_discovers_and_assembles_nearby_option_chain():
    manager, clients = _manager()
    manager.login("654321")
    manager.subscribe(KotakSubscription("nse_cm", "26009"))
    clients[0].on_message({"type": "stock_feed", "data": [{"tk": "26009", "ltp": "54120.00"}]})

    metadata = manager.discover_option_chain("BANKNIFTY", "26009", strikes_each_side=1)
    clients[0].on_message({"type": "stock_feed", "data": [{"tk": "103", "ltp": "100.00"}]})
    chain = manager.option_chain("BANKNIFTY")

    assert metadata["expiry"] == "30Jun2026"
    assert metadata["future"]["instrument_token"] == "900"
    assert [item["strike"] for item in metadata["options"]] == [54000.0, 54000.0, 54100.0, 54100.0, 54200.0, 54200.0]
    assert chain["options"][2]["quote"]["data"]["ltp"] == "100.00"


def test_kotak_session_manager_supports_index_subscriptions_search_and_unsubscribe():
    manager, clients = _manager()
    manager.login("654321")
    subscription = KotakSubscription("nse_cm", "26009", is_index=True)

    manager.subscribe(subscription)
    result = manager.search_scrip("nse_cm", "BANKNIFTY")
    manager.unsubscribe(subscription)

    assert result == [{"pTrdSymbol": "BANKNIFTY", "pSymbol": "26009"}]
    assert clients[0].subscribe_calls[0][1] is True
    assert clients[0].unsubscribe_calls[0][1] is True
    assert manager.health()["subscriptions"] == []


def test_kotak_session_manager_keeps_scrip_and_index_channel_variants():
    manager, _ = _manager()
    manager.login("654321")

    manager.subscribe(KotakSubscription("nse_cm", "26009"))
    manager.subscribe(KotakSubscription("nse_cm", "26009", is_index=True))

    assert len(manager.health()["subscriptions"]) == 2


def test_kotak_session_manager_reconnects_active_subscriptions_after_close(monkeypatch):
    manager, clients = _manager()
    manager.reconnect_delay_seconds = 0
    manager.login("654321")
    manager.subscribe(KotakSubscription("nse_cm", "26009", is_index=True))
    clients[0].subscribe_calls.clear()
    monkeypatch.setattr(
        "trading_ai.kotak_session_service.Thread",
        lambda target, daemon: SimpleNamespace(start=target),
    )

    manager._on_close("closed")

    assert clients[0].subscribe_calls == [
        ([{"exchange_segment": "nse_cm", "instrument_token": "26009"}], True, False)
    ]
    assert manager.health()["socket_open"] is True
    assert manager.health()["reconnecting"] is False


def test_kotak_session_manager_retries_failed_reconnect_until_socket_opens(monkeypatch):
    manager, clients = _manager()
    manager.reconnect_delay_seconds = 0
    manager.login("654321")
    manager.subscribe(KotakSubscription("nse_cm", "26009", is_index=True))
    attempts = []

    def flaky_subscribe(instrument_tokens, isIndex, isDepth):
        attempts.append((instrument_tokens, isIndex, isDepth))
        if len(attempts) == 1:
            raise RuntimeError("temporary reconnect failure")
        clients[0].on_open("opened")

    clients[0].subscribe = flaky_subscribe
    monkeypatch.setattr(
        "trading_ai.kotak_session_service.Thread",
        lambda target, daemon: SimpleNamespace(start=target),
    )

    manager._on_close("closed")

    assert len(attempts) == 2
    assert manager.health()["socket_open"] is True
    assert manager.health()["reconnecting"] is False
    assert manager.health()["last_error"] is None


def test_kotak_session_manager_waits_for_open_before_replaying_remaining_subscriptions(monkeypatch):
    manager, clients = _manager()
    manager.reconnect_delay_seconds = 0
    manager.login("654321")
    manager.subscribe(KotakSubscription("nse_cm", "26009"))
    manager.subscribe(KotakSubscription("nse_cm", "26037"))
    socket_states = []

    def record_socket_state(instrument_tokens, isIndex, isDepth):
        socket_states.append(manager.socket_open)
        clients[0].on_open("opened")

    clients[0].subscribe = record_socket_state
    monkeypatch.setattr(
        "trading_ai.kotak_session_service.Thread",
        lambda target, daemon: SimpleNamespace(start=target),
    )

    manager._on_close("closed")

    assert socket_states == [False, True]


def test_kotak_session_manager_waits_for_sdk_feed_channel_readiness(monkeypatch):
    manager, clients = _manager()
    manager.reconnect_open_timeout_seconds = 1
    manager.login("654321")
    manager.socket_open = True
    clients[0].NeoWebSocket = SimpleNamespace(is_hsw_open=0)

    def open_sdk_channel(_):
        clients[0].NeoWebSocket.is_hsw_open = 1

    monkeypatch.setattr("trading_ai.kotak_session_service.time.sleep", open_sdk_channel)

    assert manager._wait_for_feed_channel_open(clients[0]) is True


def test_kotak_session_manager_tracks_connection_times_and_clears_recovered_error():
    manager, _ = _manager()
    manager.login("654321")
    manager._on_error("Connection to remote host was lost.")

    manager._on_close("closed")
    disconnected_at = manager.health()["last_disconnected_at"]
    manager._on_open("opened")
    health = manager.health()

    assert disconnected_at is not None
    assert health["last_connected_at"] is not None
    assert health["last_disconnected_at"] == disconnected_at
    assert health["last_error"] is None


def test_kotak_session_manager_reports_option_chain_timeout_as_warning():
    manager, _ = _manager()
    manager.login("654321")

    manager._on_warning("BANKNIFTY option-chain discovery timed out waiting for spot LTP.")
    health = manager.health()

    assert health["last_warning"].startswith("BANKNIFTY option-chain discovery")
    assert health["last_error"] is None


def test_kotak_session_manager_requires_login_before_subscribe():
    manager, _ = _manager()

    with pytest.raises(ValueError, match="not authenticated"):
        manager.subscribe(KotakSubscription("nse_cm", "11536"))


def test_kotak_session_service_refuses_non_localhost_bind():
    with pytest.raises(ValueError, match="localhost"):
        serve_kotak_session(host="0.0.0.0", port=0, manager=_manager()[0])



def test_kotak_manager_strategy_profile_round_trip(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    manager = KotakSessionManager()

    loaded = manager.get_strategy_profile()
    nse_key = loaded["active_profiles"]["nse"]
    loaded["profiles"][nse_key]["min_strategy_confirmation"] = 82
    saved = manager.update_strategy_profile(loaded)

    assert saved["profiles"][nse_key]["min_strategy_confirmation"] == 82.0
    assert (tmp_path / "data" / "strategy_profiles.json").exists()


