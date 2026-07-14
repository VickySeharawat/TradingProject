from dataclasses import dataclass, field
from enum import Enum
import json
import os
from pathlib import Path


class MarketDataProviderName(str, Enum):
    MOCK = "mock"
    REPLAY = "replay"
    KOTAK = "kotak"
    ZERODHA = "zerodha"
    DELTA = "delta"
    FYERS = "fyers"
    ANGEL_ONE = "angel_one"
    UPSTOX = "upstox"


class ExecutionBrokerName(str, Enum):
    PAPER = "paper"
    SHOONYA = "shoonya"


def live_trading_enabled() -> bool:
    """Global fail-closed live trading switch shared by every future adapter."""
    return os.getenv("LIVE_TRADING_ENABLED", "false").strip().lower() == "true"


def _local_secret(name: str) -> str | None:
    file_path = Path("local_secrets.json")
    if not file_path.exists():
        return None
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid local_secrets.json: {exc}") from exc
    value = payload.get(name)
    return str(value) if value else None


@dataclass(frozen=True)
class MarketDataConfig:
    provider: MarketDataProviderName = MarketDataProviderName.MOCK
    replay_file: str | None = None
    instrument_file: str | None = "data/zerodha_instruments.csv"
    api_key: str | None = None
    access_token: str | None = None
    base_url: str = "https://api.kite.trade"
    dry_run: bool = True
    zerodha_option_chain_enabled: bool = True
    zerodha_option_chain_strikes_each_side: int = 2
    kotak_session_service_url: str = "http://127.0.0.1:8765"
    kotak_stream_max_age_seconds: float = 30.0
    indian_tick_history_limit: int = 1000
    indian_candle_interval_seconds: int = 60
    indian_stale_feed_max_age_seconds: float | None = None
    indian_session_aware_stale_guard: bool = True
    indian_holiday_file: str | None = "data/nse_holidays.json"
    indian_replay_store_file: str | None = None
    indian_candle_store_file: str | None = None
    indian_option_chain_store_file: str | None = None
    indian_depth_store_file: str | None = None
    indian_breadth_history_file: str | None = None
    indian_feature_history_file: str | None = None
    indian_candle_feature_history_file: str | None = None
    indian_advisory_history_file: str | None = None
    indian_historical_eod_context_file: str | None = (
        "data/history/normalized/nse_index_option_chains.jsonl"
    )
    delta_session_service_url: str = "http://127.0.0.1:8766"
    delta_stream_max_age_seconds: float = 15.0
    delta_candle_store_file: str = "data/delta_crypto_mark_candles.jsonl"
    delta_candle_vwap_max_age_seconds: float = 300.0
    instrument_map: dict[str, str] = field(
        default_factory=lambda: {
            "NIFTY": "NSE:NIFTY 50",
            "BANKNIFTY": "NSE:NIFTY BANK",
            "FINNIFTY": "NSE:NIFTY FIN SERVICE",
        }
    )

    def resolved_instrument_map(self) -> dict[str, str]:
        if self.provider == MarketDataProviderName.KOTAK:
            kotak_overrides = {
                symbol: instrument_key
                for symbol, instrument_key in self.instrument_map.items()
                if instrument_key.startswith(("nse_", "bse_"))
            }
            return {
                "NIFTY": "nse_cm:26000",
                "BANKNIFTY": "nse_cm:26009",
                "FINNIFTY": "nse_cm:26037",
                **kotak_overrides,
            }
        return self.instrument_map

    def resolved_api_key(self) -> str | None:
        if self.provider == MarketDataProviderName.KOTAK:
            return (
                self.api_key
                or os.getenv("KOTAK_CONSUMER_KEY")
                or os.getenv("KOTAK_TOKEN")
                or os.getenv("KOTAK_API_KEY")
                or _local_secret("KOTAK_TOKEN")
                or _local_secret("KOTAK_CONSUMER_KEY")
                or _local_secret("KOTAK_API_KEY")
            )
        return self.api_key or os.getenv("KITE_API_KEY")

    def resolved_access_token(self) -> str | None:
        if self.provider == MarketDataProviderName.KOTAK:
            return (
                self.access_token
                or os.getenv("KOTAK_ACCESS_TOKEN")
                or _local_secret("KOTAK_ACCESS_TOKEN")
            )
        return self.access_token or os.getenv("KITE_ACCESS_TOKEN")


@dataclass(frozen=True)
class ExecutionConfig:
    broker: ExecutionBrokerName = ExecutionBrokerName.PAPER
    live_order_placement_enabled: bool = False
    intended_orders_file: str = "data/shoonya_intended_orders.jsonl"
    api_key: str | None = None
    access_token: str | None = None
    base_url: str | None = None
    user_id: str | None = None
    password: str | None = None
    twofa: str | None = None
    vendor_code: str | None = None
    imei: str | None = None
    live_order_confirmation: str | None = None
    shoonya_product_type: str = "M"
    shoonya_price_type: str = "MKT"
    shoonya_retention: str = "DAY"
    shoonya_max_quantity: int = 1
    shoonya_allow_multi_leg_live_orders: bool = False

    def resolved_api_key(self) -> str | None:
        if self.broker == ExecutionBrokerName.SHOONYA:
            return self.api_key or os.getenv("SHOONYA_API_KEY") or _local_secret("SHOONYA_API_KEY")
        return self.api_key

    def resolved_access_token(self) -> str | None:
        if self.broker == ExecutionBrokerName.SHOONYA:
            return (
                self.access_token
                or os.getenv("SHOONYA_ACCESS_TOKEN")
                or _local_secret("SHOONYA_ACCESS_TOKEN")
            )
        return self.access_token

    def resolved_user_id(self) -> str | None:
        return self.user_id or os.getenv("SHOONYA_USER_ID") or _local_secret("SHOONYA_USER_ID")

    def resolved_password(self) -> str | None:
        return self.password or os.getenv("SHOONYA_PASSWORD") or _local_secret("SHOONYA_PASSWORD")

    def resolved_twofa(self) -> str | None:
        return self.twofa or os.getenv("SHOONYA_TOTP") or os.getenv("SHOONYA_OTP")

    def resolved_vendor_code(self) -> str | None:
        return (
            self.vendor_code
            or os.getenv("SHOONYA_VENDOR_CODE")
            or _local_secret("SHOONYA_VENDOR_CODE")
        )

    def resolved_imei(self) -> str | None:
        return self.imei or os.getenv("SHOONYA_IMEI") or _local_secret("SHOONYA_IMEI")


@dataclass(frozen=True)
class JournalConfig:
    enabled: bool = True
    file_path: str = "data/trade_journal.jsonl"


@dataclass(frozen=True)
class PositionConfig:
    enabled: bool = True
    file_path: str = "data/paper_positions.json"


@dataclass(frozen=True)
class AppConfig:
    market_data: MarketDataConfig = field(default_factory=MarketDataConfig)
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    journal: JournalConfig = field(default_factory=JournalConfig)
    positions: PositionConfig = field(default_factory=PositionConfig)


def default_config() -> AppConfig:
    return AppConfig()
