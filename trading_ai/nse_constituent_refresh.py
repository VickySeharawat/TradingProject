from __future__ import annotations

import csv
from io import StringIO
import json
from pathlib import Path
from typing import Callable
from urllib.request import Request, urlopen


OFFICIAL_CONSTITUENT_URLS = {
    "BANKNIFTY": "https://www.niftyindices.com/IndexConstituent/ind_niftybanklist.csv",
    "NIFTY": "https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv",
}


def refresh_constituent_universe(
    *,
    index_symbol: str,
    output_file: str,
    downloader: Callable[[str], bytes] | None = None,
) -> dict:
    url = OFFICIAL_CONSTITUENT_URLS.get(index_symbol.upper())
    if not url:
        raise ValueError(f"No official constituent URL configured for {index_symbol}.")
    payload = (downloader or _download)(url)
    rows = list(csv.DictReader(StringIO(payload.decode("utf-8-sig"))))
    constituents = []
    for row in rows:
        symbol = str(row.get("Symbol") or row.get("SYMBOL") or "").strip()
        if not symbol:
            continue
        constituents.append(
            {
                "symbol": symbol,
                "sector": str(
                    row.get("Industry")
                    or row.get("Sector")
                    or ("BANKS" if index_symbol.upper() == "BANKNIFTY" else "UNCLASSIFIED")
                ).strip(),
                "exchange_segment": "nse_cm",
                "weight": _weight(row),
            }
        )
    if not constituents:
        raise ValueError("Official constituent CSV contained no usable symbols.")
    output = Path(output_file)
    output.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "index_symbol": index_symbol.upper(),
        "source_url": url,
        "weight_policy": (
            "official_csv_weight" if any(row["weight"] != 1.0 for row in constituents)
            else "equal_weight_until_official_weights_are_available"
        ),
        "constituents": constituents,
    }
    output.write_text(json.dumps(document, indent=2), encoding="utf-8")
    return document


def _download(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": "TradingAgent/1.0"})
    with urlopen(request, timeout=30) as response:
        return response.read()


def _weight(row: dict[str, str]) -> float:
    for name in ("Weight", "Weight(%)", "Weightage", "WEIGHT"):
        value = row.get(name)
        if value:
            try:
                return float(str(value).replace("%", "").strip())
            except ValueError:
                pass
    return 1.0
