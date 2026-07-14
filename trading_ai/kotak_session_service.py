from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from threading import Lock, Thread
import time
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from trading_ai.config import MarketDataConfig, MarketDataProviderName, _local_secret
from trading_ai.execution_engine.positions import PaperPositionStore
from trading_ai.kotak_health import _has_kotak_error, _normalize_mobile_number
from trading_ai.strategy_profile import StrategyProfileStore


@dataclass(frozen=True)
class KotakSubscription:
    exchange_segment: str
    instrument_token: str
    is_index: bool = False
    is_depth: bool = False

    def to_sdk_token(self) -> dict[str, str]:
        return {
            "exchange_segment": self.exchange_segment,
            "instrument_token": self.instrument_token,
        }

    @property
    def key(self) -> str:
        stream_kind = "index" if self.is_index else "scrip"
        if self.is_depth:
            stream_kind = "depth"
        return f"{stream_kind}:{self.exchange_segment}:{self.instrument_token}"


class KotakSessionManager:
    STARTUP_INDICES = {
        "NIFTY": "26000",
        "BANKNIFTY": "26009",
        "FINNIFTY": "26037",
    }

    def __init__(
        self,
        config: MarketDataConfig | None = None,
        *,
        mobile_number: str | None = None,
        ucc: str | None = None,
        mpin: str | None = None,
        client_factory: Callable[..., Any] | None = None,
        auto_startup: bool = True,
        reconnect_delay_seconds: float = 1.0,
        reconnect_open_timeout_seconds: float = 5.0,
        positions_file: str = "data/nse_paper_positions.json",
    ) -> None:
        self.config = config or MarketDataConfig(provider=MarketDataProviderName.KOTAK)
        self.mobile_number = mobile_number or _local_secret("KOTAK_MOBILE_NUMBER")
        self.ucc = ucc or _local_secret("KOTAK_UCC")
        self.mpin = mpin or _local_secret("KOTAK_MPIN")
        self.client_factory = client_factory or self._default_client_factory
        self.auto_startup = auto_startup
        self.reconnect_delay_seconds = reconnect_delay_seconds
        self.reconnect_open_timeout_seconds = reconnect_open_timeout_seconds
        self.positions_file = positions_file
        self.client: Any | None = None
        self.quotes: dict[str, dict[str, Any]] = {}
        self.subscriptions: dict[str, KotakSubscription] = {}
        self.option_chains: dict[str, dict[str, Any]] = {}
        self.socket_open = False
        self.last_error: str | None = None
        self.last_warning: str | None = None
        self.reconnecting = False
        self.last_connected_at: str | None = None
        self.last_disconnected_at: str | None = None
        self.strategy_profiles = StrategyProfileStore()
        self._lock = Lock()

    def get_strategy_profile(self) -> dict[str, Any]:
        return self.strategy_profiles.load()

    def update_strategy_profile(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.strategy_profiles.save(body)

    def close_paper_position(
        self,
        position_id: str,
        realized_pnl: float | int | None,
    ) -> dict[str, Any]:
        if realized_pnl is None or not math.isfinite(float(realized_pnl)):
            raise ValueError("A finite displayed paper PnL is required for manual exit.")
        return PaperPositionStore(self.positions_file).close(
            position_id=position_id,
            exit_reason="manual_exit",
            realized_pnl=float(realized_pnl),
        ).to_dict()

    def login(self, totp: str) -> dict[str, Any]:
        missing = []
        if not self.config.resolved_api_key():
            missing.append("KOTAK_TOKEN")
        if not self.mobile_number:
            missing.append("KOTAK_MOBILE_NUMBER")
        if not self.ucc:
            missing.append("KOTAK_UCC")
        if not self.mpin:
            missing.append("KOTAK_MPIN")
        if not totp:
            missing.append("totp")
        if missing:
            raise ValueError("Missing " + ", ".join(missing) + " for Kotak session login.")

        client = self.client_factory(
            environment="prod",
            access_token=None,
            neo_fin_key=None,
            consumer_key=self.config.resolved_api_key(),
        )
        login_response = client.totp_login(
            mobile_number=_normalize_mobile_number(self.mobile_number),
            ucc=self.ucc,
            totp=totp,
        )
        if _has_kotak_error(login_response):
            raise ValueError("Kotak TOTP login failed: " + _short_response(login_response))

        validate_response = client.totp_validate(mpin=self.mpin)
        if _has_kotak_error(validate_response):
            raise ValueError("Kotak MPIN validation failed: " + _short_response(validate_response))

        client.on_message = self._on_message
        client.on_error = self._on_error
        client.on_open = self._on_open
        client.on_close = self._on_close
        with self._lock:
            self.client = client
            self.socket_open = False
            self.last_error = None
            self.last_warning = None
            self.reconnecting = False
        if self.auto_startup:
            self._start_default_subscriptions()
        return self.health()

    def subscribe(self, subscription: KotakSubscription) -> dict[str, Any]:
        client = self._required_client()
        with self._lock:
            self.subscriptions[subscription.key] = subscription
        try:
            websocket = getattr(client, "NeoWebSocket", None)
            if websocket is not None and not self._wait_for_feed_channel_open(client):
                raise TimeoutError("Kotak WebSocket timed out waiting for feed channel readiness.")
            client.subscribe(
                instrument_tokens=[subscription.to_sdk_token()],
                isIndex=subscription.is_index,
                isDepth=subscription.is_depth,
            )
        except Exception:
            with self._lock:
                self.subscriptions.pop(subscription.key, None)
            raise
        return {"subscription": _subscription_dict(subscription), "health": self.health()}

    def unsubscribe(self, subscription: KotakSubscription) -> dict[str, Any]:
        client = self._required_client()
        client.un_subscribe(
            instrument_tokens=[subscription.to_sdk_token()],
            isIndex=subscription.is_index,
            isDepth=subscription.is_depth,
        )
        with self._lock:
            self.subscriptions.pop(subscription.key, None)
        return {"subscription": _subscription_dict(subscription), "health": self.health()}

    def search_scrip(self, exchange_segment: str, symbol: str) -> Any:
        return self._required_client().search_scrip(
            exchange_segment=exchange_segment,
            symbol=symbol,
        )

    def discover_option_chain(
        self,
        underlying: str,
        spot_instrument_token: str,
        strikes_each_side: int = 2,
    ) -> dict[str, Any]:
        spot_quote = self.quotes.get(f"nse_cm:{spot_instrument_token}", {}).get("data", {})
        if not spot_quote.get("ltp"):
            raise ValueError(f"No live spot LTP cached for nse_cm:{spot_instrument_token}.")
        spot_price = float(spot_quote["ltp"])
        results = self.search_scrip("nse_fo", underlying)
        if not isinstance(results, list):
            raise ValueError("Kotak derivative search failed: " + _short_response(results))

        options = [item for item in results if item.get("pInstType") == "OPTIDX"]
        futures = [item for item in results if item.get("pInstType") == "FUTIDX"]
        if not options:
            raise ValueError(f"No Kotak index options found for {underlying}.")

        nearest_expiry_ts = min(int(item["lExpiryDate"]) for item in options)
        expiry_options = [
            item for item in options if int(item.get("lExpiryDate", 0)) == nearest_expiry_ts
        ]
        strikes = sorted({_strike_price(item) for item in expiry_options})
        nearest_strike_index = min(
            range(len(strikes)),
            key=lambda index: abs(strikes[index] - spot_price),
        )
        selected_strikes = strikes[
            max(0, nearest_strike_index - strikes_each_side) :
            nearest_strike_index + strikes_each_side + 1
        ]
        selected_options = [
            item for item in expiry_options if _strike_price(item) in selected_strikes
        ]
        selected_future = (
            min(futures, key=lambda item: int(item.get("lExpiryDate", 0)))
            if futures
            else None
        )

        for item in selected_options:
            self.subscribe(KotakSubscription("nse_fo", str(item["pSymbol"])))
            self.subscribe(KotakSubscription("nse_fo", str(item["pSymbol"]), is_depth=True))
        if selected_future:
            self.subscribe(KotakSubscription("nse_fo", str(selected_future["pSymbol"])))

        metadata = {
            "underlying": underlying,
            "spot_instrument_token": spot_instrument_token,
            "spot_price": spot_price,
            "expiry": expiry_options[0].get("pExpiryDate"),
            "future": _contract_summary(selected_future) if selected_future else None,
            "options": [_contract_summary(item) for item in selected_options],
        }
        with self._lock:
            self.option_chains[underlying] = metadata
        return metadata

    def option_chain(self, underlying: str) -> dict[str, Any]:
        metadata = self.option_chains.get(underlying)
        if not metadata:
            raise ValueError(f"No discovered option chain for {underlying}.")

        options = []
        for contract in metadata["options"]:
            quote = self.quotes.get(f"nse_fo:{contract['instrument_token']}", {})
            options.append({**contract, "quote": quote})
        future = metadata.get("future")
        future_quote = (
            self.quotes.get(f"nse_fo:{future['instrument_token']}", {})
            if future
            else {}
        )
        return {**metadata, "future": ({**future, "quote": future_quote} if future else None), "options": options}

    def health(self) -> dict[str, Any]:
        with self._lock:
            client = self.client
            configuration = getattr(client, "configuration", None)
            return {
                "authenticated": bool(client),
                "websocket_session_ready": bool(
                    configuration
                    and getattr(configuration, "edit_token", None)
                    and getattr(configuration, "edit_sid", None)
                ),
                "socket_open": self.socket_open,
                "reconnecting": self.reconnecting,
                "last_connected_at": self.last_connected_at,
                "last_disconnected_at": self.last_disconnected_at,
                "subscriptions": [
                    _subscription_dict(item) for item in self.subscriptions.values()
                ],
                "cached_quote_count": len(self.quotes),
                "last_error": self.last_error,
                "last_warning": self.last_warning,
                "configured": {
                    "token": bool(self.config.resolved_api_key()),
                    "mobile_number": bool(self.mobile_number),
                    "ucc": bool(self.ucc),
                    "mpin": bool(self.mpin),
                },
            }

    def overview(self) -> dict[str, Any]:
        health = self.health()
        indices = {}
        for symbol, token in self.STARTUP_INDICES.items():
            quote = self.quotes.get(f"nse_cm:{token}", {})
            data = quote.get("data", {})
            indices[symbol] = {
                "instrument_token": token,
                "ltp": data.get("ltp"),
                "change": data.get("cng"),
                "change_pct": data.get("nc"),
                "received_at": quote.get("received_at"),
            }

        chain = self.option_chains.get("BANKNIFTY")
        return {
            "health": health,
            "indices": indices,
            "banknifty_chain": {
                "ready": bool(chain),
                "expiry": chain.get("expiry") if chain else None,
                "spot_price": chain.get("spot_price") if chain else None,
                "future": chain.get("future") if chain else None,
                "option_count": len(chain.get("options", [])) if chain else 0,
            },
            "readiness": self.readiness(),
            "strategy_profile": self.get_strategy_profile(),
        }

    def readiness(
        self,
        *,
        max_age_seconds: float = 30.0,
        require_banknifty_chain: bool = False,
    ) -> dict[str, Any]:
        health = self.health()
        errors = []
        if not health["authenticated"]:
            errors.append("Kotak session is not authenticated.")
        if not health["websocket_session_ready"]:
            errors.append("Kotak WebSocket session tokens are not ready.")
        if not health["socket_open"]:
            errors.append("Kotak WebSocket is not open.")

        now = datetime.now()
        for symbol, token in self.STARTUP_INDICES.items():
            quote = self.quotes.get(f"nse_cm:{token}")
            if not quote:
                errors.append(f"No cached {symbol} stream quote.")
                continue
            received_at = datetime.fromisoformat(str(quote["received_at"]))
            age = (now - received_at).total_seconds()
            if age > max_age_seconds:
                errors.append(f"{symbol} stream quote is stale ({age:.1f}s old).")

        chain = self.option_chains.get("BANKNIFTY")
        if require_banknifty_chain and not chain:
            errors.append("BANKNIFTY option chain is not ready.")
        if require_banknifty_chain and chain:
            missing_option_quotes = [
                contract["instrument_token"]
                for contract in chain["options"]
                if f"nse_fo:{contract['instrument_token']}" not in self.quotes
            ]
            if missing_option_quotes:
                errors.append("BANKNIFTY option-chain quotes are incomplete.")

        return {
            "ready": not errors,
            "mode": "live",
            "checked_at": now.isoformat(),
            "errors": errors,
            "warnings": [health["last_warning"]] if health["last_warning"] else [],
        }

    def cached_quotes(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return dict(self.quotes)

    def close(self) -> None:
        with self._lock:
            client = self.client
            self.client = None
            self.socket_open = False
            self.reconnecting = False
            self.subscriptions.clear()
        websocket = getattr(client, "NeoWebSocket", None)
        if not websocket:
            return
        for transport_name in ["hsWebsocket", "hsiWebsocket"]:
            transport = getattr(websocket, transport_name, None)
            if transport:
                try:
                    transport.close()
                except Exception:
                    pass

    def _on_message(self, message: Any) -> None:
        if not isinstance(message, dict):
            return
        data = message.get("data")
        if not isinstance(data, list):
            return
        received_at = datetime.now().isoformat()
        with self._lock:
            for item in data:
                if not isinstance(item, dict):
                    continue
                token = str(item.get("tk") or item.get("instrument_token") or "")
                exchange_segment = str(item.get("e") or item.get("exchange_segment") or "")
                if not token:
                    continue
                if not exchange_segment:
                    exchange_segment = self._exchange_segment_for_token(token)
                key = f"{exchange_segment}:{token}" if exchange_segment else token
                previous = self.quotes.get(key, {})
                previous_data = previous.get("data", {})
                self.quotes[key] = {
                    "feed_type": message.get("type"),
                    "received_at": received_at,
                    "data": {**previous_data, **item},
                }

    def _on_error(self, error: Any) -> None:
        with self._lock:
            self.last_error = str(error)

    def _on_warning(self, warning: Any) -> None:
        with self._lock:
            self.last_warning = str(warning)

    def _on_open(self, message: Any) -> None:
        with self._lock:
            self.socket_open = True
            self.reconnecting = False
            self.last_connected_at = datetime.now().isoformat()
            self.last_error = None

    def _on_close(self, message: Any) -> None:
        with self._lock:
            self.socket_open = False
            self.last_disconnected_at = datetime.now().isoformat()
            should_reconnect = bool(
                self.client
                and self.subscriptions
                and not self.reconnecting
            )
            if should_reconnect:
                self.reconnecting = True
        if should_reconnect:
            Thread(target=self._reconnect_after_close, daemon=True).start()

    def _required_client(self) -> Any:
        if not self.client:
            raise ValueError("Kotak session is not authenticated. Call /login with a fresh TOTP.")
        return self.client

    def _exchange_segment_for_token(self, token: str) -> str:
        return next(
            (
                subscription.exchange_segment
                for subscription in self.subscriptions.values()
                if subscription.instrument_token == token
            ),
            "",
        )

    def _default_client_factory(self, **kwargs: Any) -> Any:
        try:
            from neo_api_client import NeoAPI
        except ImportError as exc:
            raise ValueError(f"Kotak Neo SDK is not installed: {exc}") from exc
        return NeoAPI(**kwargs)

    def _start_default_subscriptions(self) -> None:
        for token in self.STARTUP_INDICES.values():
            self.subscribe(KotakSubscription("nse_cm", token))
        Thread(target=self._discover_default_chain_when_ready, daemon=True).start()

    def _reconnect_after_close(self) -> None:
        while True:
            time.sleep(self.reconnect_delay_seconds)
            with self._lock:
                client = self.client
                subscriptions = list(self.subscriptions.values())
                if self.socket_open or not client or not subscriptions:
                    self.reconnecting = False
                    return

            try:
                client.NeoWebSocket = None
                first, *remaining = subscriptions
                client.subscribe(
                    instrument_tokens=[first.to_sdk_token()],
                    isIndex=first.is_index,
                    isDepth=first.is_depth,
                )
                if not self._wait_for_feed_channel_open(client):
                    self._on_error("Kotak WebSocket reconnect timed out waiting for open.")
                    continue
                for subscription in remaining:
                    client.subscribe(
                        instrument_tokens=[subscription.to_sdk_token()],
                        isIndex=subscription.is_index,
                        isDepth=subscription.is_depth,
                    )
            except Exception as exc:
                self._on_error(f"Kotak WebSocket reconnect failed: {exc}")

    def _wait_for_feed_channel_open(self, client: Any) -> bool:
        deadline = time.monotonic() + self.reconnect_open_timeout_seconds
        while time.monotonic() < deadline:
            with self._lock:
                socket_open = self.socket_open
            websocket = getattr(client, "NeoWebSocket", None)
            sdk_channel_open = (
                websocket is None
                or getattr(websocket, "is_hsw_open", 1) == 1
            )
            if socket_open and sdk_channel_open:
                return True
            time.sleep(0.05)
        return False

    def _discover_default_chain_when_ready(self) -> None:
        for _ in range(20):
            try:
                self.discover_option_chain("BANKNIFTY", "26009")
                return
            except ValueError as exc:
                if "No live spot LTP cached" not in str(exc):
                    self._on_error(exc)
                    return
                time.sleep(0.5)
        self._on_warning("BANKNIFTY option-chain discovery timed out waiting for spot LTP.")

class KotakSessionHTTPServer(ThreadingHTTPServer):
    def __init__(self, server_address, manager: KotakSessionManager):
        super().__init__(server_address, KotakSessionRequestHandler)
        self.manager = manager


class KotakSessionRequestHandler(BaseHTTPRequestHandler):
    server: KotakSessionHTTPServer

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/health":
            self._write_json(200, self.server.manager.health())
            return
        if path == "/quotes":
            self._write_json(200, self.server.manager.cached_quotes())
            return
        if path == "/overview":
            self._write_json(200, self.server.manager.overview())
            return
        if path == "/readiness":
            query = parse_qs(parsed.query)
            self._write_json(
                200,
                self.server.manager.readiness(
                    max_age_seconds=float(query.get("max_age_seconds", ["30"])[0]),
                    require_banknifty_chain=_query_bool(query, "require_banknifty_chain"),
                ),
            )
            return
        if path.startswith("/option-chain/"):
            underlying = path.rsplit("/", maxsplit=1)[-1]
            self._write_json(200, self.server.manager.option_chain(underlying))
            return
        if path == "/strategy-profile":
            self._write_json(200, self.server.manager.get_strategy_profile())
            return
        self._write_json(404, {"error": "Not found."})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            body = self._read_json()
            if path == "/login":
                self._write_json(200, self.server.manager.login(str(body.get("totp", ""))))
                return
            if path == "/paper-position/close":
                self._write_json(
                    200,
                    self.server.manager.close_paper_position(
                        str(body.get("position_id", "")),
                        body.get("realized_pnl"),
                    ),
                )
                return
            if path == "/subscribe":
                self._write_json(200, self.server.manager.subscribe(_subscription_from_body(body)))
                return
            if path == "/unsubscribe":
                self._write_json(200, self.server.manager.unsubscribe(_subscription_from_body(body)))
                return
            if path == "/search":
                self._write_json(
                    200,
                    self.server.manager.search_scrip(
                        exchange_segment=str(body.get("exchange_segment", "")),
                        symbol=str(body.get("symbol", "")),
                    ),
                )
                return
            if path == "/discover-option-chain":
                self._write_json(
                    200,
                    self.server.manager.discover_option_chain(
                        underlying=str(body.get("underlying", "")),
                        spot_instrument_token=str(body.get("spot_instrument_token", "")),
                        strikes_each_side=int(body.get("strikes_each_side", 2)),
                    ),
                )
                return
            if path == "/strategy-profile":
                self._write_json(200, self.server.manager.update_strategy_profile(body))
                return
            if path == "/shutdown":
                self.server.manager.close()
                self._write_json(200, {"status": "shutting_down"})
                Thread(target=self.server.shutdown, daemon=True).start()
                return
            self._write_json(404, {"error": "Not found."})
        except Exception as exc:
            self._write_json(400, {"error": str(exc)})

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._write_cors_headers()
        self.end_headers()

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _write_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, default=str, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self._write_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _write_cors_headers(self) -> None:
        allowed_origins = {
            "http://127.0.0.1:5173",
            "http://127.0.0.1:5174",
            "http://localhost:5173",
            "http://localhost:5174",
        }
        request_origin = self.headers.get("Origin")
        allowed_origin = (
            request_origin
            if request_origin in allowed_origins
            else "http://127.0.0.1:5174"
        )
        self.send_header("Access-Control-Allow-Origin", allowed_origin)
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")


def serve_kotak_session(
    host: str = "127.0.0.1",
    port: int = 8765,
    manager: KotakSessionManager | None = None,
) -> None:
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("Kotak session service must bind to localhost.")
    server = KotakSessionHTTPServer((host, port), manager or KotakSessionManager())
    try:
        server.serve_forever()
    finally:
        server.manager.close()
        server.server_close()


def _subscription_from_body(body: dict[str, Any]) -> KotakSubscription:
    exchange_segment = str(body.get("exchange_segment", "")).strip()
    instrument_token = str(body.get("instrument_token", "")).strip()
    if not exchange_segment or not instrument_token:
        raise ValueError("exchange_segment and instrument_token are required.")
    return KotakSubscription(
        exchange_segment=exchange_segment,
        instrument_token=instrument_token,
        is_index=bool(body.get("is_index", False)),
        is_depth=bool(body.get("is_depth", False)),
    )


def _subscription_dict(subscription: KotakSubscription) -> dict[str, Any]:
    return {
        "exchange_segment": subscription.exchange_segment,
        "instrument_token": subscription.instrument_token,
        "is_index": subscription.is_index,
        "is_depth": subscription.is_depth,
    }


def _short_response(response: Any) -> str:
    return str(response)[:500]


def _strike_price(item: dict[str, Any]) -> float:
    return float(item.get("dStrikePrice;", 0.0)) / 100.0


def _contract_summary(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "instrument_token": str(item.get("pSymbol")),
        "trading_symbol": item.get("pTrdSymbol"),
        "instrument_type": item.get("pInstType"),
        "option_type": item.get("pOptionType"),
        "strike": _strike_price(item) if item.get("pInstType") == "OPTIDX" else None,
        "expiry": item.get("pExpiryDate"),
        "lot_size": int(item.get("lLotSize") or item.get("iLotSize") or 0),
    }


def _query_bool(query: dict[str, list[str]], name: str) -> bool:
    return query.get(name, ["false"])[0].lower() in {"1", "true", "yes"}
