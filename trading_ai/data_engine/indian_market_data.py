from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
import json
from pathlib import Path
from typing import Callable, Protocol
from zoneinfo import ZoneInfo

from trading_ai.models import AdvisorySignal, FeatureSet, MarketContext, MarketSnapshot, OptionChainSnapshot


class ContextProvider(Protocol):
    def get_latest_context(self, symbol: str) -> MarketContext:
        """Return the latest normalized market context for symbol."""


@dataclass(frozen=True)
class NormalizedTick:
    symbol: str
    timestamp: datetime
    last_price: float
    cumulative_volume: int
    oi: int
    vwap: float
    best_bid: float | None
    best_ask: float | None
    bid_quantity: int
    ask_quantity: int
    regime_hint: str
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    iv: float = 0.0
    india_vix: float = 0.0

    @classmethod
    def from_snapshot(cls, snapshot: MarketSnapshot) -> NormalizedTick:
        return cls(
            symbol=snapshot.symbol,
            timestamp=snapshot.timestamp,
            last_price=float(snapshot.last_price),
            cumulative_volume=int(snapshot.volume),
            oi=int(snapshot.oi),
            vwap=float(snapshot.vwap),
            best_bid=snapshot.best_bid,
            best_ask=snapshot.best_ask,
            bid_quantity=int(snapshot.bid_quantity),
            ask_quantity=int(snapshot.ask_quantity),
            regime_hint=snapshot.regime_hint,
            open=float(snapshot.open),
            high=float(snapshot.high),
            low=float(snapshot.low),
            close=float(snapshot.close),
            iv=float(snapshot.iv),
            india_vix=float(snapshot.india_vix),
        )

    def to_dict(self) -> dict:
        return asdict(self) | {"timestamp": self.timestamp.isoformat()}

    def to_snapshot(self) -> MarketSnapshot:
        return MarketSnapshot(
            symbol=self.symbol,
            timestamp=self.timestamp,
            last_price=self.last_price,
            open=self.open if self.open is not None else self.last_price,
            high=self.high if self.high is not None else self.last_price,
            low=self.low if self.low is not None else self.last_price,
            close=self.close if self.close is not None else self.last_price,
            volume=self.cumulative_volume,
            vwap=self.vwap,
            oi=self.oi,
            iv=self.iv,
            india_vix=self.india_vix,
            regime_hint=self.regime_hint,
            best_bid=self.best_bid,
            best_ask=self.best_ask,
            bid_quantity=self.bid_quantity,
            ask_quantity=self.ask_quantity,
        )


@dataclass
class OhlcCandle:
    symbol: str
    interval_start: datetime
    interval_seconds: int
    open: float
    high: float
    low: float
    close: float
    volume_delta: int
    oi: int
    vwap: float
    tick_count: int = 1
    derivative_expiry: str | None = None

    def to_dict(self) -> dict:
        return asdict(self) | {"interval_start": self.interval_start.isoformat()}

    def to_snapshot(self) -> MarketSnapshot:
        return MarketSnapshot(
            symbol=self.symbol,
            timestamp=self.interval_start,
            last_price=self.close,
            open=self.open,
            high=self.high,
            low=self.low,
            close=self.close,
            volume=self.volume_delta,
            vwap=self.vwap,
            oi=self.oi,
            regime_hint="historical_candle_backfill",
        )


class TickHistory:
    def __init__(self, limit: int = 1000) -> None:
        if limit <= 0:
            raise ValueError("Tick history limit must be greater than zero.")
        self.limit = limit
        self._ticks: dict[str, list[NormalizedTick]] = {}

    def append(self, tick: NormalizedTick) -> None:
        rows = self._ticks.setdefault(tick.symbol, [])
        rows.append(tick)
        del rows[:-self.limit]

    def for_symbol(self, symbol: str) -> list[NormalizedTick]:
        return list(self._ticks.get(symbol, []))


class OhlcCandleBuilder:
    def __init__(self, interval_seconds: int = 60) -> None:
        if interval_seconds <= 0:
            raise ValueError("Candle interval must be greater than zero.")
        self.interval_seconds = interval_seconds
        self._current: dict[str, OhlcCandle] = {}
        self._completed: dict[str, list[OhlcCandle]] = {}
        self._last_cumulative_volume: dict[str, int] = {}
        self._vwap_notional: dict[str, float] = {}

    def update(
        self,
        tick: NormalizedTick,
        *,
        derivative_expiry: str | None = None,
    ) -> tuple[OhlcCandle, OhlcCandle | None]:
        interval_start = self._interval_start(tick.timestamp)
        volume_delta = self._volume_delta(tick)
        candle = self._current.get(tick.symbol)
        completed = None
        if (
            candle is None
            or candle.interval_start != interval_start
            or candle.derivative_expiry != derivative_expiry
        ):
            if candle is not None:
                self._completed.setdefault(tick.symbol, []).append(candle)
                completed = candle
            candle = OhlcCandle(
                symbol=tick.symbol,
                interval_start=interval_start,
                interval_seconds=self.interval_seconds,
                open=tick.last_price,
                high=tick.last_price,
                low=tick.last_price,
                close=tick.last_price,
                volume_delta=volume_delta,
                oi=tick.oi,
                vwap=tick.last_price if volume_delta > 0 else 0.0,
                derivative_expiry=derivative_expiry,
            )
            self._vwap_notional[tick.symbol] = (
                tick.last_price * volume_delta if volume_delta > 0 else 0.0
            )
            self._current[tick.symbol] = candle
            return candle, completed

        candle.high = max(candle.high, tick.last_price)
        candle.low = min(candle.low, tick.last_price)
        candle.close = tick.last_price
        if volume_delta > 0:
            self._vwap_notional[tick.symbol] = (
                self._vwap_notional.get(tick.symbol, 0.0)
                + tick.last_price * volume_delta
            )
        candle.volume_delta += volume_delta
        candle.oi = tick.oi
        if candle.volume_delta > 0:
            candle.vwap = self._vwap_notional.get(tick.symbol, 0.0) / candle.volume_delta
        candle.tick_count += 1
        return candle, None

    def current(self, symbol: str) -> OhlcCandle | None:
        return self._current.get(symbol)

    def completed(self, symbol: str) -> list[OhlcCandle]:
        return list(self._completed.get(symbol, []))

    def _volume_delta(self, tick: NormalizedTick) -> int:
        previous = self._last_cumulative_volume.get(tick.symbol)
        self._last_cumulative_volume[tick.symbol] = tick.cumulative_volume
        if previous is None:
            return 0
        return max(0, tick.cumulative_volume - previous)

    def _interval_start(self, timestamp: datetime) -> datetime:
        seconds = int(timestamp.timestamp())
        bucket = seconds - (seconds % self.interval_seconds)
        return datetime.fromtimestamp(bucket, tz=timestamp.tzinfo)


@dataclass(frozen=True)
class IndianExchangeSessionPolicy:
    timezone_name: str = "Asia/Kolkata"
    market_open: time = time(9, 15)
    market_close: time = time(15, 30)
    closed_dates: frozenset[date] = frozenset()

    @classmethod
    def from_json_file(cls, file_path: str) -> IndianExchangeSessionPolicy:
        path = Path(file_path)
        if not path.exists():
            return cls()
        with path.open("r", encoding="utf-8-sig") as holiday_file:
            payload = json.load(holiday_file)
        if not isinstance(payload, list):
            raise ValueError("Indian exchange holiday file must contain a JSON list of YYYY-MM-DD dates.")
        return cls(closed_dates=frozenset(date.fromisoformat(str(value)) for value in payload))

    def expects_live_ticks(self, value: datetime) -> bool:
        timezone = ZoneInfo(self.timezone_name)
        localized = (
            value.replace(tzinfo=timezone)
            if value.tzinfo is None
            else value.astimezone(timezone)
        )
        return (
            localized.weekday() < 5
            and localized.date() not in self.closed_dates
            and self.market_open <= localized.time() <= self.market_close
        )


class StaleFeedGuard:
    def __init__(
        self,
        max_age_seconds: float,
        *,
        now: Callable[[], datetime] = datetime.now,
        session_policy: IndianExchangeSessionPolicy | None = None,
    ) -> None:
        if max_age_seconds <= 0:
            raise ValueError("Stale-feed max age must be greater than zero.")
        self.max_age = timedelta(seconds=max_age_seconds)
        self.now = now
        self.session_policy = session_policy

    def validate(self, tick: NormalizedTick) -> None:
        now = self.now()
        if self.session_policy is not None and not self.session_policy.expects_live_ticks(now):
            return
        if tick.timestamp.tzinfo is not None and now.tzinfo is None:
            now = now.astimezone(tick.timestamp.tzinfo)
        elif tick.timestamp.tzinfo is None and now.tzinfo is not None:
            now = now.replace(tzinfo=None)
        age = now - tick.timestamp
        if age > self.max_age:
            raise ValueError(
                f"Indian live market tick for {tick.symbol} is stale "
                f"({age.total_seconds():.1f}s old)."
            )


class JsonlNormalizedTickStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def append(self, tick: NormalizedTick) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.file_path.open("a", encoding="utf-8") as tick_file:
            tick_file.write(json.dumps(tick.to_dict(), sort_keys=True) + "\n")

    def read_all(self) -> list[NormalizedTick]:
        if not self.file_path.exists():
            return []
        with self.file_path.open("r", encoding="utf-8") as tick_file:
            return [
                self._from_dict(json.loads(line))
                for line in tick_file
                if line.strip()
            ]

    def read_symbol(self, symbol: str) -> list[NormalizedTick]:
        return [tick for tick in self.read_all() if tick.symbol == symbol]

    @staticmethod
    def _from_dict(payload: dict) -> NormalizedTick:
        return NormalizedTick(
            symbol=str(payload["symbol"]),
            timestamp=datetime.fromisoformat(payload["timestamp"]),
            last_price=float(payload["last_price"]),
            cumulative_volume=int(payload["cumulative_volume"]),
            oi=int(payload["oi"]),
            vwap=float(payload["vwap"]),
            best_bid=payload.get("best_bid"),
            best_ask=payload.get("best_ask"),
            bid_quantity=int(payload["bid_quantity"]),
            ask_quantity=int(payload["ask_quantity"]),
            regime_hint=str(payload["regime_hint"]),
            open=float(payload["open"]) if payload.get("open") is not None else None,
            high=float(payload["high"]) if payload.get("high") is not None else None,
            low=float(payload["low"]) if payload.get("low") is not None else None,
            close=float(payload["close"]) if payload.get("close") is not None else None,
            iv=float(payload.get("iv", 0.0)),
            india_vix=float(payload.get("india_vix", 0.0)),
        )


class JsonlOhlcCandleStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def append(self, candle: OhlcCandle) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.file_path.open("a", encoding="utf-8") as candle_file:
            candle_file.write(json.dumps(candle.to_dict(), sort_keys=True) + "\n")

    def read_all(self) -> list[OhlcCandle]:
        if not self.file_path.exists():
            return []
        with self.file_path.open("r", encoding="utf-8") as candle_file:
            return [
                self._from_dict(json.loads(line))
                for line in candle_file
                if line.strip()
            ]

    def read_symbol(self, symbol: str) -> list[OhlcCandle]:
        return [candle for candle in self.read_all() if candle.symbol == symbol]

    @staticmethod
    def _from_dict(payload: dict) -> OhlcCandle:
        return OhlcCandle(
            symbol=str(payload["symbol"]),
            interval_start=datetime.fromisoformat(payload["interval_start"]),
            interval_seconds=int(payload["interval_seconds"]),
            open=float(payload["open"]),
            high=float(payload["high"]),
            low=float(payload["low"]),
            close=float(payload["close"]),
            volume_delta=int(payload["volume_delta"]),
            oi=int(payload["oi"]),
            vwap=float(payload["vwap"]),
            tick_count=int(payload["tick_count"]),
            derivative_expiry=payload.get("derivative_expiry"),
        )


@dataclass(frozen=True)
class OptionChainCapture:
    captured_at: datetime
    snapshot: OptionChainSnapshot


class JsonlOptionChainStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def append(self, snapshot: OptionChainSnapshot, *, captured_at: datetime) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "captured_at": captured_at.isoformat(),
            "snapshot": asdict(snapshot),
        }
        with self.file_path.open("a", encoding="utf-8") as option_chain_file:
            option_chain_file.write(json.dumps(payload, sort_keys=True) + "\n")

    def read_all(self) -> list[OptionChainCapture]:
        if not self.file_path.exists():
            return []
        with self.file_path.open("r", encoding="utf-8") as option_chain_file:
            return [
                self._from_dict(json.loads(line))
                for line in option_chain_file
                if line.strip()
            ]

    def read_underlying(self, underlying: str) -> list[OptionChainCapture]:
        return [
            capture
            for capture in self.read_all()
            if capture.snapshot.underlying == underlying
        ]

    @staticmethod
    def _from_dict(payload: dict) -> OptionChainCapture:
        snapshot = payload["snapshot"]

        def float_map(name: str) -> dict[float, float]:
            return {
                float(strike): float(value)
                for strike, value in snapshot.get(name, {}).items()
            }

        def int_map(name: str) -> dict[float, int]:
            return {
                float(strike): int(value)
                for strike, value in snapshot.get(name, {}).items()
            }

        return OptionChainCapture(
            captured_at=datetime.fromisoformat(payload["captured_at"]),
            snapshot=OptionChainSnapshot(
                underlying=str(snapshot["underlying"]),
                expiry=str(snapshot["expiry"]),
                spot_price=float(snapshot["spot_price"]),
                pcr=float(snapshot["pcr"]),
                max_pain=float(snapshot["max_pain"]),
                call_oi=int_map("call_oi"),
                put_oi=int_map("put_oi"),
                call_iv=float_map("call_iv"),
                put_iv=float_map("put_iv"),
                call_volume=int_map("call_volume"),
                put_volume=int_map("put_volume"),
                call_ltp=float_map("call_ltp"),
                put_ltp=float_map("put_ltp"),
                call_best_bid=float_map("call_best_bid"),
                put_best_bid=float_map("put_best_bid"),
                call_best_ask=float_map("call_best_ask"),
                put_best_ask=float_map("put_best_ask"),
                call_bid_quantity=int_map("call_bid_quantity"),
                put_bid_quantity=int_map("put_bid_quantity"),
                call_ask_quantity=int_map("call_ask_quantity"),
                put_ask_quantity=int_map("put_ask_quantity"),
                future_ltp=(
                    float(snapshot["future_ltp"])
                    if snapshot.get("future_ltp") is not None
                    else None
                ),
                future_volume=int(snapshot.get("future_volume", 0)),
                future_oi=int(snapshot.get("future_oi", 0)),
            ),
        )


@dataclass(frozen=True)
class DepthSnapshot:
    symbol: str
    timestamp: datetime
    instrument_kind: str
    best_bid: float | None
    best_ask: float | None
    bid_quantity: int
    ask_quantity: int
    strike: float | None = None
    option_type: str | None = None
    expiry: str | None = None

    def to_dict(self) -> dict:
        return asdict(self) | {"timestamp": self.timestamp.isoformat()}


class JsonlDepthSnapshotStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def append_context(self, context: MarketContext) -> int:
        rows = self._rows(context)
        if not rows:
            return 0
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.file_path.open("a", encoding="utf-8") as output:
            for row in rows:
                output.write(json.dumps(row.to_dict(), sort_keys=True) + "\n")
        return len(rows)

    def read_all(self) -> list[DepthSnapshot]:
        if not self.file_path.exists():
            return []
        with self.file_path.open("r", encoding="utf-8") as source:
            return [
                DepthSnapshot(
                    symbol=str(payload["symbol"]),
                    timestamp=datetime.fromisoformat(payload["timestamp"]),
                    instrument_kind=str(payload["instrument_kind"]),
                    best_bid=payload.get("best_bid"),
                    best_ask=payload.get("best_ask"),
                    bid_quantity=int(payload.get("bid_quantity", 0)),
                    ask_quantity=int(payload.get("ask_quantity", 0)),
                    strike=payload.get("strike"),
                    option_type=payload.get("option_type"),
                    expiry=payload.get("expiry"),
                )
                for line in source
                if line.strip()
                for payload in [json.loads(line)]
            ]

    @staticmethod
    def _rows(context: MarketContext) -> list[DepthSnapshot]:
        snapshot = context.snapshot
        rows = []
        if snapshot.best_bid is not None or snapshot.best_ask is not None:
            rows.append(
                DepthSnapshot(
                    symbol=snapshot.symbol,
                    timestamp=snapshot.timestamp,
                    instrument_kind="underlying",
                    best_bid=snapshot.best_bid,
                    best_ask=snapshot.best_ask,
                    bid_quantity=snapshot.bid_quantity,
                    ask_quantity=snapshot.ask_quantity,
                )
            )
        chain = context.option_chain
        if chain is None:
            return rows
        for option_type, bids, asks, bid_quantities, ask_quantities in (
            (
                "CE",
                chain.call_best_bid,
                chain.call_best_ask,
                chain.call_bid_quantity,
                chain.call_ask_quantity,
            ),
            (
                "PE",
                chain.put_best_bid,
                chain.put_best_ask,
                chain.put_bid_quantity,
                chain.put_ask_quantity,
            ),
        ):
            for strike in sorted(set(bids) | set(asks)):
                rows.append(
                    DepthSnapshot(
                        symbol=chain.underlying,
                        timestamp=snapshot.timestamp,
                        instrument_kind="option",
                        best_bid=bids.get(strike),
                        best_ask=asks.get(strike),
                        bid_quantity=bid_quantities.get(strike, 0),
                        ask_quantity=ask_quantities.get(strike, 0),
                        strike=strike,
                        option_type=option_type,
                        expiry=chain.expiry,
                    )
                )
        return rows


class JsonlAdvisoryObservationStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def append(
        self,
        *,
        captured_at: datetime,
        features: FeatureSet,
        advisory_signals: list[AdvisorySignal],
    ) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "captured_at": captured_at.isoformat(),
            "symbol": features.symbol,
            "features": asdict(features),
            "advisory_signals": [asdict(signal) for signal in advisory_signals],
        }
        with self.file_path.open("a", encoding="utf-8") as observation_file:
            observation_file.write(json.dumps(payload, sort_keys=True) + "\n")

    def read_all(self) -> list[dict]:
        if not self.file_path.exists():
            return []
        with self.file_path.open("r", encoding="utf-8") as observation_file:
            return [json.loads(line) for line in observation_file if line.strip()]

    def read_symbol(self, symbol: str) -> list[dict]:
        return [row for row in self.read_all() if row["symbol"] == symbol]


class IndianMarketDataEngine:
    def __init__(
        self,
        provider: ContextProvider,
        *,
        tick_history_limit: int = 1000,
        candle_interval_seconds: int = 60,
        stale_feed_max_age_seconds: float | None = None,
        session_aware_stale_guard: bool = True,
        holiday_file: str | None = None,
        tick_store: JsonlNormalizedTickStore | None = None,
        candle_store: JsonlOhlcCandleStore | None = None,
        option_chain_store: JsonlOptionChainStore | None = None,
        depth_store: JsonlDepthSnapshotStore | None = None,
    ) -> None:
        self.provider = provider
        self.history = TickHistory(limit=tick_history_limit)
        self.candles = OhlcCandleBuilder(interval_seconds=candle_interval_seconds)
        session_policy = (
            IndianExchangeSessionPolicy.from_json_file(holiday_file)
            if session_aware_stale_guard and holiday_file
            else IndianExchangeSessionPolicy()
            if session_aware_stale_guard
            else None
        )
        self.stale_feed_guard = (
            StaleFeedGuard(stale_feed_max_age_seconds, session_policy=session_policy)
            if stale_feed_max_age_seconds is not None
            else None
        )
        self.tick_store = tick_store
        self.candle_store = candle_store
        self.option_chain_store = option_chain_store
        self.depth_store = depth_store

    def get_latest_context(self, symbol: str) -> MarketContext:
        return self.process(self.provider.get_latest_context(symbol))

    def process(self, context: MarketContext) -> MarketContext:
        tick = NormalizedTick.from_snapshot(context.snapshot)
        if self.stale_feed_guard is not None and tick.regime_hint.startswith("live_"):
            self.stale_feed_guard.validate(tick)
        self.history.append(tick)
        _, completed = self.candles.update(
            tick,
            derivative_expiry=(
                context.option_chain.expiry if context.option_chain is not None else None
            ),
        )
        if self.tick_store is not None:
            self.tick_store.append(tick)
        if self.candle_store is not None and completed is not None:
            self.candle_store.append(completed)
        if self.option_chain_store is not None and context.option_chain is not None:
            self.option_chain_store.append(
                context.option_chain,
                captured_at=context.snapshot.timestamp,
            )
        if self.depth_store is not None:
            self.depth_store.append_context(context)
        return context

    def __getattr__(self, name: str):
        return getattr(self.provider, name)
