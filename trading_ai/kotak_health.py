from __future__ import annotations

from dataclasses import dataclass
from threading import Event
from typing import Any

from trading_ai.config import MarketDataConfig
from trading_ai.data_engine.providers import KotakMarketDataProvider


@dataclass(frozen=True)
class KotakHealthItem:
    name: str
    ok: bool
    message: str


@dataclass(frozen=True)
class KotakHealthReport:
    items: list[KotakHealthItem]

    @property
    def ok(self) -> bool:
        return all(item.ok for item in self.items)

    def to_text(self) -> str:
        lines = ["Kotak Market Data Health Check"]
        for item in self.items:
            status = "OK" if item.ok else "FAIL"
            lines.append(f"[{status}] {item.name}: {item.message}")
        return "\n".join(lines)


@dataclass(frozen=True)
class KotakSessionConfig:
    mobile_number: str | None = None
    ucc: str | None = None
    totp: str | None = None
    mpin: str | None = None

    @property
    def enabled(self) -> bool:
        return any([self.mobile_number, self.ucc, self.totp, self.mpin])

    def missing_fields(self) -> list[str]:
        missing = []
        if not self.mobile_number:
            missing.append("KOTAK_MOBILE_NUMBER")
        if not self.ucc:
            missing.append("KOTAK_UCC")
        if not self.totp:
            missing.append("KOTAK_TOTP")
        if not self.mpin:
            missing.append("KOTAK_MPIN")
        return missing


class KotakHealthChecker:
    def __init__(
        self,
        config: MarketDataConfig,
        symbols: list[str],
        session_config: KotakSessionConfig | None = None,
        scrip_searches: list[tuple[str, str]] | None = None,
        index_stream_probes: list[tuple[str, str]] | None = None,
        scrip_stream_probes: list[tuple[str, str]] | None = None,
        stream_timeout_seconds: float = 8.0,
    ) -> None:
        self.config = config
        self.symbols = symbols
        self.session_config = session_config or KotakSessionConfig()
        self.scrip_searches = scrip_searches or []
        self.index_stream_probes = index_stream_probes or []
        self.scrip_stream_probes = scrip_stream_probes or []
        self.stream_timeout_seconds = stream_timeout_seconds

    def run(self) -> KotakHealthReport:
        items = [self._check_credentials()]
        if items[-1].ok:
            if self.session_config.enabled:
                session_item, client = self._check_session()
                items.append(session_item)
                if not session_item.ok:
                    return KotakHealthReport(items)
                items.append(self._check_websocket_ready(client))
                items.extend(self._check_scrip_searches(client))
                items.extend(self._check_index_streams(client))
                items.extend(self._check_scrip_streams(client))
            items.extend(self._check_quotes())
        return KotakHealthReport(items)

    def _check_credentials(self) -> KotakHealthItem:
        missing = []
        if not self.config.resolved_api_key():
            missing.append("KOTAK_CONSUMER_KEY, KOTAK_TOKEN, or KOTAK_API_KEY")

        if missing:
            return KotakHealthItem(
                name="credentials",
                ok=False,
                message="Missing " + ", ".join(missing) + ".",
            )
        return KotakHealthItem(
            name="credentials",
            ok=True,
            message="Kotak consumer token is present.",
        )

    def _check_session(self) -> tuple[KotakHealthItem, Any | None]:
        missing = self.session_config.missing_fields()
        if missing:
            return (
                KotakHealthItem(
                    name="session",
                    ok=False,
                    message="Missing " + ", ".join(missing) + " for Kotak TOTP session.",
                ),
                None,
            )

        try:
            from neo_api_client import NeoAPI
        except ImportError as exc:
            return (
                KotakHealthItem(
                    name="session",
                    ok=False,
                    message=f"Kotak Neo SDK is not installed: {exc}",
                ),
                None,
            )

        client = NeoAPI(environment="prod", consumer_key=self.config.resolved_api_key())
        login_response = client.totp_login(
            mobile_number=_normalize_mobile_number(self.session_config.mobile_number),
            ucc=self.session_config.ucc,
            totp=self.session_config.totp,
        )
        if _has_kotak_error(login_response):
            return (
                KotakHealthItem(
                    name="session",
                    ok=False,
                    message="TOTP login failed: " + _short_response(login_response),
                ),
                None,
            )

        validate_response = client.totp_validate(mpin=self.session_config.mpin)
        if _has_kotak_error(validate_response):
            return (
                KotakHealthItem(
                    name="session",
                    ok=False,
                    message="TOTP validation failed: " + _short_response(validate_response),
                ),
                None,
            )

        return (
            KotakHealthItem(
                name="session",
                ok=True,
                message="Kotak TOTP and MPIN session established.",
            ),
            client,
        )

    def _check_websocket_ready(self, client: Any) -> KotakHealthItem:
        configuration = client.configuration
        ready = bool(
            configuration.edit_token
            and configuration.edit_sid
        )
        return KotakHealthItem(
            name="websocket_session",
            ok=ready,
            message=(
                "Authenticated WebSocket session fields are present."
                if ready
                else "Kotak session did not return WebSocket session fields."
            ),
        )

    def _check_scrip_searches(self, client: Any) -> list[KotakHealthItem]:
        items = []
        for exchange_segment, symbol in self.scrip_searches:
            response = client.search_scrip(
                exchange_segment=exchange_segment,
                symbol=symbol,
            )
            if _has_kotak_error(response):
                items.append(
                    KotakHealthItem(
                        name=f"scrip_search:{exchange_segment}:{symbol}",
                        ok=False,
                        message=_short_response(response),
                    )
                )
                continue

            items.append(
                KotakHealthItem(
                    name=f"scrip_search:{exchange_segment}:{symbol}",
                    ok=True,
                    message=_summarize_scrip_search(response),
                )
            )
        return items

    def _check_index_streams(self, client: Any) -> list[KotakHealthItem]:
        return [
            self._check_stream(client, exchange_segment, instrument_token, is_index=True)
            for exchange_segment, instrument_token in self.index_stream_probes
        ]

    def _check_scrip_streams(self, client: Any) -> list[KotakHealthItem]:
        return [
            self._check_stream(client, exchange_segment, instrument_token, is_index=False)
            for exchange_segment, instrument_token in self.scrip_stream_probes
        ]

    def _check_stream(
        self,
        client: Any,
        exchange_segment: str,
        instrument_token: str,
        *,
        is_index: bool,
    ) -> KotakHealthItem:
        stream_kind = "index" if is_index else "scrip"
        received = Event()
        opened = Event()
        errors = []
        messages = []

        client.on_message = lambda message: (messages.append(message), received.set())
        client.on_error = lambda error: (errors.append(error), received.set())
        client.on_open = lambda message: opened.set()
        client.on_close = lambda message: None

        instruments = [
            {
                "exchange_segment": exchange_segment,
                "instrument_token": instrument_token,
            }
        ]
        try:
            client.subscribe(instrument_tokens=instruments, isIndex=is_index)
            received.wait(self.stream_timeout_seconds)
            if client.NeoWebSocket:
                client.un_subscribe(instrument_tokens=instruments, isIndex=is_index)
        except Exception as exc:
            errors.append(exc)
        finally:
            self._close_websocket(client)

        name = f"{stream_kind}_stream:{exchange_segment}:{instrument_token}"
        if messages:
            return KotakHealthItem(
                name=name,
                ok=True,
                message=f"Received Kotak {stream_kind} WebSocket update: "
                + _short_response(messages[0]),
            )
        if errors:
            return KotakHealthItem(
                name=name,
                ok=False,
                message=f"Kotak {stream_kind} WebSocket error: "
                + _short_response(errors[0]),
            )
        return KotakHealthItem(
            name=name,
            ok=False,
            message=(
                f"No Kotak {stream_kind} WebSocket update received within "
                f"{self.stream_timeout_seconds:g} seconds. "
                + (
                    "Socket opened successfully."
                    if opened.is_set()
                    else "Socket open callback was not observed."
                )
            ),
        )

    def _close_websocket(self, client: Any) -> None:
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

    def _check_quotes(self) -> list[KotakHealthItem]:
        try:
            provider = KotakMarketDataProvider(self.config)
        except Exception as exc:
            return [
                KotakHealthItem(
                    name="quote_provider",
                    ok=False,
                    message=str(exc),
                )
            ]

        items = []
        for symbol in self.symbols:
            try:
                context = provider.get_latest_context(symbol)
            except NotImplementedError as exc:
                items.append(
                    KotakHealthItem(
                        name=f"quote:{symbol}",
                        ok=False,
                        message=str(exc),
                    )
                )
                continue
            except Exception as exc:
                items.append(
                    KotakHealthItem(
                        name=f"quote:{symbol}",
                        ok=False,
                        message=str(exc),
                    )
                )
                continue

            items.append(
                KotakHealthItem(
                    name=f"quote:{symbol}",
                    ok=True,
                    message=f"Fetched latest Kotak quote at {context.snapshot.last_price}.",
                )
            )
        return items


def _has_kotak_error(response) -> bool:
    if not isinstance(response, dict):
        return False
    return any(key in response for key in ["Error", "error", "Error Message"])


def _short_response(response) -> str:
    return str(response)[:500]


def _normalize_mobile_number(mobile_number: str | None) -> str | None:
    if not mobile_number:
        return mobile_number
    normalized = mobile_number.strip().replace(" ", "").replace("-", "")
    if len(normalized) == 10 and normalized.isdigit():
        return "+91" + normalized
    if len(normalized) == 12 and normalized.startswith("91") and normalized.isdigit():
        return "+" + normalized
    return normalized


def _summarize_scrip_search(response: Any) -> str:
    if not isinstance(response, list):
        if isinstance(response, dict) and response.get("message"):
            return str(response["message"])
        return _short_response(response)
    if not response:
        return "No matching Kotak scrips found."

    matches = []
    for item in response[:10]:
        if not isinstance(item, dict):
            matches.append(str(item))
            continue
        display_symbol = (
            item.get("pTrdSymbol")
            or item.get("display_symbol")
            or item.get("symbol")
            or "unknown"
        )
        token = (
            item.get("pSymbol")
            or item.get("exchange_token")
            or item.get("instrument_token")
            or "unknown"
        )
        matches.append(f"{display_symbol}={token}")
    return f"Found {len(response)} match(es): " + ", ".join(matches)
