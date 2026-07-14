from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path

from trading_ai.config import MarketDataConfig
from trading_ai.data_engine.instruments import ZerodhaInstrumentResolver, ZerodhaInstrumentStore
from trading_ai.data_engine.providers import ZerodhaMarketDataProvider
from trading_ai.watchlist import parse_watchlist


PASS = "PASS"
FAIL = "FAIL"
SKIP = "SKIP"


@dataclass(frozen=True)
class HealthCheckItem:
    name: str
    status: str
    message: str
    details: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "status": self.status,
            "message": self.message,
            "details": self.details,
        }


@dataclass(frozen=True)
class ZerodhaHealthReport:
    items: list[HealthCheckItem]

    @property
    def ok(self) -> bool:
        return not any(item.status == FAIL for item in self.items)

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "items": [item.to_dict() for item in self.items],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, sort_keys=True)

    def to_text(self) -> str:
        lines = [
            "Zerodha Kite Health Check",
            f"Overall: {'PASS' if self.ok else 'FAIL'}",
            "",
        ]
        for item in self.items:
            lines.append(f"[{item.status}] {item.name}: {item.message}")
            for key, value in item.details.items():
                lines.append(f"  - {key}: {value}")
        return "\n".join(lines)


class ZerodhaHealthChecker:
    def __init__(
        self,
        config: MarketDataConfig,
        symbols: list[str],
        refresh_instruments: bool = False,
    ) -> None:
        self.config = config
        self.symbols = symbols
        self.refresh_instruments = refresh_instruments

    @classmethod
    def from_symbol_text(
        cls,
        config: MarketDataConfig,
        symbols: str,
        refresh_instruments: bool = False,
    ) -> ZerodhaHealthChecker:
        return cls(
            config=config,
            symbols=parse_watchlist(symbols),
            refresh_instruments=refresh_instruments,
        )

    def run(self) -> ZerodhaHealthReport:
        items: list[HealthCheckItem] = []
        api_key = self.config.resolved_api_key()
        access_token = self.config.resolved_access_token()
        has_credentials = bool(api_key and access_token)

        items.append(self._check_credentials(api_key, access_token))

        store = ZerodhaInstrumentStore(
            file_path=self.config.instrument_file or "data/zerodha_instruments.csv",
            api_key=api_key,
            access_token=access_token,
            base_url=self.config.base_url,
        )

        if self.refresh_instruments:
            items.append(self._refresh_instruments(store, has_credentials))
        else:
            items.append(self._check_instrument_file(store.file_path))

        resolver = self._load_resolver(store, items)
        if resolver is not None:
            items.extend(self._resolve_symbols(resolver))
        else:
            items.append(
                HealthCheckItem(
                    name="symbol_resolution",
                    status=SKIP,
                    message="Skipped because the instrument resolver could not be loaded.",
                )
            )

        if has_credentials:
            items.extend(self._fetch_quotes())
        else:
            items.append(
                HealthCheckItem(
                    name="quote_fetch",
                    status=SKIP,
                    message="Skipped because Kite credentials are missing.",
                )
            )

        return ZerodhaHealthReport(items)

    def _check_credentials(
        self,
        api_key: str | None,
        access_token: str | None,
    ) -> HealthCheckItem:
        missing = []
        if not api_key:
            missing.append("KITE_API_KEY")
        if not access_token:
            missing.append("KITE_ACCESS_TOKEN")

        if missing:
            return HealthCheckItem(
                name="credentials",
                status=FAIL,
                message="Missing Kite credential values.",
                details={"missing": ", ".join(missing)},
            )

        return HealthCheckItem(
            name="credentials",
            status=PASS,
            message="Kite credential values are present.",
            details={
                "api_key": _masked(api_key),
                "access_token": _masked(access_token),
            },
        )

    def _refresh_instruments(
        self,
        store: ZerodhaInstrumentStore,
        has_credentials: bool,
    ) -> HealthCheckItem:
        if not has_credentials:
            return HealthCheckItem(
                name="instrument_refresh",
                status=SKIP,
                message="Skipped because instrument refresh requires Kite credentials.",
            )

        try:
            output = store.download()
        except Exception as exc:  # pragma: no cover - exact broker errors vary.
            return HealthCheckItem(
                name="instrument_refresh",
                status=FAIL,
                message=str(exc),
            )

        return HealthCheckItem(
            name="instrument_refresh",
            status=PASS,
            message="Downloaded and validated Zerodha instrument master.",
            details={"file": str(output)},
        )

    def _check_instrument_file(self, file_path: Path) -> HealthCheckItem:
        if file_path.exists():
            return HealthCheckItem(
                name="instrument_file",
                status=PASS,
                message="Instrument file exists.",
                details={"file": str(file_path)},
            )

        return HealthCheckItem(
            name="instrument_file",
            status=FAIL,
            message="Instrument file is missing. Run with --refresh-instruments.",
            details={"file": str(file_path)},
        )

    def _load_resolver(
        self,
        store: ZerodhaInstrumentStore,
        items: list[HealthCheckItem],
    ) -> ZerodhaInstrumentResolver | None:
        try:
            resolver = store.load()
        except Exception as exc:
            items.append(
                HealthCheckItem(
                    name="instrument_load",
                    status=FAIL,
                    message=str(exc),
                )
            )
            return None

        items.append(
            HealthCheckItem(
                name="instrument_load",
                status=PASS,
                message="Loaded Zerodha instrument master.",
                details={"instrument_count": len(resolver.instruments)},
            )
        )
        return resolver

    def _resolve_symbols(self, resolver: ZerodhaInstrumentResolver) -> list[HealthCheckItem]:
        items = []
        for symbol in self.symbols:
            try:
                instrument_key = resolver.resolve(symbol)
            except Exception as exc:
                items.append(
                    HealthCheckItem(
                        name=f"resolve:{symbol}",
                        status=FAIL,
                        message=str(exc),
                    )
                )
                continue

            items.append(
                HealthCheckItem(
                    name=f"resolve:{symbol}",
                    status=PASS,
                    message="Resolved symbol to Kite instrument key.",
                    details={"instrument_key": instrument_key},
                )
            )
        return items

    def _fetch_quotes(self) -> list[HealthCheckItem]:
        try:
            provider = ZerodhaMarketDataProvider(self.config)
        except Exception as exc:
            return [
                HealthCheckItem(
                    name="quote_provider",
                    status=FAIL,
                    message=str(exc),
                )
            ]

        items = []
        for symbol in self.symbols:
            try:
                context = provider.get_latest_context(symbol)
            except Exception as exc:
                items.append(
                    HealthCheckItem(
                        name=f"quote:{symbol}",
                        status=FAIL,
                        message=str(exc),
                    )
                )
                continue

            snapshot = context.snapshot
            details = {
                "last_price": snapshot.last_price,
                "timestamp": snapshot.timestamp.isoformat(),
                "volume": snapshot.volume,
                "vwap": snapshot.vwap,
            }
            if context.option_chain is not None:
                details.update(
                    {
                        "option_chain_expiry": context.option_chain.expiry,
                        "option_chain_pcr": context.option_chain.pcr,
                        "call_strikes": ",".join(
                            f"{strike:g}" for strike in sorted(context.option_chain.call_oi)
                        ),
                        "put_strikes": ",".join(
                            f"{strike:g}" for strike in sorted(context.option_chain.put_oi)
                        ),
                    }
                )
            items.append(
                HealthCheckItem(
                    name=f"quote:{symbol}",
                    status=PASS,
                    message="Fetched latest Kite quote.",
                    details=details,
                )
            )
        return items


def _masked(value: str | None) -> str:
    if not value:
        return ""
    if len(value) <= 4:
        return "*" * len(value)
    return f"{value[:2]}***{value[-2:]}"
