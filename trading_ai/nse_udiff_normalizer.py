from __future__ import annotations

import csv
from dataclasses import asdict, dataclass
from datetime import datetime, time
import json
from pathlib import Path
from zipfile import ZipFile

from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.models import OptionChainSnapshot


INDEX_UNDERLYINGS = {"NIFTY", "BANKNIFTY", "FINNIFTY"}


@dataclass(frozen=True)
class NseDerivativeEod:
    trade_date: str
    instrument_type: str
    instrument_id: str
    symbol: str
    expiry: str | None
    strike: float | None
    option_type: str | None
    instrument_name: str
    open: float
    high: float
    low: float
    close: float
    last: float
    underlying_price: float
    settlement_price: float
    open_interest: int
    change_in_open_interest: int
    volume: int
    traded_value: float
    transactions: int
    lot_size: int


@dataclass(frozen=True)
class NseUdiffNormalizationReport:
    cached: bool
    archives: int
    equity_candles: int
    non_equity_series_skipped: int
    derivative_contracts: int
    option_chain_snapshots: int
    rejected: int


def normalize_nse_udiff_reports(
    *,
    raw_root: str,
    equity_candle_file: str,
    derivative_file: str,
    option_chain_file: str,
    state_file: str | None = None,
) -> NseUdiffNormalizationReport:
    candles: list[OhlcCandle] = []
    rejected = 0
    non_equity_series_skipped = 0
    derivative_contracts = 0
    option_chain_snapshots = 0
    archives = sorted(Path(raw_root).rglob("*.zip"))
    fingerprint = [
        {
            "file": str(path),
            "bytes": path.stat().st_size,
            "modified_ns": path.stat().st_mtime_ns,
        }
        for path in archives
    ]
    state_path = Path(state_file) if state_file else None
    if state_path and state_path.exists() and all(
        Path(file_path).exists()
        for file_path in (equity_candle_file, derivative_file, option_chain_file)
    ):
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state.get("source_fingerprint") == fingerprint:
            return NseUdiffNormalizationReport(**(state["report"] | {"cached": True}))
    derivative_path, derivative_temp = _output_paths(derivative_file)
    option_path, option_temp = _output_paths(option_chain_file)
    with (
        derivative_temp.open("w", encoding="utf-8") as derivative_output,
        option_temp.open("w", encoding="utf-8") as option_output,
    ):
        for archive_path in archives:
            archive_options: list[NseDerivativeEod] = []
            with ZipFile(archive_path) as archive:
                csv_names = [
                    name for name in archive.namelist() if name.lower().endswith(".csv")
                ]
                if len(csv_names) != 1:
                    raise ValueError(f"NSE archive must contain one CSV: {archive_path}")
                with archive.open(csv_names[0]) as raw_file:
                    import io

                    reader = csv.DictReader(io.TextIOWrapper(raw_file, encoding="utf-8-sig"))
                    _require_udiff_columns(reader.fieldnames)
                    for payload in reader:
                        try:
                            if payload["Sgmt"] == "CM":
                                if payload["SctySrs"] != "EQ":
                                    non_equity_series_skipped += 1
                                    continue
                                candles.append(_parse_equity_candle(payload))
                            elif payload["Sgmt"] == "FO":
                                contract = _parse_derivative(payload)
                                derivative_output.write(
                                    json.dumps(asdict(contract), sort_keys=True) + "\n"
                                )
                                derivative_contracts += 1
                                if (
                                    contract.symbol in INDEX_UNDERLYINGS
                                    and contract.option_type in {"CE", "PE"}
                                ):
                                    archive_options.append(contract)
                        except (KeyError, TypeError, ValueError):
                            rejected += 1
            for snapshot in _build_option_snapshots(archive_options):
                option_output.write(json.dumps(snapshot, sort_keys=True) + "\n")
                option_chain_snapshots += 1

    JsonlCryptoCandleStore(equity_candle_file).replace(
        sorted(candles, key=lambda row: (row.symbol, row.interval_start))
    )
    derivative_temp.replace(derivative_path)
    option_temp.replace(option_path)
    report = NseUdiffNormalizationReport(
        cached=False,
        archives=len(archives),
        equity_candles=len(candles),
        non_equity_series_skipped=non_equity_series_skipped,
        derivative_contracts=derivative_contracts,
        option_chain_snapshots=option_chain_snapshots,
        rejected=rejected,
    )
    if state_path:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(
            json.dumps(
                {
                    "source_fingerprint": fingerprint,
                    "report": asdict(report),
                },
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )
    return report


def _parse_equity_candle(row: dict[str, str]) -> OhlcCandle:
    trade_date = datetime.fromisoformat(row["TradDt"])
    open_price = float(row["OpnPric"])
    high = float(row["HghPric"])
    low = float(row["LwPric"])
    close = float(row["ClsPric"])
    volume = int(float(row["TtlTradgVol"] or 0))
    traded_value = float(row["TtlTrfVal"] or 0)
    _validate_ohlc(open_price, high, low, close)
    return OhlcCandle(
        symbol=row["TckrSymb"].strip().upper(),
        interval_start=datetime.combine(trade_date.date(), time()),
        interval_seconds=86_400,
        open=open_price,
        high=high,
        low=low,
        close=close,
        volume_delta=volume,
        oi=0,
        vwap=traded_value / volume if volume else close,
        tick_count=int(float(row["TtlNbOfTxsExctd"] or 0)),
    )


def _parse_derivative(row: dict[str, str]) -> NseDerivativeEod:
    open_price = float(row["OpnPric"])
    high = float(row["HghPric"])
    low = float(row["LwPric"])
    close = float(row["ClsPric"])
    if high < low:
        raise ValueError("Inconsistent NSE UDiFF derivative high-low values.")
    if open_price and not low <= open_price <= high:
        raise ValueError("NSE UDiFF derivative open is outside the traded range.")
    return NseDerivativeEod(
        trade_date=row["TradDt"],
        instrument_type=row["FinInstrmTp"],
        instrument_id=row["FinInstrmId"],
        symbol=row["TckrSymb"].strip().upper(),
        expiry=row["XpryDt"] or None,
        strike=float(row["StrkPric"]) if row["StrkPric"] else None,
        option_type=row["OptnTp"] or None,
        instrument_name=row["FinInstrmNm"],
        open=open_price,
        high=high,
        low=low,
        close=close,
        last=float(row["LastPric"]),
        underlying_price=float(row["UndrlygPric"] or 0),
        settlement_price=float(row["SttlmPric"] or 0),
        open_interest=int(float(row["OpnIntrst"] or 0)),
        change_in_open_interest=int(float(row["ChngInOpnIntrst"] or 0)),
        volume=int(float(row["TtlTradgVol"] or 0)),
        traded_value=float(row["TtlTrfVal"] or 0),
        transactions=int(float(row["TtlNbOfTxsExctd"] or 0)),
        lot_size=int(float(row["NewBrdLotQty"] or 0)),
    )


def _build_option_snapshots(rows: list[NseDerivativeEod]) -> list[dict]:
    grouped: dict[tuple[str, str, str], list[NseDerivativeEod]] = {}
    for row in rows:
        if row.expiry:
            grouped.setdefault((row.trade_date, row.symbol, row.expiry), []).append(row)
    output = []
    for (trade_date, symbol, expiry), contracts in sorted(grouped.items()):
        calls = {row.strike: row for row in contracts if row.option_type == "CE"}
        puts = {row.strike: row for row in contracts if row.option_type == "PE"}
        call_oi = {strike: row.open_interest for strike, row in calls.items() if strike is not None}
        put_oi = {strike: row.open_interest for strike, row in puts.items() if strike is not None}
        spot = next(
            (row.underlying_price for row in contracts if row.underlying_price > 0),
            0.0,
        )
        snapshot = OptionChainSnapshot(
            underlying=symbol,
            expiry=expiry,
            spot_price=spot,
            pcr=sum(put_oi.values()) / sum(call_oi.values()) if sum(call_oi.values()) else 0.0,
            max_pain=_max_pain(call_oi, put_oi, spot),
            call_oi=call_oi,
            put_oi=put_oi,
            call_volume={strike: row.volume for strike, row in calls.items() if strike is not None},
            put_volume={strike: row.volume for strike, row in puts.items() if strike is not None},
            call_ltp={strike: row.close for strike, row in calls.items() if strike is not None},
            put_ltp={strike: row.close for strike, row in puts.items() if strike is not None},
        )
        output.append(
            {
                "captured_at": datetime.combine(
                    datetime.fromisoformat(trade_date).date(),
                    time(15, 30),
                ).isoformat(),
                "snapshot": asdict(snapshot),
                "source": "nse_fo_udiff_eod",
                "historical_iv_available": False,
            }
        )
    return output


def _max_pain(call_oi: dict[float, int], put_oi: dict[float, int], spot: float) -> float:
    strikes = sorted(set(call_oi) | set(put_oi))
    if not strikes:
        return spot

    def pain(settlement: float) -> float:
        return sum(max(0.0, settlement - strike) * oi for strike, oi in call_oi.items()) + sum(
            max(0.0, strike - settlement) * oi for strike, oi in put_oi.items()
        )

    return min(strikes, key=lambda strike: (pain(strike), abs(strike - spot)))


def _validate_ohlc(open_price: float, high: float, low: float, close: float) -> None:
    if high < max(open_price, close, low) or low > min(open_price, close, high):
        raise ValueError("Inconsistent NSE UDiFF OHLC values.")


def _output_paths(file_path: str) -> tuple[Path, Path]:
    path = Path(file_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path, path.with_suffix(path.suffix + ".tmp")


def _require_udiff_columns(fieldnames: list[str] | None) -> None:
    required = {
        "TradDt",
        "Sgmt",
        "FinInstrmTp",
        "FinInstrmId",
        "TckrSymb",
        "XpryDt",
        "StrkPric",
        "OptnTp",
        "FinInstrmNm",
        "OpnPric",
        "HghPric",
        "LwPric",
        "ClsPric",
        "LastPric",
        "UndrlygPric",
        "SttlmPric",
        "OpnIntrst",
        "ChngInOpnIntrst",
        "TtlTradgVol",
        "TtlTrfVal",
        "TtlNbOfTxsExctd",
        "NewBrdLotQty",
    }
    missing = sorted(required - set(fieldnames or []))
    if missing:
        raise ValueError("NSE UDiFF file is missing columns: " + ", ".join(missing))
