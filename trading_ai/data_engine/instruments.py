from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
import gzip
from pathlib import Path
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class ZerodhaInstrument:
    instrument_token: str
    exchange_token: str
    tradingsymbol: str
    name: str
    last_price: float
    expiry: date | None
    strike: float
    tick_size: float
    lot_size: int
    instrument_type: str
    segment: str
    exchange: str

    @property
    def instrument_key(self) -> str:
        return f"{self.exchange}:{self.tradingsymbol}"


class ZerodhaInstrumentResolver:
    def __init__(self, instruments: list[ZerodhaInstrument]) -> None:
        self.instruments = instruments

    @classmethod
    def from_csv_file(cls, file_path: str | Path) -> ZerodhaInstrumentResolver:
        path = Path(file_path)
        with path.open("r", encoding="utf-8", newline="") as instrument_file:
            return cls.from_csv_rows(csv.DictReader(instrument_file))

    @classmethod
    def from_csv_rows(cls, rows) -> ZerodhaInstrumentResolver:
        return cls([_row_to_instrument(row) for row in rows])

    def resolve(self, symbol: str) -> str:
        if ":" in symbol:
            return symbol

        matches = [
            instrument
            for instrument in self.instruments
            if instrument.tradingsymbol == symbol or instrument.name == symbol
        ]
        if not matches:
            raise ValueError(f"No Zerodha instrument found for symbol: {symbol}")

        return self._prefer_cash_or_index(matches).instrument_key

    def resolve_equity(self, symbol: str, exchange: str = "NSE") -> str:
        instrument = self._find_one(
            tradingsymbol=symbol,
            exchange=exchange,
            instrument_type="EQ",
        )
        return instrument.instrument_key

    def resolve_future(self, underlying: str, expiry: str | None = None) -> str:
        candidates = self._derivative_candidates(underlying, "FUT", expiry)
        return self._nearest_expiry(candidates).instrument_key

    def resolve_option(
        self,
        underlying: str,
        strike: float,
        option_type: str,
        expiry: str | None = None,
    ) -> str:
        candidates = [
            instrument
            for instrument in self._derivative_candidates(underlying, option_type.upper(), expiry)
            if instrument.strike == float(strike)
        ]
        if not candidates:
            raise ValueError(
                f"No Zerodha {underlying} {strike:g} {option_type.upper()} option found."
            )

        return self._nearest_expiry(candidates).instrument_key

    def resolve_nearest_option(
        self,
        underlying: str,
        strike: float,
        option_type: str,
        expiry: str | None = None,
        max_strike_distance: float | None = None,
    ) -> str:
        instrument = self.nearest_option(
            underlying=underlying,
            strike=strike,
            option_type=option_type,
            expiry=expiry,
            max_strike_distance=max_strike_distance,
        )
        return instrument.instrument_key

    def nearest_option(
        self,
        underlying: str,
        strike: float,
        option_type: str,
        expiry: str | None = None,
        max_strike_distance: float | None = None,
    ) -> ZerodhaInstrument:
        candidates = self._derivative_candidates(underlying, option_type.upper(), expiry)
        nearest = sorted(
            candidates,
            key=lambda instrument: (
                abs(instrument.strike - float(strike)),
                instrument.expiry or date.max,
                instrument.strike,
                instrument.tradingsymbol,
            ),
        )[0]
        distance = abs(nearest.strike - float(strike))
        if max_strike_distance is not None and distance > max_strike_distance:
            raise ValueError(
                f"No Zerodha {underlying} {strike:g} {option_type.upper()} option "
                f"found within {max_strike_distance:g} strike points."
            )
        return nearest

    def option_chain_slice(
        self,
        underlying: str,
        spot_price: float,
        strikes_each_side: int = 2,
        expiry: str | None = None,
    ) -> list[ZerodhaInstrument]:
        options = self._option_candidates(underlying, expiry)
        nearest_expiry = self._nearest_expiry(options).expiry
        same_expiry = [
            instrument
            for instrument in options
            if instrument.expiry == nearest_expiry
        ]
        strikes = sorted({instrument.strike for instrument in same_expiry})
        lower_strikes = [
            strike
            for strike in sorted(strikes, reverse=True)
            if strike <= float(spot_price)
        ][:strikes_each_side]
        upper_strikes = [
            strike
            for strike in strikes
            if strike > float(spot_price)
        ][:strikes_each_side]
        selected_strikes = set(lower_strikes + upper_strikes)
        return sorted(
            [
                instrument
                for instrument in same_expiry
                if instrument.strike in selected_strikes
                and instrument.instrument_type in {"CE", "PE"}
            ],
            key=lambda instrument: (
                instrument.strike,
                0 if instrument.instrument_type == "CE" else 1,
                instrument.tradingsymbol,
            ),
        )

    def _find_one(
        self,
        *,
        tradingsymbol: str,
        exchange: str,
        instrument_type: str,
    ) -> ZerodhaInstrument:
        matches = [
            instrument
            for instrument in self.instruments
            if instrument.tradingsymbol == tradingsymbol
            and instrument.exchange == exchange
            and instrument.instrument_type == instrument_type
        ]
        if not matches:
            raise ValueError(f"No Zerodha instrument found for {exchange}:{tradingsymbol}.")
        return matches[0]

    def _derivative_candidates(
        self,
        underlying: str,
        instrument_type: str,
        expiry: str | None,
    ) -> list[ZerodhaInstrument]:
        expected_expiry = _parse_date(expiry) if expiry else None
        candidates = [
            instrument
            for instrument in self.instruments
            if instrument.name == underlying
            and instrument.instrument_type == instrument_type
            and instrument.segment.startswith("NFO")
            and (expected_expiry is None or instrument.expiry == expected_expiry)
        ]
        if not candidates:
            suffix = f" expiring {expiry}" if expiry else ""
            raise ValueError(f"No Zerodha {underlying} {instrument_type}{suffix} instrument found.")
        return candidates

    def _option_candidates(
        self,
        underlying: str,
        expiry: str | None,
    ) -> list[ZerodhaInstrument]:
        expected_expiry = _parse_date(expiry) if expiry else None
        candidates = [
            instrument
            for instrument in self.instruments
            if instrument.name == underlying
            and instrument.instrument_type in {"CE", "PE"}
            and instrument.segment.startswith("NFO")
            and (expected_expiry is None or instrument.expiry == expected_expiry)
        ]
        if not candidates:
            suffix = f" expiring {expiry}" if expiry else ""
            raise ValueError(f"No Zerodha {underlying} options{suffix} found.")
        return candidates

    def _nearest_expiry(self, candidates: list[ZerodhaInstrument]) -> ZerodhaInstrument:
        dated = [instrument for instrument in candidates if instrument.expiry is not None]
        if not dated:
            return sorted(candidates, key=lambda instrument: instrument.tradingsymbol)[0]
        return sorted(dated, key=lambda instrument: instrument.expiry)[0]

    def _prefer_cash_or_index(self, matches: list[ZerodhaInstrument]) -> ZerodhaInstrument:
        priority = {"NSE-INDICES": 0, "INDICES": 0, "NSE": 1, "BSE": 2}
        return sorted(
            matches,
            key=lambda instrument: (
                priority.get(instrument.segment, 10),
                instrument.exchange,
                instrument.tradingsymbol,
            ),
        )[0]


class ZerodhaInstrumentStore:
    def __init__(
        self,
        file_path: str | Path,
        api_key: str | None = None,
        access_token: str | None = None,
        base_url: str = "https://api.kite.trade",
    ) -> None:
        self.file_path = Path(file_path)
        self.api_key = api_key
        self.access_token = access_token
        self.base_url = base_url.rstrip("/")

    def load(self) -> ZerodhaInstrumentResolver:
        if not self.file_path.exists():
            raise FileNotFoundError(f"Zerodha instrument file does not exist: {self.file_path}")
        return ZerodhaInstrumentResolver.from_csv_file(self.file_path)

    def download(self) -> Path:
        if not self.api_key or not self.access_token:
            raise ValueError("Instrument download requires api_key/access_token or env credentials.")

        request = Request(
            f"{self.base_url}/instruments",
            headers={
                "Authorization": f"token {self.api_key}:{self.access_token}",
                "X-Kite-Version": "3",
            },
            method="GET",
        )
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(request, timeout=20) as response:
            payload = _maybe_decompress(response.read())

        _validate_instrument_csv(payload)
        self.file_path.write_bytes(payload)
        return self.file_path


def _row_to_instrument(row: dict[str, str]) -> ZerodhaInstrument:
    return ZerodhaInstrument(
        instrument_token=row.get("instrument_token", ""),
        exchange_token=row.get("exchange_token", ""),
        tradingsymbol=row.get("tradingsymbol", ""),
        name=row.get("name", ""),
        last_price=_float(row.get("last_price")),
        expiry=_parse_date(row.get("expiry")),
        strike=_float(row.get("strike")),
        tick_size=_float(row.get("tick_size")),
        lot_size=_int(row.get("lot_size")),
        instrument_type=row.get("instrument_type", ""),
        segment=row.get("segment", ""),
        exchange=row.get("exchange", ""),
    )


def _maybe_decompress(payload: bytes) -> bytes:
    if payload.startswith(b"\x1f\x8b"):
        return gzip.decompress(payload)
    return payload


def _validate_instrument_csv(payload: bytes) -> None:
    header = payload.splitlines()[0].decode("utf-8", errors="replace")
    expected = {
        "instrument_token",
        "exchange_token",
        "tradingsymbol",
        "instrument_type",
        "segment",
        "exchange",
    }
    actual = {column.strip() for column in header.split(",")}
    missing = expected - actual
    if missing:
        raise ValueError(
            "Downloaded Zerodha instrument file is missing columns: "
            + ", ".join(sorted(missing))
        )


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    return date.fromisoformat(value)


def _float(value: str | None) -> float:
    if value in (None, ""):
        return 0.0
    return float(value)


def _int(value: str | None) -> int:
    if value in (None, ""):
        return 0
    return int(value)
