from __future__ import annotations

import csv
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from trading_ai.data_engine.indian_market_data import (
    JsonlOhlcCandleStore,
    JsonlOptionChainStore,
)
from trading_ai.nse_udiff_normalizer import normalize_nse_udiff_reports


HEADER = [
    "TradDt", "BizDt", "Sgmt", "Src", "FinInstrmTp", "FinInstrmId", "ISIN",
    "TckrSymb", "SctySrs", "XpryDt", "FininstrmActlXpryDt", "StrkPric",
    "OptnTp", "FinInstrmNm", "OpnPric", "HghPric", "LwPric", "ClsPric",
    "LastPric", "PrvsClsgPric", "UndrlygPric", "SttlmPric", "OpnIntrst",
    "ChngInOpnIntrst", "TtlTradgVol", "TtlTrfVal", "TtlNbOfTxsExctd",
    "SsnId", "NewBrdLotQty", "Rmks", "Rsvd1", "Rsvd2", "Rsvd3", "Rsvd4",
]


def _row(**values):
    base = {name: "" for name in HEADER}
    base.update(
        TradDt="2026-06-05",
        BizDt="2026-06-05",
        Src="NSE",
        OpnPric="10",
        HghPric="12",
        LwPric="9",
        ClsPric="11",
        LastPric="11",
        SttlmPric="11",
        OpnIntrst="100",
        ChngInOpnIntrst="10",
        TtlTradgVol="20",
        TtlTrfVal="220",
        TtlNbOfTxsExctd="4",
        NewBrdLotQty="25",
    )
    base.update(values)
    return base


def _archive(path: Path, rows: list[dict]) -> None:
    csv_path = path.with_suffix(".csv")
    with csv_path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=HEADER)
        writer.writeheader()
        writer.writerows(rows)
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.write(csv_path, csv_path.name)
    csv_path.unlink()


def test_normalizes_equity_derivatives_and_option_chain(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    _archive(
        raw / "cm.zip",
        [
            _row(
                Sgmt="CM", FinInstrmTp="STK", FinInstrmId="1",
                TckrSymb="ABC", SctySrs="EQ",
            ),
            _row(
                Sgmt="CM", FinInstrmTp="STK", FinInstrmId="4",
                TckrSymb="BOND", SctySrs="GB",
            ),
        ],
    )
    _archive(
        raw / "fo.zip",
        [
            _row(
                Sgmt="FO", FinInstrmTp="IDO", FinInstrmId="2",
                TckrSymb="NIFTY", XpryDt="2026-06-25", StrkPric="23000",
                OptnTp="CE", FinInstrmNm="NIFTYCE", UndrlygPric="23366",
                OpnIntrst="100",
            ),
            _row(
                Sgmt="FO", FinInstrmTp="IDO", FinInstrmId="3",
                TckrSymb="NIFTY", XpryDt="2026-06-25", StrkPric="23000",
                OptnTp="PE", FinInstrmNm="NIFTYPE", UndrlygPric="23366",
                OpnIntrst="200", ClsPric="8",
            ),
        ],
    )
    candles = tmp_path / "candles.jsonl"
    derivatives = tmp_path / "derivatives.jsonl"
    chains = tmp_path / "chains.jsonl"

    report = normalize_nse_udiff_reports(
        raw_root=str(raw),
        equity_candle_file=str(candles),
        derivative_file=str(derivatives),
        option_chain_file=str(chains),
        state_file=str(tmp_path / "state.json"),
    )

    assert report.equity_candles == 1
    assert report.non_equity_series_skipped == 1
    assert report.derivative_contracts == 2
    assert report.option_chain_snapshots == 1
    assert JsonlOhlcCandleStore(str(candles)).read_all()[0].vwap == 11
    chain = JsonlOptionChainStore(str(chains)).read_all()[0].snapshot
    assert chain.pcr == 2
    assert chain.call_iv == {}
    assert chain.max_pain == 23000

    cached = normalize_nse_udiff_reports(
        raw_root=str(raw),
        equity_candle_file=str(candles),
        derivative_file=str(derivatives),
        option_chain_file=str(chains),
        state_file=str(tmp_path / "state.json"),
    )
    assert cached.cached is True
