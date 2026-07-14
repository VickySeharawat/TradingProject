from __future__ import annotations

import argparse
import json
from urllib.request import Request, urlopen


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inspect the localhost Delta public stream cache.")
    parser.add_argument(
        "command",
        choices=[
            "health",
            "quotes",
            "dashboard",
            "runner",
            "runner-start",
            "runner-stop",
            "shutdown",
        ],
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8766")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    post_commands = {"runner-start", "runner-stop", "shutdown"}
    path = f"/{args.command.replace('-', '/')}"
    request = Request(
        args.base_url.rstrip("/") + path,
        data=b"{}" if args.command in post_commands else None,
        headers={"Content-Type": "application/json"},
        method="POST" if args.command in post_commands else "GET",
    )
    with urlopen(request, timeout=5) as response:
        print(json.dumps(json.loads(response.read().decode("utf-8")), indent=2))


if __name__ == "__main__":
    main()
