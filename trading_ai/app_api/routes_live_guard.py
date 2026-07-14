"""Deployment and live-guard route contracts for the app API boundary."""

DEPLOYMENT_ROUTES = [
    "GET /api/strategies/{strategy_id}/paper",
    "POST /api/strategies/{strategy_id}/paper/start",
    "POST /api/strategies/{strategy_id}/paper/stop",
    "GET /api/strategies/{strategy_id}/testnet",
    "POST /api/strategies/{strategy_id}/testnet/start",
    "POST /api/strategies/{strategy_id}/testnet/init",
    "POST /api/live-guard/kill-switch",
    "POST /api/live-guard/operator-approval",
    "POST /api/live-guard/heartbeat",
]

__all__ = ["DEPLOYMENT_ROUTES"]
