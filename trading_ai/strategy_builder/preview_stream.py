from __future__ import annotations

from typing import Any


def preview_stream_payload(
    preview: dict[str, Any],
    *,
    strategy_id: str,
    symbol: str,
    source: str,
) -> dict[str, Any]:
    groups = preview.get("groups") or []
    rules: list[dict[str, Any]] = []
    for group in groups:
        if isinstance(group, dict):
            for rule in group.get("rules") or []:
                if isinstance(rule, dict):
                    rules.append(rule)

    payload = dict(preview)
    payload.update(
        {
            "strategy_id": strategy_id,
            "symbol": symbol,
            "score": preview.get("score", preview.get("strategy_score")),
            "rules": rules,
            "stream": {
                "source": source,
                "symbol": symbol,
                "read_only": True,
                "live_execution": "blocked",
            },
        }
    )
    return payload
