from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen


class JsonlCryptoIntelligenceStore:
    def __init__(self, file_path: str) -> None:
        self.file_path = Path(file_path)

    def append_new(self, observations: list[dict[str, Any]]) -> int:
        existing = {
            (str(row["symbol"]), str(row["captured_at"]))
            for row in self.read_all()
        }
        rows = [
            row
            for row in observations
            if (str(row["symbol"]), str(row["captured_at"])) not in existing
        ]
        if not rows:
            return 0
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self.file_path.open("a", encoding="utf-8") as observation_file:
            for row in rows:
                observation_file.write(json.dumps(row, sort_keys=True) + "\n")
        return len(rows)

    def read_all(self) -> list[dict[str, Any]]:
        if not self.file_path.exists():
            return []
        with self.file_path.open("r", encoding="utf-8") as observation_file:
            return [json.loads(line) for line in observation_file if line.strip()]


def capture_crypto_intelligence(
    *,
    service_url: str,
    store: JsonlCryptoIntelligenceStore,
) -> dict[str, Any]:
    request = Request(f"{service_url.rstrip('/')}/dashboard", method="GET")
    with urlopen(request, timeout=2.0) as response:
        dashboard = json.loads(response.read().decode("utf-8"))
    observations = [
        {
            "symbol": symbol,
            "captured_at": item["captured_at"],
            "features": item.get("features", {}),
            "advisory_signals": item.get("advisory_signals", []),
        }
        for symbol, item in sorted(dashboard.get("intelligence", {}).items())
        if item.get("captured_at")
    ]
    return {
        "received": len(observations),
        "appended": store.append_new(observations),
        "observation_file": str(store.file_path),
    }
