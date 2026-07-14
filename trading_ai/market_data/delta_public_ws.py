from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


DELTA_INDIA_PUBLIC_WS_URL = "wss://public-socket.india.delta.exchange"


@dataclass(frozen=True)
class DeltaPublicWebSocketConfig:
    url: str = DELTA_INDIA_PUBLIC_WS_URL

    def subscribe_payload(
        self,
        channels: Iterable[str],
        symbols: Iterable[str],
        *,
        symbolless_channels: Iterable[str] = (),
    ) -> dict:
        channel_rows = []
        normalized_symbols = sorted({_normalize(row) for row in symbols})
        if not normalized_symbols:
            raise ValueError("Delta public websocket subscription requires at least one symbol.")
        for channel in channels:
            channel_name = str(channel or "").strip()
            if not channel_name:
                continue
            channel_rows.append({"name": channel_name, "symbols": normalized_symbols})
        for channel in symbolless_channels:
            channel_name = str(channel or "").strip()
            if channel_name:
                channel_rows.append({"name": channel_name})
        if not channel_rows:
            raise ValueError("Delta public websocket subscription requires at least one channel.")
        return {"type": "subscribe", "payload": {"channels": channel_rows}}


def _normalize(symbol: str) -> str:
    normalized = str(symbol or "").strip().upper()
    if not normalized:
        raise ValueError("Delta public websocket symbol is required.")
    return normalized
