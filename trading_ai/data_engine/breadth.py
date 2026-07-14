from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import datetime
import json
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ConstituentQuote:
    symbol: str
    sector: str
    timestamp: datetime
    last_price: float
    previous_close: float
    open: float
    vwap: float
    ema20: float | None = None
    volume: int = 0
    weight: float = 1.0


@dataclass(frozen=True)
class SectorBreadth:
    sector: str
    constituent_count: int
    advancing: int
    declining: int
    advance_decline_ratio: float | None
    pct_above_vwap: float
    weighted_score: float


@dataclass(frozen=True)
class MarketBreadthSnapshot:
    index_symbol: str
    timestamp: datetime
    expected_constituent_count: int
    constituent_count: int
    coverage_pct: float
    advancing: int
    declining: int
    unchanged: int
    advance_decline_ratio: float | None
    advance_volume: int
    decline_volume: int
    pct_above_vwap: float
    pct_above_open: float
    pct_above_ema20: float | None
    weighted_breadth_score: float
    weighted_index_contribution_pct: float
    sectors: tuple[SectorBreadth, ...]

    def to_dict(self) -> dict:
        return asdict(self) | {"timestamp": self.timestamp.isoformat()}


class MarketBreadthCalculator:
    def calculate(
        self,
        index_symbol: str,
        quotes: list[ConstituentQuote],
        *,
        expected_constituent_count: int | None = None,
    ) -> MarketBreadthSnapshot | None:
        valid = [
            quote
            for quote in quotes
            if quote.last_price > 0 and quote.previous_close > 0 and quote.weight >= 0
        ]
        if not valid:
            return None
        total = len(valid)
        expected = expected_constituent_count or total
        advancing = [quote for quote in valid if quote.last_price > quote.previous_close]
        declining = [quote for quote in valid if quote.last_price < quote.previous_close]
        ema_quotes = [quote for quote in valid if quote.ema20 is not None and quote.ema20 > 0]
        total_weight = sum(quote.weight for quote in valid) or float(total)

        sectors = tuple(
            self._sector(sector, [quote for quote in valid if quote.sector == sector])
            for sector in sorted({quote.sector for quote in valid})
        )
        return MarketBreadthSnapshot(
            index_symbol=index_symbol,
            timestamp=max(quote.timestamp for quote in valid),
            expected_constituent_count=expected,
            constituent_count=total,
            coverage_pct=(total / expected) * 100,
            advancing=len(advancing),
            declining=len(declining),
            unchanged=total - len(advancing) - len(declining),
            advance_decline_ratio=(
                len(advancing) / len(declining) if declining else None
            ),
            advance_volume=sum(quote.volume for quote in advancing),
            decline_volume=sum(quote.volume for quote in declining),
            pct_above_vwap=_percentage(valid, lambda quote: quote.last_price > quote.vwap),
            pct_above_open=_percentage(valid, lambda quote: quote.last_price > quote.open),
            pct_above_ema20=(
                _percentage(ema_quotes, lambda quote: quote.last_price > float(quote.ema20))
                if ema_quotes
                else None
            ),
            weighted_breadth_score=sum(
                quote.weight * _direction(quote.last_price, quote.previous_close)
                for quote in valid
            )
            / total_weight,
            weighted_index_contribution_pct=sum(
                quote.weight
                * ((quote.last_price - quote.previous_close) / quote.previous_close)
                * 100
                for quote in valid
            )
            / total_weight,
            sectors=sectors,
        )

    @staticmethod
    def _sector(sector: str, quotes: list[ConstituentQuote]) -> SectorBreadth:
        advancing = sum(quote.last_price > quote.previous_close for quote in quotes)
        declining = sum(quote.last_price < quote.previous_close for quote in quotes)
        total_weight = sum(quote.weight for quote in quotes) or float(len(quotes))
        return SectorBreadth(
            sector=sector,
            constituent_count=len(quotes),
            advancing=advancing,
            declining=declining,
            advance_decline_ratio=advancing / declining if declining else None,
            pct_above_vwap=_percentage(
                quotes,
                lambda quote: quote.last_price > quote.vwap,
            ),
            weighted_score=sum(
                quote.weight * _direction(quote.last_price, quote.previous_close)
                for quote in quotes
            )
            / total_weight,
        )


class JsonlMarketBreadthStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def append(self, snapshot: MarketBreadthSnapshot) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.file_path.open("a", encoding="utf-8") as output:
            output.write(json.dumps(snapshot.to_dict(), sort_keys=True) + "\n")

    def read_all(self) -> list[dict]:
        if not self.file_path.exists():
            return []
        with self.file_path.open("r", encoding="utf-8") as source:
            return [json.loads(line) for line in source if line.strip()]

    def latest(self, index_symbol: str) -> MarketBreadthSnapshot | None:
        rows = [
            row
            for row in self.read_all()
            if str(row.get("index_symbol")) == index_symbol
        ]
        if not rows:
            return None
        row = max(rows, key=lambda item: item["timestamp"])
        return MarketBreadthSnapshot(
            index_symbol=str(row["index_symbol"]),
            timestamp=datetime.fromisoformat(row["timestamp"]),
            expected_constituent_count=int(
                row.get("expected_constituent_count") or row["constituent_count"]
            ),
            constituent_count=int(row["constituent_count"]),
            coverage_pct=float(row.get("coverage_pct") or 100.0),
            advancing=int(row["advancing"]),
            declining=int(row["declining"]),
            unchanged=int(row["unchanged"]),
            advance_decline_ratio=row.get("advance_decline_ratio"),
            advance_volume=int(row["advance_volume"]),
            decline_volume=int(row["decline_volume"]),
            pct_above_vwap=float(row["pct_above_vwap"]),
            pct_above_open=float(row["pct_above_open"]),
            pct_above_ema20=row.get("pct_above_ema20"),
            weighted_breadth_score=float(row["weighted_breadth_score"]),
            weighted_index_contribution_pct=float(
                row["weighted_index_contribution_pct"]
            ),
            sectors=tuple(SectorBreadth(**sector) for sector in row.get("sectors", [])),
        )


@dataclass(frozen=True)
class ConstituentDefinition:
    symbol: str
    sector: str
    exchange_segment: str
    instrument_token: str = ""
    weight: float = 1.0

    @property
    def quote_key(self) -> str:
        return f"{self.exchange_segment}:{self.instrument_token}"


class JsonConstituentUniverseStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def read_all(self) -> list[ConstituentDefinition]:
        payload = json.loads(self.file_path.read_text(encoding="utf-8"))
        rows = payload.get("constituents", payload) if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise ValueError("Constituent universe must be a list or contain a constituents list.")
        return [
            ConstituentDefinition(
                symbol=str(row["symbol"]),
                sector=str(row["sector"]),
                exchange_segment=str(row.get("exchange_segment") or "nse_cm"),
                instrument_token=str(row.get("instrument_token") or ""),
                weight=float(row.get("weight", 1.0)),
            )
            for row in rows
        ]


class KotakConstituentBreadthCollector:
    def __init__(self, *, session_client: Any) -> None:
        self.session_client = session_client
        self.calculator = MarketBreadthCalculator()
        self.last_missing_symbols: list[str] = []

    def capture(
        self,
        *,
        index_symbol: str,
        constituents: list[ConstituentDefinition],
    ) -> MarketBreadthSnapshot | None:
        resolved = []
        for row in constituents:
            if not row.instrument_token:
                row = replace(
                    row,
                    instrument_token=self.session_client.resolve(
                        row.exchange_segment,
                        row.symbol,
                    ),
                )
            self.session_client.subscribe(row.exchange_segment, row.instrument_token)
            resolved.append(row)
        quotes = self.session_client.quotes()
        constituent_quotes = []
        self.last_missing_symbols = []
        for row in resolved:
            quote = _constituent_quote(row, quotes.get(row.quote_key))
            if quote is None:
                self.last_missing_symbols.append(row.symbol)
            else:
                constituent_quotes.append(quote)
        return self.calculator.calculate(
            index_symbol,
            constituent_quotes,
            expected_constituent_count=len(constituents),
        )


def _percentage(quotes: list[ConstituentQuote], predicate) -> float:
    return (sum(bool(predicate(quote)) for quote in quotes) / len(quotes)) * 100


def _direction(current: float, reference: float) -> int:
    return 1 if current > reference else -1 if current < reference else 0


def _constituent_quote(
    definition: ConstituentDefinition,
    cached_quote: dict | None,
) -> ConstituentQuote | None:
    data = (cached_quote or {}).get("data")
    if not isinstance(data, dict):
        return None
    last_price = _float(data.get("ltp") or data.get("last_price"))
    previous_close = _float(data.get("c") or data.get("close"))
    open_price = _float(data.get("op") or data.get("open"))
    vwap = _float(data.get("ap") or data.get("vwap") or data.get("avg_cost"))
    if (
        last_price is None
        or previous_close is None
        or last_price <= 0
        or previous_close <= 0
    ):
        return None
    return ConstituentQuote(
        symbol=definition.symbol,
        sector=definition.sector,
        timestamp=datetime.fromisoformat(str(cached_quote.get("received_at"))),
        last_price=last_price,
        previous_close=previous_close,
        open=open_price if open_price is not None else last_price,
        vwap=vwap if vwap is not None else last_price,
        volume=int(_float(data.get("v") or data.get("volume")) or 0),
        weight=definition.weight,
    )


def _float(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
