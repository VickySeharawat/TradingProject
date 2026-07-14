from __future__ import annotations

import argparse
from getpass import getpass
import os
from pathlib import Path
import sys
from threading import Event


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.config import MarketDataConfig, MarketDataProviderName, _local_secret
from trading_ai.kotak_health import _has_kotak_error, _normalize_mobile_number


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Probe Kotak WebSocket index feeds.")
    parser.add_argument("--totp", default=None)
    parser.add_argument("--timeout", type=float, default=10.0)
    parser.add_argument(
        "--instrument",
        action="append",
        default=[],
        help="Kotak instrument token, e.g. nse_cm:26009. Can be repeated.",
    )
    return parser.parse_args()


def _secret(name: str) -> str | None:
    return os.getenv(name) or _local_secret(name)


def main() -> None:
    args = parse_args()
    totp = args.totp or os.getenv("KOTAK_TOTP")
    if not totp and sys.stdin.isatty():
        totp = getpass("Kotak TOTP: ")

    instruments = args.instrument or ["nse_cm:26000", "nse_cm:26009", "nse_cm:26037"]
    instrument_tokens = []
    for instrument in instruments:
        exchange_segment, instrument_token = instrument.split(":", maxsplit=1)
        instrument_tokens.append(
            {
                "exchange_segment": exchange_segment,
                "instrument_token": instrument_token,
            }
        )

    from neo_api_client import NeoAPI

    client = NeoAPI(
        environment="prod",
        consumer_key=MarketDataConfig(
            provider=MarketDataProviderName.KOTAK
        ).resolved_api_key(),
    )
    login_response = client.totp_login(
        mobile_number=_normalize_mobile_number(_secret("KOTAK_MOBILE_NUMBER")),
        ucc=_secret("KOTAK_UCC"),
        totp=totp,
    )
    if _has_kotak_error(login_response):
        raise ValueError(f"Kotak TOTP login failed: {login_response}")

    validate_response = client.totp_validate(mpin=_secret("KOTAK_MPIN"))
    if _has_kotak_error(validate_response):
        raise ValueError(f"Kotak MPIN validation failed: {validate_response}")

    received = Event()
    opened = Event()

    def on_message(message):
        print(f"Kotak WebSocket message: {message}", flush=True)
        received.set()

    client.on_message = on_message
    client.on_error = lambda error: print(f"Kotak WebSocket error: {error}", flush=True)
    client.on_close = lambda message: print(f"Kotak WebSocket closed: {message}", flush=True)
    def on_open(message):
        print(f"Kotak WebSocket opened: {message}", flush=True)
        opened.set()

    client.on_open = on_open
    client.subscribe(instrument_tokens=instrument_tokens, isIndex=True)

    if not received.wait(args.timeout):
        if opened.is_set():
            print(
                "Kotak WebSocket transport is ready. "
                f"No index tick arrived within {args.timeout:.1f} seconds.",
                flush=True,
            )
            os._exit(0)
        print(
            f"Kotak WebSocket did not open within {args.timeout:.1f} seconds.",
            flush=True,
        )
        os._exit(1)
    os._exit(0)


if __name__ == "__main__":
    main()
