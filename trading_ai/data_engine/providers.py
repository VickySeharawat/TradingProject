from __future__ import annotations

from abc import ABC, abstractmethod
import csv
from dataclasses import replace
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.config import MarketDataConfig, MarketDataProviderName
from trading_ai.data_engine.instruments import ZerodhaInstrumentResolver, ZerodhaInstrumentStore
from trading_ai.models import MarketContext, MarketSnapshot, OptionChainSnapshot


class MarketDataProvider(ABC):
    @abstractmethod
    def get_latest_context(self, symbol: str) -> MarketContext:
        """Return the latest market context for the requested symbol."""


class MockMarketDataProvider(MarketDataProvider):
    def get_latest_context(self, symbol: str = "BANKNIFTY") -> MarketContext:
        snapshot = MarketSnapshot(
            symbol=symbol,
            timestamp=datetime.now(),
            last_price=55620.0,
            open=55400.0,
            high=55740.0,
            low=55320.0,
            close=55620.0,
            volume=2450000,
            vwap=55510.0,
            oi=0,
            iv=18.5,
            india_vix=13.2,
            regime_hint="range_bound",
        )
        option_chain = OptionChainSnapshot(
            underlying=symbol,
            expiry="weekly",
            spot_price=55620.0,
            pcr=1.18,
            max_pain=55600.0,
            call_oi={56000.0: 890000, 56200.0: 610000},
            put_oi={55200.0: 760000, 55000.0: 680000},
            call_iv={56000.0: 18.7, 56200.0: 19.1},
            put_iv={55200.0: 18.2, 55000.0: 18.9},
            call_volume={56000.0: 120000, 56200.0: 95000},
            put_volume={55200.0: 104000, 55000.0: 88000},
            call_ltp={56000.0: 110.0, 56200.0: 72.0},
            put_ltp={55200.0: 125.0, 55000.0: 86.0},
        )
        return MarketContext(snapshot=snapshot, option_chain=option_chain)


class ReplayMarketDataProvider(MarketDataProvider):
    def __init__(self, replay_file: str | None) -> None:
        if not replay_file:
            raise ValueError("Replay provider requires a replay_file path.")

        self.replay_file = Path(replay_file)
        if not self.replay_file.exists():
            raise FileNotFoundError(f"Replay file does not exist: {self.replay_file}")

    def get_latest_context(self, symbol: str) -> MarketContext:
        rows = self._read_rows(symbol)
        if not rows:
            option_context = self._read_option_context(symbol)
            if option_context is not None:
                return option_context
            raise ValueError(f"No replay rows found for symbol: {symbol}")

        return self._row_to_context(rows[-1])

    def _read_rows(self, symbol: str) -> list[dict[str, str]]:
        with self.replay_file.open("r", encoding="utf-8", newline="") as replay_file:
            reader = csv.DictReader(replay_file)
            return [row for row in reader if row.get("symbol") == symbol]

    def _row_to_context(self, row: dict[str, str]) -> MarketContext:
        snapshot = MarketSnapshot(
            symbol=self._required(row, "symbol"),
            timestamp=self._parse_datetime(row.get("timestamp")),
            last_price=self._float(row, "last_price"),
            open=self._float(row, "open"),
            high=self._float(row, "high"),
            low=self._float(row, "low"),
            close=self._float(row, "close"),
            volume=self._int(row, "volume"),
            vwap=self._float(row, "vwap"),
            oi=self._int(row, "oi", default=0),
            iv=self._float(row, "iv", default=0.0),
            india_vix=self._float(row, "india_vix", default=0.0),
            regime_hint=row.get("regime_hint") or "unknown",
        )

        option_chain = None
        if row.get("pcr"):
            option_chain = OptionChainSnapshot(
                underlying=snapshot.symbol,
                expiry=row.get("expiry") or "unknown",
                spot_price=self._float(row, "spot_price", default=snapshot.last_price),
                pcr=self._float(row, "pcr"),
                max_pain=self._float(row, "max_pain", default=snapshot.last_price),
                call_oi=self._parse_float_int_map(row.get("call_oi")),
                put_oi=self._parse_float_int_map(row.get("put_oi")),
                call_iv=self._parse_float_float_map(row.get("call_iv")),
                put_iv=self._parse_float_float_map(row.get("put_iv")),
                call_volume=self._parse_float_int_map(row.get("call_volume")),
                put_volume=self._parse_float_int_map(row.get("put_volume")),
                call_ltp=self._parse_float_float_map(row.get("call_ltp")),
                put_ltp=self._parse_float_float_map(row.get("put_ltp")),
            )

        return MarketContext(snapshot=snapshot, option_chain=option_chain)

    def _read_all_rows(self) -> list[dict[str, str]]:
        with self.replay_file.open("r", encoding="utf-8", newline="") as replay_file:
            return list(csv.DictReader(replay_file))

    def _read_option_context(self, symbol: str) -> MarketContext | None:
        details = _parse_option_symbol(symbol)
        if details is None:
            return None

        rows = self._read_all_rows()
        underlying_symbol = self._infer_underlying_symbol(symbol, rows)
        if underlying_symbol is None:
            return None

        underlying_rows = [row for row in rows if row.get("symbol") == underlying_symbol]
        if not underlying_rows:
            return None

        underlying_context = self._row_to_context(underlying_rows[-1])
        option_chain = underlying_context.option_chain
        if option_chain is None:
            return None

        strike, option_type = details
        if option_type == "CE":
            last_price = option_chain.call_ltp.get(strike)
            oi = option_chain.call_oi.get(strike, 0)
            volume = option_chain.call_volume.get(strike, 0)
            iv = option_chain.call_iv.get(strike, 0.0)
        else:
            last_price = option_chain.put_ltp.get(strike)
            oi = option_chain.put_oi.get(strike, 0)
            volume = option_chain.put_volume.get(strike, 0)
            iv = option_chain.put_iv.get(strike, 0.0)

        if last_price is None:
            return None

        return MarketContext(
            snapshot=MarketSnapshot(
                symbol=symbol,
                timestamp=underlying_context.snapshot.timestamp,
                last_price=float(last_price),
                open=float(last_price),
                high=float(last_price),
                low=float(last_price),
                close=float(last_price),
                volume=int(volume),
                vwap=float(last_price),
                oi=int(oi),
                iv=float(iv),
                india_vix=underlying_context.snapshot.india_vix,
                regime_hint="replay_option_premium",
            ),
            option_chain=None,
        )

    def _infer_underlying_symbol(
        self,
        option_symbol: str,
        rows: list[dict[str, str]],
    ) -> str | None:
        row_symbols = sorted(
            {row.get("symbol", "") for row in rows if row.get("symbol")},
            key=len,
            reverse=True,
        )
        return next(
            (
                row_symbol
                for row_symbol in row_symbols
                if row_symbol in option_symbol
            ),
            None,
        )

    def _required(self, row: dict[str, str], key: str) -> str:
        value = row.get(key)
        if value is None or value == "":
            raise ValueError(f"Replay row is missing required field: {key}")
        return value

    def _float(self, row: dict[str, str], key: str, default: float | None = None) -> float:
        value = row.get(key)
        if value is None or value == "":
            if default is not None:
                return default
            raise ValueError(f"Replay row is missing required numeric field: {key}")
        return float(value)

    def _int(self, row: dict[str, str], key: str, default: int | None = None) -> int:
        value = row.get(key)
        if value is None or value == "":
            if default is not None:
                return default
            raise ValueError(f"Replay row is missing required integer field: {key}")
        return int(value)

    def _parse_datetime(self, value: str | None) -> datetime:
        if not value:
            raise ValueError("Replay row is missing required field: timestamp")
        return datetime.fromisoformat(value)

    def _parse_float_int_map(self, value: str | None) -> dict[float, int]:
        return {key: int(item) for key, item in self._parse_map(value).items()}

    def _parse_float_float_map(self, value: str | None) -> dict[float, float]:
        return {key: float(item) for key, item in self._parse_map(value).items()}

    def _parse_map(self, value: str | None) -> dict[float, str]:
        if not value:
            return {}

        parsed = {}
        for pair in value.split("|"):
            if not pair:
                continue
            key, item = pair.split(":", maxsplit=1)
            parsed[float(key)] = item
        return parsed


class ZerodhaMarketDataProvider(MarketDataProvider):
    def __init__(self, config: MarketDataConfig) -> None:
        self.api_key = config.resolved_api_key()
        self.access_token = config.resolved_access_token()
        self.base_url = config.base_url.rstrip("/")
        self.instrument_map = config.instrument_map
        self.option_chain_enabled = config.zerodha_option_chain_enabled
        self.option_chain_strikes_each_side = config.zerodha_option_chain_strikes_each_side
        self.instrument_resolver = self._build_resolver(config)

        missing = []
        if not self.api_key:
            missing.append("api_key or KITE_API_KEY")
        if not self.access_token:
            missing.append("access_token or KITE_ACCESS_TOKEN")
        if missing:
            raise ValueError(
                "Zerodha provider requires "
                + ", ".join(missing)
                + ". Paper execution remains enabled, but live market data needs Kite credentials."
            )

    def get_latest_context(self, symbol: str) -> MarketContext:
        instrument_key = self._instrument_key(symbol)
        quote = self._fetch_quote(instrument_key)
        ohlc = quote.get("ohlc", {})
        last_price = float(quote["last_price"])

        snapshot = MarketSnapshot(
            symbol=symbol,
            timestamp=self._parse_timestamp(quote.get("timestamp")),
            last_price=last_price,
            open=float(ohlc.get("open", last_price)),
            high=float(ohlc.get("high", last_price)),
            low=float(ohlc.get("low", last_price)),
            close=float(ohlc.get("close", last_price)),
            volume=int(quote.get("volume") or 0),
            vwap=float(quote.get("average_price") or last_price),
            oi=int(quote.get("oi") or 0),
            iv=0.0,
            india_vix=0.0,
            regime_hint="live_zerodha",
        )
        option_chain = self._build_option_chain(symbol, snapshot)
        return MarketContext(snapshot=snapshot, option_chain=option_chain)

    def _instrument_key(self, symbol: str) -> str:
        if ":" in symbol:
            return symbol
        if self.instrument_resolver is not None:
            return self.instrument_resolver.resolve(symbol)
        return self.instrument_map.get(symbol, f"NSE:{symbol}")

    def _build_resolver(self, config: MarketDataConfig) -> ZerodhaInstrumentResolver | None:
        if not config.instrument_file:
            return None

        path = Path(config.instrument_file)
        if not path.exists():
            return None

        return ZerodhaInstrumentStore(path).load()

    def _fetch_quote(self, instrument_key: str) -> dict:
        return self._fetch_quotes([instrument_key])[instrument_key]

    def _fetch_quotes(self, instrument_keys: list[str]) -> dict[str, dict]:
        if not instrument_keys:
            return {}

        url = f"{self.base_url}/quote?{urlencode([('i', key) for key in instrument_keys])}"
        request = Request(
            url,
            headers={
                "Authorization": f"token {self.api_key}:{self.access_token}",
                "X-Kite-Version": "3",
            },
            method="GET",
        )
        with urlopen(request, timeout=7) as response:
            payload = json.loads(response.read().decode("utf-8"))

        data = payload.get("data", {})
        missing = [instrument_key for instrument_key in instrument_keys if instrument_key not in data]
        if missing:
            raise ValueError(
                "Zerodha quote response did not include: " + ", ".join(missing)
            )
        return data

    def _build_option_chain(
        self,
        symbol: str,
        snapshot: MarketSnapshot,
    ) -> OptionChainSnapshot | None:
        if not self.option_chain_enabled or self.instrument_resolver is None:
            return None

        try:
            instruments = self.instrument_resolver.option_chain_slice(
                underlying=symbol,
                spot_price=snapshot.last_price,
                strikes_each_side=self.option_chain_strikes_each_side,
            )
        except ValueError:
            return None

        if not instruments:
            return None

        quotes = self._fetch_quotes([instrument.instrument_key for instrument in instruments])

        call_oi: dict[float, int] = {}
        put_oi: dict[float, int] = {}
        call_volume: dict[float, int] = {}
        put_volume: dict[float, int] = {}
        call_best_bid: dict[float, float] = {}
        put_best_bid: dict[float, float] = {}
        call_best_ask: dict[float, float] = {}
        put_best_ask: dict[float, float] = {}
        call_bid_quantity: dict[float, int] = {}
        put_bid_quantity: dict[float, int] = {}
        call_ask_quantity: dict[float, int] = {}
        put_ask_quantity: dict[float, int] = {}

        for instrument in instruments:
            quote = quotes[instrument.instrument_key]
            oi = int(quote.get("oi") or 0)
            volume = int(quote.get("volume") or 0)
            bid, ask, bid_quantity, ask_quantity = _best_depth(quote)
            if instrument.instrument_type == "CE":
                call_oi[instrument.strike] = oi
                call_volume[instrument.strike] = volume
                _store_depth(instrument.strike, bid, ask, bid_quantity, ask_quantity, call_best_bid, call_best_ask, call_bid_quantity, call_ask_quantity)
            elif instrument.instrument_type == "PE":
                put_oi[instrument.strike] = oi
                put_volume[instrument.strike] = volume
                _store_depth(instrument.strike, bid, ask, bid_quantity, ask_quantity, put_best_bid, put_best_ask, put_bid_quantity, put_ask_quantity)

        expiry = self._option_chain_expiry(instruments)
        call_oi_total = sum(call_oi.values())
        put_oi_total = sum(put_oi.values())
        pcr = round(put_oi_total / call_oi_total, 2) if call_oi_total else 0.0

        return OptionChainSnapshot(
            underlying=symbol,
            expiry=expiry,
            spot_price=snapshot.last_price,
            pcr=pcr,
            max_pain=self._calculate_max_pain(snapshot.last_price, call_oi, put_oi),
            call_oi=call_oi,
            put_oi=put_oi,
            call_iv={},
            put_iv={},
            call_volume=call_volume,
            put_volume=put_volume,
            call_ltp={
                strike: float(quotes[instrument.instrument_key].get("last_price") or 0.0)
                for instrument in instruments
                if instrument.instrument_type == "CE"
                for strike in [instrument.strike]
            },
            put_ltp={
                strike: float(quotes[instrument.instrument_key].get("last_price") or 0.0)
                for instrument in instruments
                if instrument.instrument_type == "PE"
                for strike in [instrument.strike]
            },
            call_best_bid=call_best_bid,
            put_best_bid=put_best_bid,
            call_best_ask=call_best_ask,
            put_best_ask=put_best_ask,
            call_bid_quantity=call_bid_quantity,
            put_bid_quantity=put_bid_quantity,
            call_ask_quantity=call_ask_quantity,
            put_ask_quantity=put_ask_quantity,
        )

    def _option_chain_expiry(self, instruments) -> str:
        expiries = sorted(
            {
                instrument.expiry
                for instrument in instruments
                if instrument.expiry is not None
            }
        )
        if not expiries:
            return "unknown"
        return expiries[0].isoformat()

    def _calculate_max_pain(
        self,
        spot_price: float,
        call_oi: dict[float, int],
        put_oi: dict[float, int],
    ) -> float:
        strikes = sorted(set(call_oi) | set(put_oi))
        if not strikes:
            return spot_price

        def pain_at(settlement: float) -> float:
            call_pain = sum(
                max(0.0, settlement - strike) * oi
                for strike, oi in call_oi.items()
            )
            put_pain = sum(
                max(0.0, strike - settlement) * oi
                for strike, oi in put_oi.items()
            )
            return call_pain + put_pain

        return min(strikes, key=lambda strike: (pain_at(strike), abs(strike - spot_price)))

    def _parse_timestamp(self, value: str | None) -> datetime:
        if not value:
            return datetime.now()
        return datetime.fromisoformat(value)


class KotakMarketDataProvider(MarketDataProvider):
    def __init__(self, config: MarketDataConfig) -> None:
        self.api_key = config.resolved_api_key()
        self.access_token = config.resolved_access_token()
        self.base_url = self._base_url(config).rstrip("/")
        self.instrument_map = config.resolved_instrument_map()
        self.session_service_url = config.kotak_session_service_url.rstrip("/")
        self.stream_max_age_seconds = config.kotak_stream_max_age_seconds

        missing = []
        if not self.api_key:
            missing.append("api_key, KOTAK_CONSUMER_KEY, KOTAK_TOKEN, or KOTAK_API_KEY")
        if missing:
            raise ValueError(
                "Kotak provider requires "
                + ", ".join(missing)
                + ". Paper execution remains enabled, but live market data needs Kotak credentials."
            )

    def get_latest_context(self, symbol: str) -> MarketContext:
        instrument_key = self._instrument_key(symbol)
        stream_option_key = (
            self._resolve_stream_option_key(symbol)
            if ":" not in instrument_key
            else None
        )
        if stream_option_key is not None:
            instrument_key = stream_option_key
        quote = (
            self._fetch_stream_quote(instrument_key)
            if symbol in {"NIFTY", "BANKNIFTY", "FINNIFTY"}
            or stream_option_key is not None
            else self._fetch_cash_quote(instrument_key)
        )
        payload = quote.get("data", quote)
        ohlc = payload.get("ohlc", {})
        last_price = float(
            payload.get("last_price")
            or payload.get("ltp")
            or payload.get("lastTradedPrice")
        )

        snapshot = MarketSnapshot(
            symbol=symbol,
            timestamp=self._parse_timestamp(
                payload.get("timestamp")
                or payload.get("last_trade_time")
                or payload.get("lastTradedTime")
                or payload.get("lstup_time")
            ),
            last_price=last_price,
            open=float(ohlc.get("open") or payload.get("open") or last_price),
            high=float(ohlc.get("high") or payload.get("high") or last_price),
            low=float(ohlc.get("low") or payload.get("low") or last_price),
            close=float(ohlc.get("close") or payload.get("close") or last_price),
            volume=int(
                payload.get("volume")
                or payload.get("tradedQuantity")
                or payload.get("last_volume")
                or 0
            ),
            vwap=float(
                payload.get("average_price")
                or payload.get("vwap")
                or payload.get("avg_cost")
                or last_price
            ),
            oi=int(
                payload.get("oi")
                or payload.get("openInterest")
                or payload.get("open_int")
                or 0
            ),
            iv=float(payload.get("iv") or 0.0),
            india_vix=float(payload.get("india_vix") or payload.get("indiaVix") or 0.0),
            regime_hint="live_kotak",
        )
        option_chain = (
            self._fetch_stream_option_chain(symbol, snapshot)
            if symbol in {"NIFTY", "BANKNIFTY", "FINNIFTY"}
            else None
        )
        if option_chain is not None and snapshot.volume <= 0 and option_chain.future_volume > 0:
            snapshot = replace(
                snapshot,
                volume=option_chain.future_volume,
                oi=option_chain.future_oi or snapshot.oi,
                volume_source="near_month_future",
            )
        return MarketContext(snapshot=snapshot, option_chain=option_chain)

    def _fetch_cash_quote(self, instrument_key: str) -> dict:
        if instrument_key.startswith(("nse_cm:", "bse_cm:")):
            try:
                return self._fetch_stream_quote(instrument_key)
            except ValueError:
                pass
        return self._fetch_quote(instrument_key)

    def _resolve_stream_option_key(self, symbol: str) -> str | None:
        details = _parse_option_contract_symbol(symbol)
        if details is None:
            return None
        underlying, strike, option_type = details
        request = Request(
            f"{self.session_service_url}/option-chain/{underlying}",
            method="GET",
        )
        try:
            with urlopen(request, timeout=3) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception:
            return None
        for contract in payload.get("options") or []:
            if (
                float(contract.get("strike") or 0) == strike
                and str(contract.get("option_type") or "").upper() == option_type
                and contract.get("instrument_token") is not None
            ):
                return f"nse_fo:{contract['instrument_token']}"
        return None

    def assert_ready(self, *, require_banknifty_chain: bool = False) -> dict:
        query = urlencode(
            {
                "max_age_seconds": self.stream_max_age_seconds,
                "require_banknifty_chain": str(require_banknifty_chain).lower(),
            }
        )
        request = Request(f"{self.session_service_url}/readiness?{query}", method="GET")
        try:
            with urlopen(request, timeout=3) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            raise ValueError(
                "Kotak live-readiness gate is unavailable. Start the localhost Kotak "
                "session service before running Kotak paper decisions."
            ) from exc
        if not payload.get("ready"):
            reasons = payload.get("errors") or ["Kotak stream is not ready."]
            raise ValueError("Kotak live-readiness gate blocked the paper decision: " + " ".join(reasons))
        return payload

    def _fetch_stream_quote(self, instrument_key: str) -> dict:
        request = Request(f"{self.session_service_url}/quotes", method="GET")
        try:
            with urlopen(request, timeout=3) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            raise ValueError(
                "Kotak index stream cache is unavailable. Start tools/kotak_session_service.py "
                "and authenticate it before running Kotak index workflows."
            ) from exc

        cached_quote = payload.get(instrument_key)
        if not isinstance(cached_quote, dict):
            raise ValueError(
                f"Kotak index stream cache has no quote for {instrument_key}. "
                "Subscribe the token through tools/kotak_session_ctl.py."
            )

        received_at = self._parse_timestamp(cached_quote.get("received_at"))
        age = datetime.now() - received_at
        if age > timedelta(seconds=self.stream_max_age_seconds):
            raise ValueError(
                f"Kotak index stream quote for {instrument_key} is stale "
                f"({age.total_seconds():.1f}s old)."
            )

        data = cached_quote.get("data")
        if not isinstance(data, dict):
            raise ValueError(f"Kotak index stream cache has invalid data for {instrument_key}.")
        return {**data, "timestamp": received_at.isoformat()}

    def _fetch_stream_option_chain(
        self,
        symbol: str,
        snapshot: MarketSnapshot,
    ) -> OptionChainSnapshot | None:
        request = Request(f"{self.session_service_url}/option-chain/{symbol}", method="GET")
        try:
            with urlopen(request, timeout=3) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception:
            return None

        options = payload.get("options")
        if not isinstance(options, list):
            return None

        return self._build_stream_option_chain(symbol, snapshot, payload)

    def _build_stream_option_chain(
        self,
        symbol: str,
        snapshot: MarketSnapshot,
        payload: dict,
    ) -> OptionChainSnapshot | None:
        options = payload.get("options")
        if not isinstance(options, list):
            return None

        call_oi: dict[float, int] = {}
        put_oi: dict[float, int] = {}
        call_volume: dict[float, int] = {}
        put_volume: dict[float, int] = {}
        call_ltp: dict[float, float] = {}
        put_ltp: dict[float, float] = {}
        call_best_bid: dict[float, float] = {}
        put_best_bid: dict[float, float] = {}
        call_best_ask: dict[float, float] = {}
        put_best_ask: dict[float, float] = {}
        call_bid_quantity: dict[float, int] = {}
        put_bid_quantity: dict[float, int] = {}
        call_ask_quantity: dict[float, int] = {}
        put_ask_quantity: dict[float, int] = {}

        for contract in options:
            quote = contract.get("quote", {}).get("data", {})
            if not quote.get("ltp"):
                continue
            strike = float(contract["strike"])
            oi = int(quote.get("oi") or 0)
            volume = int(quote.get("v") or quote.get("volume") or 0)
            ltp = float(quote["ltp"])
            bid, ask, bid_quantity, ask_quantity = _best_depth(quote)
            if contract.get("option_type") == "CE":
                call_oi[strike] = oi
                call_volume[strike] = volume
                call_ltp[strike] = ltp
                _store_depth(strike, bid, ask, bid_quantity, ask_quantity, call_best_bid, call_best_ask, call_bid_quantity, call_ask_quantity)
            elif contract.get("option_type") == "PE":
                put_oi[strike] = oi
                put_volume[strike] = volume
                put_ltp[strike] = ltp
                _store_depth(strike, bid, ask, bid_quantity, ask_quantity, put_best_bid, put_best_ask, put_bid_quantity, put_ask_quantity)

        if not call_ltp and not put_ltp:
            return None

        call_oi_total = sum(call_oi.values())
        put_oi_total = sum(put_oi.values())
        future_quote = payload.get("future", {}).get("quote", {}).get("data", {})
        return OptionChainSnapshot(
            underlying=symbol,
            expiry=str(payload.get("expiry") or "unknown"),
            spot_price=snapshot.last_price,
            pcr=round(put_oi_total / call_oi_total, 2) if call_oi_total else 0.0,
            max_pain=self._calculate_max_pain(snapshot.last_price, call_oi, put_oi),
            call_oi=call_oi,
            put_oi=put_oi,
            call_iv={},
            put_iv={},
            call_volume=call_volume,
            put_volume=put_volume,
            call_ltp=call_ltp,
            put_ltp=put_ltp,
            call_best_bid=call_best_bid,
            put_best_bid=put_best_bid,
            call_best_ask=call_best_ask,
            put_best_ask=put_best_ask,
            call_bid_quantity=call_bid_quantity,
            put_bid_quantity=put_bid_quantity,
            call_ask_quantity=call_ask_quantity,
            put_ask_quantity=put_ask_quantity,
            future_ltp=(
                float(future_quote["ltp"])
                if future_quote.get("ltp") is not None
                else None
            ),
            future_volume=int(future_quote.get("v") or future_quote.get("volume") or 0),
            future_oi=int(future_quote.get("oi") or 0),
        )

    def _calculate_max_pain(
        self,
        spot_price: float,
        call_oi: dict[float, int],
        put_oi: dict[float, int],
    ) -> float:
        strikes = sorted(set(call_oi) | set(put_oi))
        if not strikes:
            return spot_price

        def pain_at(settlement: float) -> float:
            return sum(
                max(0.0, settlement - strike) * oi
                for strike, oi in call_oi.items()
            ) + sum(
                max(0.0, strike - settlement) * oi
                for strike, oi in put_oi.items()
            )

        return min(strikes, key=lambda strike: (pain_at(strike), abs(strike - spot_price)))

    def _instrument_key(self, symbol: str) -> str:
        if ":" in symbol:
            return symbol
        return self.instrument_map.get(symbol, symbol)

    def _fetch_quote(self, instrument_key: str) -> dict:
        exchange_segment, token = self._parse_instrument_key(instrument_key)
        try:
            from neo_api_client import NeoAPI
        except ImportError as exc:
            raise ValueError(f"Kotak Neo SDK is not installed: {exc}") from exc

        client = NeoAPI(
            environment="prod",
            access_token=None,
            neo_fin_key=None,
            consumer_key=self.api_key,
        )
        if not client.configuration.base_url:
            client.configuration.base_url = "https://mis.kotaksecurities.com"
        response = client.quotes(
            instrument_tokens=[
                {
                    "exchange_segment": exchange_segment,
                    "instrument_token": token,
                }
            ],
            quote_type="all",
        )
        return self._extract_quote_payload(response)

    def _parse_instrument_key(self, instrument_key: str) -> tuple[str, str]:
        if ":" not in instrument_key:
            raise ValueError(
                "Kotak provider needs an instrument key in 'exchange_segment:instrument_token' format, "
                "for example 'nse_cm:26000'. Use a Kotak scrip search/master lookup to find tokens."
            )
        exchange_segment, token = instrument_key.split(":", maxsplit=1)
        return exchange_segment, token

    def _extract_quote_payload(self, response: dict | list) -> dict:
        if isinstance(response, dict) and response.get("Error"):
            raise ValueError(f"Kotak quote error: {response['Error']}")
        if isinstance(response, dict) and response.get("error"):
            raise ValueError(f"Kotak quote error: {response['error']}")
        if isinstance(response, dict) and response.get("fault"):
            raise ValueError(f"Kotak quote error: {response['fault']}")

        if isinstance(response, list):
            if not response:
                raise ValueError("Kotak quote response was empty.")
            return response[0]

        data = response.get("data") if isinstance(response, dict) else None
        if isinstance(data, list):
            if not data:
                raise ValueError("Kotak quote response data was empty.")
            return data[0]
        if isinstance(data, dict):
            if len(data) == 1:
                only_value = next(iter(data.values()))
                if isinstance(only_value, dict):
                    return only_value
            return data
        if isinstance(response, dict):
            return response

        raise ValueError("Unsupported Kotak quote response shape.")

    def _base_url(self, config: MarketDataConfig) -> str:
        if config.base_url == "https://api.kite.trade":
            return "https://gw-napi.kotaksecurities.com"
        return config.base_url

    def _parse_timestamp(self, value: str | None) -> datetime:
        if not value:
            return datetime.now()
        if value.isdigit():
            return datetime.fromtimestamp(int(value))
        return datetime.fromisoformat(value)


def _parse_option_symbol(symbol: str) -> tuple[float, str] | None:
    match = re.search(r"(?P<strike>\d+(?:\.\d+)?)\s*(?P<option_type>CE|PE)$", symbol)
    if not match:
        return None
    return float(match.group("strike")), match.group("option_type")


def _parse_option_contract_symbol(symbol: str) -> tuple[str, float, str] | None:
    match = re.search(
        r"^(?P<underlying>.+?)\s+(?P<strike>\d+(?:\.\d+)?)\s*(?P<option_type>CE|PE)$",
        symbol,
    )
    if not match:
        return None
    return (
        match.group("underlying").strip(),
        float(match.group("strike")),
        match.group("option_type"),
    )


def _best_depth(quote: dict) -> tuple[float | None, float | None, int | None, int | None]:
    depth = quote.get("depth") if isinstance(quote.get("depth"), dict) else {}
    buy = _first_depth_level(depth.get("buy") or depth.get("bids"))
    sell = _first_depth_level(depth.get("sell") or depth.get("asks"))
    return (
        _first_number(quote, ("bp", "best_bid_price", "bid_price"), buy, ("price", "bp")),
        _first_number(quote, ("sp", "best_ask_price", "ask_price"), sell, ("price", "sp")),
        _first_integer(quote, ("bq", "best_bid_quantity", "bid_quantity"), buy, ("quantity", "bq")),
        _first_integer(quote, ("bs", "sq", "best_ask_quantity", "ask_quantity"), sell, ("quantity", "bs", "sq")),
    )


def _first_depth_level(levels) -> dict:
    return levels[0] if isinstance(levels, list) and levels and isinstance(levels[0], dict) else {}


def _first_number(quote: dict, keys: tuple[str, ...], level: dict, level_keys: tuple[str, ...]) -> float | None:
    value = next((quote.get(key) for key in keys if quote.get(key) not in (None, "")), None)
    if value is None:
        value = next((level.get(key) for key in level_keys if level.get(key) not in (None, "")), None)
    return float(value) if value is not None else None


def _first_integer(quote: dict, keys: tuple[str, ...], level: dict, level_keys: tuple[str, ...]) -> int | None:
    value = next((quote.get(key) for key in keys if quote.get(key) not in (None, "")), None)
    if value is None:
        value = next((level.get(key) for key in level_keys if level.get(key) not in (None, "")), None)
    return int(float(value)) if value is not None else None


def _store_depth(
    strike: float,
    bid: float | None,
    ask: float | None,
    bid_quantity: int | None,
    ask_quantity: int | None,
    bids: dict[float, float],
    asks: dict[float, float],
    bid_quantities: dict[float, int],
    ask_quantities: dict[float, int],
) -> None:
    if bid is not None:
        bids[strike] = bid
    if ask is not None:
        asks[strike] = ask
    if bid_quantity is not None:
        bid_quantities[strike] = bid_quantity
    if ask_quantity is not None:
        ask_quantities[strike] = ask_quantity


class LiveMarketDataProviderPlaceholder(MarketDataProvider):
    def __init__(self, provider_name: MarketDataProviderName) -> None:
        self.provider_name = provider_name

    def get_latest_context(self, symbol: str) -> MarketContext:
        raise NotImplementedError(
            f"{self.provider_name.value} live adapter is not implemented yet. "
            "Use mock or replay mode for the MVP paper-trading loop."
        )


class DeltaExchangeMarketDataProvider(MarketDataProvider):
    SUPPORTED_SYMBOLS = {"BTCUSD", "ETHUSD"}
    DEFAULT_BASE_URL = "https://api.india.delta.exchange"

    def __init__(self, config: MarketDataConfig) -> None:
        self.base_url = (
            self.DEFAULT_BASE_URL
            if config.base_url == "https://api.kite.trade"
            else config.base_url.rstrip("/")
        )
        self.session_service_url = config.delta_session_service_url.rstrip("/")
        self.stream_max_age = timedelta(seconds=config.delta_stream_max_age_seconds)
        self.candle_store = JsonlCryptoCandleStore(config.delta_candle_store_file)
        self.candle_vwap_max_age = timedelta(
            seconds=config.delta_candle_vwap_max_age_seconds
        )

    def get_latest_context(self, symbol: str) -> MarketContext:
        normalized_symbol = symbol.upper()
        if normalized_symbol not in self.SUPPORTED_SYMBOLS:
            raise ValueError(
                f"Delta public paper-data adapter supports only: {', '.join(sorted(self.SUPPORTED_SYMBOLS))}."
            )
        stream_snapshot = self._fetch_stream_snapshot(normalized_symbol)
        if stream_snapshot is not None:
            return MarketContext(snapshot=self._normalize_stream_snapshot(normalized_symbol, stream_snapshot))
        ticker = self._fetch_public_json(f"/v2/tickers/{quote(normalized_symbol)}")
        orderbook = self._fetch_public_json(f"/v2/l2orderbook/{quote(normalized_symbol)}", {"depth": 1})
        buy = _first_depth_level(orderbook.get("buy"))
        sell = _first_depth_level(orderbook.get("sell"))
        last_price = _first_float(ticker, ("mark_price", "close", "spot_price", "last_price"))
        if last_price is None:
            raise ValueError(f"Delta ticker for {normalized_symbol} did not include a usable price.")

        timestamp = _parse_delta_timestamp(
            ticker.get("timestamp") or orderbook.get("last_updated_at")
        )
        candle_vwap = self._recent_candle_vwap(normalized_symbol, timestamp)
        return MarketContext(
            snapshot=MarketSnapshot(
                symbol=normalized_symbol,
                timestamp=timestamp,
                last_price=last_price,
                open=_first_float(ticker, ("open", "open_24h"), last_price),
                high=_first_float(ticker, ("high", "high_24h"), last_price),
                low=_first_float(ticker, ("low", "low_24h"), last_price),
                close=_first_float(ticker, ("close",), last_price),
                volume=_first_int(ticker, ("volume", "volume_24h"), 0),
                vwap=candle_vwap
                or _first_float(ticker, ("vwap", "close", "mark_price"), last_price),
                oi=_first_int(ticker, ("oi",), 0),
                iv=_first_float(ticker, ("mark_vol",), 0.0),
                regime_hint="delta_crypto_public",
                mark_price=_first_float(ticker, ("mark_price",), last_price),
                spot_price=_first_float(ticker, ("spot_price",), None),
                funding_rate=_first_float(ticker, ("funding_rate",), None),
                best_bid=_first_float(buy, ("price",), None),
                best_ask=_first_float(sell, ("price",), None),
                bid_quantity=_first_int(buy, ("size",), 0),
                ask_quantity=_first_int(sell, ("size",), 0),
                turnover=_first_float(ticker, ("turnover", "turnover_usd"), None),
            )
        )

    def _fetch_stream_snapshot(self, symbol: str) -> dict | None:
        request = Request(f"{self.session_service_url}/quotes", method="GET")
        try:
            with urlopen(request, timeout=0.5) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception:
            return None
        snapshot = payload.get(symbol) if isinstance(payload, dict) else None
        if not isinstance(snapshot, dict):
            return None
        received_at = _parse_delta_timestamp(snapshot.get("received_at"))
        if datetime.now(received_at.tzinfo) - received_at > self.stream_max_age:
            return None
        return snapshot

    def _normalize_stream_snapshot(self, symbol: str, snapshot: dict) -> MarketSnapshot:
        last_price = _first_float(snapshot, ("mark_price", "close", "spot_price", "last_price"))
        if last_price is None:
            raise ValueError(f"Delta stream cache for {symbol} did not include a usable price.")
        timestamp = _parse_delta_timestamp(snapshot.get("timestamp") or snapshot.get("received_at"))
        candle_vwap = self._recent_candle_vwap(symbol, timestamp)
        return MarketSnapshot(
            symbol=symbol,
            timestamp=timestamp,
            last_price=last_price,
            open=_first_float(snapshot, ("open",), last_price),
            high=_first_float(snapshot, ("high",), last_price),
            low=_first_float(snapshot, ("low",), last_price),
            close=_first_float(snapshot, ("close",), last_price),
            volume=_first_int(snapshot, ("volume",), 0),
            vwap=candle_vwap
            or _first_float(snapshot, ("vwap", "close", "mark_price"), last_price),
            oi=_first_int(snapshot, ("oi",), 0),
            regime_hint="delta_crypto_stream",
            mark_price=_first_float(snapshot, ("mark_price",), last_price),
            spot_price=_first_float(snapshot, ("spot_price",), None),
            funding_rate=_first_float(snapshot, ("funding_rate",), None),
            best_bid=_first_float(snapshot, ("best_bid",), None),
            best_ask=_first_float(snapshot, ("best_ask",), None),
            bid_quantity=_first_int(snapshot, ("bid_quantity",), 0),
            ask_quantity=_first_int(snapshot, ("ask_quantity",), 0),
            turnover=_first_float(snapshot, ("turnover",), None),
        )

    def _recent_candle_vwap(self, symbol: str, timestamp: datetime) -> float | None:
        try:
            candles = [
                candle
                for candle in self.candle_store.read_symbol(symbol)
                if candle.interval_seconds == 60
            ]
        except Exception:
            return None
        if not candles:
            return None
        target = timestamp.replace(tzinfo=None)
        eligible = [
            candle
            for candle in candles
            if candle.interval_start.replace(tzinfo=None) <= target
        ]
        if not eligible:
            return None
        latest = max(eligible, key=lambda candle: candle.interval_start)
        age = target - latest.interval_start.replace(tzinfo=None)
        if age < timedelta(0) or age > self.candle_vwap_max_age:
            return None
        if latest.vwap == 0:
            return None
        return float(latest.vwap)

    def _fetch_public_json(self, path: str, query: dict | None = None) -> dict:
        suffix = f"?{urlencode(query)}" if query else ""
        request = Request(
            f"{self.base_url}{path}{suffix}",
            headers={
                "Accept": "application/json",
                "User-Agent": "trading-agent-paper-data",
            },
            method="GET",
        )
        with urlopen(request, timeout=7) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if not isinstance(payload, dict) or payload.get("success") is not True:
            raise ValueError(f"Delta public API error: {payload}")
        result = payload.get("result")
        if not isinstance(result, dict):
            raise ValueError(f"Delta public API returned invalid data for {path}.")
        return result


def _first_float(payload: dict, keys: tuple[str, ...], default: float | None = None) -> float | None:
    value = next((payload.get(key) for key in keys if payload.get(key) not in (None, "")), None)
    return float(value) if value is not None else default


def _first_int(payload: dict, keys: tuple[str, ...], default: int = 0) -> int:
    value = next((payload.get(key) for key in keys if payload.get(key) not in (None, "")), None)
    return int(float(value)) if value is not None else default


def _parse_delta_timestamp(value) -> datetime:
    if value in (None, ""):
        return datetime.now()
    if isinstance(value, str) and not value.isdigit():
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    timestamp = int(value)
    if timestamp > 100_000_000_000_000:
        timestamp /= 1_000_000
    elif timestamp > 100_000_000_000:
        timestamp /= 1_000
    return datetime.fromtimestamp(timestamp)


def build_market_data_provider(config: MarketDataConfig) -> MarketDataProvider:
    if config.provider == MarketDataProviderName.MOCK:
        return MockMarketDataProvider()

    if config.provider == MarketDataProviderName.REPLAY:
        return ReplayMarketDataProvider(config.replay_file)

    if config.provider == MarketDataProviderName.ZERODHA:
        return ZerodhaMarketDataProvider(config)

    if config.provider == MarketDataProviderName.KOTAK:
        return KotakMarketDataProvider(config)

    if config.provider == MarketDataProviderName.DELTA:
        return DeltaExchangeMarketDataProvider(config)

    return LiveMarketDataProviderPlaceholder(config.provider)
