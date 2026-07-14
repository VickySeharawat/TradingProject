"""Validation and backtest route contracts for the app API boundary."""

VALIDATION_ROUTES = [
    "POST /api/strategies/{strategy_id}/backtest",
    "POST /api/strategies/{strategy_id}/walk-forward",
    "POST /api/strategies/{strategy_id}/replay",
    "POST /api/strategies/{strategy_id}/compare",
    "GET /api/strategies/{strategy_id}/validation-report",
]

__all__ = ["VALIDATION_ROUTES"]
