"""Strategy and preview route contracts for the app API boundary."""

STRATEGY_ROUTES = [
    "GET /api/strategies",
    "POST /api/strategies",
    "GET /api/strategies/{strategy_id}",
    "PUT /api/strategies/{strategy_id}",
    "POST /api/strategies/{strategy_id}/clone",
    "POST /api/strategies/{strategy_id}/archive",
    "POST /api/strategies/{strategy_id}/activate",
    "GET /api/strategy-templates",
    "POST /api/strategy-templates/apply",
]

PREVIEW_ROUTES = [
    "POST /api/strategies/{strategy_id}/preview",
    "GET /api/strategies/{strategy_id}/preview/live",
    "SSE /api/strategies/{strategy_id}/preview/events",
    "WS /ws/strategies/{strategy_id}/preview",
]

__all__ = ["PREVIEW_ROUTES", "STRATEGY_ROUTES"]
