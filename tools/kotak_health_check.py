from __future__ import annotations

import argparse
from getpass import getpass
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import MarketDataConfig, MarketDataProviderName, _local_secret
from trading_ai.kotak_health import KotakHealthChecker, KotakSessionConfig
from trading_ai.watchlist import parse_watchlist


def _parse_instrument_map(values: list[str]) -> dict[str, str]:
    mapping = {}
    for value in values:
        if "=" not in value:
            raise ValueError(
                "--instrument-map must use SYMBOL=exchange_segment:instrument_token format."
            )
        symbol, instrument_key = value.split("=", maxsplit=1)
        mapping[symbol.strip()] = instrument_key.strip()
    return mapping


def _parse_scrip_searches(values: list[str]) -> list[tuple[str, str]]:
    searches = []
    for value in values:
        if ":" not in value:
            raise ValueError("--search-scrip must use exchange_segment:symbol format.")
        exchange_segment, symbol = value.split(":", maxsplit=1)
        searches.append((exchange_segment.strip(), symbol.strip()))
    return searches


def _parse_stream_probes(values: list[str], option_name: str) -> list[tuple[str, str]]:
    probes = []
    for value in values:
        if ":" not in value:
            raise ValueError(
                f"{option_name} must use exchange_segment:instrument_token format."
            )
        exchange_segment, instrument_token = value.split(":", maxsplit=1)
        probes.append((exchange_segment.strip(), instrument_token.strip()))
    return probes


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a safe Kotak market-data health check.")
    parser.add_argument("--symbols", default="NIFTY,BANKNIFTY")
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--access-token", default=None)
    parser.add_argument("--base-url", default="https://gw-napi.kotaksecurities.com")
    parser.add_argument("--mobile-number", default=None)
    parser.add_argument("--ucc", default=None)
    parser.add_argument("--totp", default=None)
    parser.add_argument("--mpin", default=None)
    parser.add_argument(
        "--session-login",
        action="store_true",
        help="Complete Kotak TOTP and MPIN login before checking quotes.",
    )
    parser.add_argument(
        "--no-prompt",
        action="store_true",
        help="Do not prompt for missing TOTP or MPIN values.",
    )
    parser.add_argument(
        "--instrument-map",
        action="append",
        default=[],
        help="Symbol to Kotak token mapping, e.g. BANKNIFTY=nse_cm:26009. Can be passed multiple times.",
    )
    parser.add_argument(
        "--search-scrip",
        action="append",
        default=[],
        help="Authenticated Kotak scrip search, e.g. nse_cm:BANKNIFTY. Can be passed multiple times.",
    )
    parser.add_argument(
        "--probe-index-stream",
        action="append",
        default=[],
        help="Probe one Kotak index WebSocket feed, e.g. nse_cm:26009. Can be passed multiple times.",
    )
    parser.add_argument(
        "--probe-scrip-stream",
        action="append",
        default=[],
        help="Probe one Kotak scrip WebSocket feed, e.g. nse_cm:11536. Can be passed multiple times.",
    )
    parser.add_argument("--stream-timeout", type=float, default=8.0)
    return parser.parse_args()


def _session_config(args: argparse.Namespace) -> KotakSessionConfig:
    if not args.session_login:
        return KotakSessionConfig()

    mobile_number = (
        args.mobile_number
        or os.getenv("KOTAK_MOBILE_NUMBER")
        or _local_secret("KOTAK_MOBILE_NUMBER")
    )
    ucc = args.ucc or os.getenv("KOTAK_UCC") or _local_secret("KOTAK_UCC")
    totp = args.totp or os.getenv("KOTAK_TOTP") or _local_secret("KOTAK_TOTP")
    mpin = args.mpin or os.getenv("KOTAK_MPIN") or _local_secret("KOTAK_MPIN")

    if mobile_number and ucc and not args.no_prompt and sys.stdin.isatty():
        if not totp:
            totp = getpass("Kotak TOTP: ")
        if not mpin:
            mpin = getpass("Kotak MPIN: ")

    return KotakSessionConfig(
        mobile_number=mobile_number,
        ucc=ucc,
        totp=totp,
        mpin=mpin,
    )


def main() -> None:
    args = parse_args()
    config = MarketDataConfig(
        provider=MarketDataProviderName.KOTAK,
        instrument_file=None,
        api_key=args.api_key,
        access_token=args.access_token or os.getenv("KOTAK_ACCESS_TOKEN"),
        base_url=args.base_url,
        instrument_map=_parse_instrument_map(args.instrument_map),
    )
    report = KotakHealthChecker(
        config=config,
        symbols=parse_watchlist(args.symbols),
        session_config=_session_config(args),
        scrip_searches=_parse_scrip_searches(args.search_scrip),
        index_stream_probes=_parse_stream_probes(
            args.probe_index_stream,
            "--probe-index-stream",
        ),
        scrip_stream_probes=_parse_stream_probes(
            args.probe_scrip_stream,
            "--probe-scrip-stream",
        ),
        stream_timeout_seconds=args.stream_timeout,
    ).run()
    print(report.to_text())


if __name__ == "__main__":
    main()
