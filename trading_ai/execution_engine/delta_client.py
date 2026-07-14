from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import time
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from trading_ai.config import live_trading_enabled
from trading_ai.execution_engine.testnet_validation import record_testnet_lifecycle


Transport = Callable[[str, str, dict[str, str], str], dict[str, Any]]


class DeltaApiError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, payload: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.payload = payload or {}


@dataclass(frozen=True)
class DeltaClientConfig:
    api_key: str
    api_secret: str
    base_url: str
    environment: str = "testnet"


class DeltaRestClient:
    def __init__(
        self,
        config: DeltaClientConfig,
        *,
        transport: Transport | None = None,
        clock: Callable[[], float] = time.time,
        testnet_validation=None,
    ) -> None:
        if config.environment not in {"testnet", "production"}:
            raise ValueError("Delta environment must be testnet or production.")
        if config.environment == "production" and not live_trading_enabled():
            raise ValueError("Production Delta client requires LIVE_TRADING_ENABLED=true.")
        if not config.api_key or not config.api_secret:
            raise ValueError("Delta API credentials are required.")
        if not config.base_url.startswith("https://"):
            raise ValueError("Delta REST base URL must use HTTPS.")
        self.config = config
        self.transport = transport or urllib_json_transport
        self.clock = clock
        self.testnet_validation = testnet_validation

    def request(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        method = method.upper()
        query_string = urlencode(sorted((query or {}).items()))
        request_path = path + (f"?{query_string}" if query_string else "")
        body = json.dumps(payload or {}, separators=(",", ":"), sort_keys=True) if payload is not None else ""
        timestamp = str(int(self.clock()))
        signature = self.sign(method, timestamp, request_path, body)
        headers = {
            "api-key": self.config.api_key,
            "timestamp": timestamp,
            "signature": signature,
            "Content-Type": "application/json",
            "User-Agent": "trading-agent-strategy-builder/1",
        }
        response = self.transport(method, self.config.base_url.rstrip("/") + request_path, headers, body)
        if not isinstance(response, dict):
            raise RuntimeError("Delta transport returned a non-object response.")
        if response.get("success") is False:
            error = response.get("error") or response.get("message") or "Delta request failed"
            raise DeltaApiError(str(error), payload=response)
        return response

    def sign(self, method: str, timestamp: str, request_path: str, body: str) -> str:
        message = method + timestamp + request_path + body
        return hmac.new(self.config.api_secret.encode(), message.encode(), hashlib.sha256).hexdigest()

    def place_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", "/v2/orders", payload=payload)

    def cancel_order(self, order_id: str, product_id: int) -> dict[str, Any]:
        return self.request("DELETE", "/v2/orders", payload={"id": order_id, "product_id": product_id})

    def place_bracket_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        response = self.request("POST", "/v2/orders/bracket", payload=payload)
        if self.config.environment == "testnet":
            record_testnet_lifecycle(
                self.testnet_validation,
                "bracket_order",
                passed=True,
                evidence={"endpoint": "/v2/orders/bracket", "product_id": payload.get("product_id")},
            )
        return response

    def get_order(self, order_id: str) -> dict[str, Any]:
        return self.request("GET", f"/v2/orders/{order_id}")

    def get_open_orders(self) -> dict[str, Any]:
        """Return every exchange order that can still change account exposure."""
        return self.request("GET", "/v2/orders", query={"states": "open,pending"})

    def get_positions(self) -> dict[str, Any]:
        return self.request("GET", "/v2/positions/margined")

    def get_products(self) -> dict[str, Any]:
        return self.request("GET", "/v2/products")


def urllib_json_transport(method: str, url: str, headers: dict[str, str], body: str) -> dict[str, Any]:
    request = Request(
        url,
        data=body.encode("utf-8") if body else None,
        headers=headers,
        method=method,
    )
    try:
        with urlopen(request, timeout=10.0) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {"raw": raw[:500]}
        raise DeltaApiError(
            f"Delta API HTTP {exc.code}: {payload.get('error') or payload.get('message') or 'request failed'}",
            status=exc.code,
            payload=payload,
        ) from exc
    except URLError as exc:
        raise DeltaApiError(f"Delta API network failure: {exc.reason}") from exc
