from __future__ import annotations

from datetime import datetime, timedelta
import json
from threading import Event, Lock, Thread
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class BybitDerivativesContext:
    WEBSOCKET_URL = "wss://stream.bybit.com/v5/public/linear"
    REST_URL = "https://api.bybit.com/v5/market/account-ratio"
    SYMBOL_MAP = {"BTCUSD": "BTCUSDT", "ETHUSD": "ETHUSDT"}

    def __init__(
        self,
        *,
        websocket_factory: Callable[..., Any] | None = None,
        ratio_fetcher: Callable[[str], dict] | None = None,
        liquidation_window_seconds: int = 300,
        ratio_cache_seconds: int = 300,
        reconnect_delay_seconds: float = 2.0,
    ) -> None:
        self.websocket_factory = websocket_factory or self._default_websocket_factory
        self.ratio_fetcher = ratio_fetcher or self._fetch_ratio
        self.liquidation_window = timedelta(seconds=liquidation_window_seconds)
        self.ratio_cache = timedelta(seconds=ratio_cache_seconds)
        self.reconnect_delay_seconds = reconnect_delay_seconds
        self._liquidations: dict[str, list[dict[str, Any]]] = {}
        self._ratios: dict[str, dict[str, Any]] = {}
        self._socket: Any | None = None
        self._stopped = Event()
        self._lock = Lock()
        self.socket_open = False
        self.last_error: str | None = None

    def start(self) -> None:
        self._stopped.clear()
        Thread(target=self._run_forever, daemon=True).start()

    def close(self) -> None:
        self._stopped.set()
        if self._socket is not None:
            self._socket.close()

    def on_open(self, socket) -> None:
        socket.send(json.dumps(self.subscription_payload()))
        with self._lock:
            self.socket_open = True
            self.last_error = None

    def on_message(self, socket, raw_message: str) -> None:
        message = json.loads(raw_message)
        topic = str(message.get("topic") or "")
        if not topic.startswith("allLiquidation."):
            return
        now = datetime.now()
        with self._lock:
            for item in message.get("data", []):
                bybit_symbol = str(item.get("s") or "")
                delta_symbol = _delta_symbol(bybit_symbol)
                if delta_symbol is None:
                    continue
                rows = self._liquidations.setdefault(delta_symbol, [])
                rows.append(
                    {
                        "timestamp": now,
                        "position_side": str(item.get("S") or ""),
                        "quantity": _float(item.get("v")),
                        "price": _float(item.get("p")),
                    }
                )
                self._trim(rows, now)

    def on_error(self, socket, error) -> None:
        with self._lock:
            self.last_error = str(error)

    def on_close(self, socket, status_code, message) -> None:
        with self._lock:
            self.socket_open = False

    def subscription_payload(self) -> dict[str, Any]:
        return {
            "op": "subscribe",
            "args": [
                f"allLiquidation.{symbol}"
                for symbol in self.SYMBOL_MAP.values()
            ],
        }

    def snapshot(self, delta_symbol: str) -> dict[str, Any]:
        self._refresh_ratio(delta_symbol)
        now = datetime.now()
        with self._lock:
            rows = self._liquidations.setdefault(delta_symbol, [])
            self._trim(rows, now)
            ratio = dict(self._ratios.get(delta_symbol, {}))
            long_rows = [row for row in rows if row["position_side"] == "Buy"]
            short_rows = [row for row in rows if row["position_side"] == "Sell"]
            return ratio | {
                "source": "bybit_public_derivatives",
                "liquidation_window_seconds": int(self.liquidation_window.total_seconds()),
                "long_liquidation_count": len(long_rows),
                "short_liquidation_count": len(short_rows),
                "long_liquidation_notional": round(
                    sum(row["quantity"] * row["price"] for row in long_rows),
                    6,
                ),
                "short_liquidation_notional": round(
                    sum(row["quantity"] * row["price"] for row in short_rows),
                    6,
                ),
                "liquidation_socket_open": self.socket_open,
                "last_error": self.last_error,
            }

    def _refresh_ratio(self, delta_symbol: str) -> None:
        now = datetime.now()
        with self._lock:
            existing = self._ratios.get(delta_symbol)
            if existing and now - existing["fetched_at"] < self.ratio_cache:
                return
        try:
            payload = self.ratio_fetcher(self.SYMBOL_MAP[delta_symbol])
            rows = payload.get("result", {}).get("list", [])
            latest = rows[0] if rows else {}
            ratio = {
                "long_account_ratio": _float(latest.get("buyRatio")),
                "short_account_ratio": _float(latest.get("sellRatio")),
                "ratio_timestamp": latest.get("timestamp"),
                "fetched_at": now,
            }
            with self._lock:
                self._ratios[delta_symbol] = ratio
        except Exception as exc:
            with self._lock:
                self.last_error = str(exc)

    def _fetch_ratio(self, bybit_symbol: str) -> dict:
        query = urlencode(
            {
                "category": "linear",
                "symbol": bybit_symbol,
                "period": "5min",
                "limit": 1,
            }
        )
        request = Request(
            f"{self.REST_URL}?{query}",
            headers={"Accept": "application/json", "User-Agent": "trading-agent/0.1"},
        )
        with urlopen(request, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))

    def _run_forever(self) -> None:
        while not self._stopped.is_set():
            try:
                socket = self.websocket_factory(
                    self.WEBSOCKET_URL,
                    on_open=self.on_open,
                    on_message=self.on_message,
                    on_error=self.on_error,
                    on_close=self.on_close,
                )
                self._socket = socket
                socket.run_forever()
            except Exception as exc:
                self.on_error(None, exc)
            finally:
                with self._lock:
                    self.socket_open = False
            if self._stopped.wait(self.reconnect_delay_seconds):
                return

    def _trim(self, rows: list[dict[str, Any]], now: datetime) -> None:
        cutoff = now - self.liquidation_window
        rows[:] = [row for row in rows if row["timestamp"] >= cutoff]

    @staticmethod
    def _default_websocket_factory(*args, **kwargs):
        import websocket

        return websocket.WebSocketApp(*args, **kwargs)


def _delta_symbol(bybit_symbol: str) -> str | None:
    return next(
        (
            delta
            for delta, bybit in BybitDerivativesContext.SYMBOL_MAP.items()
            if bybit == bybit_symbol
        ),
        None,
    )


def _float(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
