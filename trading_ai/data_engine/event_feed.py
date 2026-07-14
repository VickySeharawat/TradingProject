from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import json
from pathlib import Path


@dataclass(frozen=True)
class MacroEvent:
    event: str
    timestamp: datetime
    impact: str
    sentiment: float
    actual: float | None = None
    forecast: float | None = None

    @property
    def surprise(self) -> float | None:
        if self.actual is None or self.forecast is None:
            return None
        return self.actual - self.forecast

    def to_dict(self) -> dict:
        return asdict(self) | {
            "timestamp": self.timestamp.isoformat(),
            "surprise": self.surprise,
        }


@dataclass(frozen=True)
class SentimentItem:
    headline: str
    timestamp: datetime
    impact: str
    sentiment: float
    source: str = "manual_preprocessed"

    def to_dict(self) -> dict:
        return asdict(self) | {"timestamp": self.timestamp.isoformat()}


@dataclass(frozen=True)
class EventContextSummary:
    item_count: int
    impacted_symbols: tuple[str, ...]
    average_macro_sentiment: float | None
    average_news_sentiment: float | None
    strongest_macro_event: str | None
    strongest_headline: str | None


class EventContextBuilder:
    def summarize(
        self,
        *,
        macro_events: list[MacroEvent],
        sentiment_items: list[SentimentItem],
        symbol: str,
    ) -> EventContextSummary | None:
        macro = [item for item in macro_events if _matches(item.impact, symbol)]
        news = [item for item in sentiment_items if _matches(item.impact, symbol)]
        if not macro and not news:
            return None
        impacted = sorted({item.impact for item in [*macro, *news]})
        return EventContextSummary(
            item_count=len(macro) + len(news),
            impacted_symbols=tuple(impacted),
            average_macro_sentiment=_average([item.sentiment for item in macro]),
            average_news_sentiment=_average([item.sentiment for item in news]),
            strongest_macro_event=(
                max(macro, key=lambda item: abs(item.sentiment)).event if macro else None
            ),
            strongest_headline=(
                max(news, key=lambda item: abs(item.sentiment)).headline if news else None
            ),
        )


class JsonlEventFeedStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def append_macro(self, event: MacroEvent) -> None:
        self._append({"type": "macro", **event.to_dict()})

    def append_sentiment(self, item: SentimentItem) -> None:
        self._append({"type": "sentiment", **item.to_dict()})

    def read_all(self) -> tuple[list[MacroEvent], list[SentimentItem]]:
        if not self.file_path.exists():
            return [], []
        macro = []
        sentiment = []
        with self.file_path.open("r", encoding="utf-8") as source:
            for line in source:
                if not line.strip():
                    continue
                payload = json.loads(line)
                if payload.get("type") == "macro":
                    macro.append(
                        MacroEvent(
                            event=str(payload["event"]),
                            timestamp=datetime.fromisoformat(payload["timestamp"]),
                            impact=str(payload["impact"]),
                            sentiment=float(payload["sentiment"]),
                            actual=payload.get("actual"),
                            forecast=payload.get("forecast"),
                        )
                    )
                elif payload.get("type") == "sentiment":
                    sentiment.append(
                        SentimentItem(
                            headline=str(payload["headline"]),
                            timestamp=datetime.fromisoformat(payload["timestamp"]),
                            impact=str(payload["impact"]),
                            sentiment=float(payload["sentiment"]),
                            source=str(payload.get("source") or "manual_preprocessed"),
                        )
                    )
        return macro, sentiment

    def _append(self, payload: dict) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.file_path.open("a", encoding="utf-8") as output:
            output.write(json.dumps(payload, sort_keys=True) + "\n")


def _matches(impact: str, symbol: str) -> bool:
    return impact.upper() in {symbol.upper(), "ALL", "INDIA", "NSE"}


def _average(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None
