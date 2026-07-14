from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trading_ai.execution_engine.delta_client import DeltaClientConfig, DeltaRestClient
from trading_ai.execution_engine.delta_product_catalog import DeltaProductCatalog, DeltaProductCatalogStore
from trading_ai.execution_engine.testnet_validation import TestnetValidationStore


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify authenticated Delta testnet access without placing orders.")
    parser.add_argument("--base-url", required=True, help="Authoritative Delta testnet REST base URL.")
    parser.add_argument("--report-file", default="data/strategy_builder/testnet_validation.json")
    parser.add_argument("--product-cache-file", default="data/delta_product_catalog.json")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    api_key = os.getenv("DELTA_API_KEY", "")
    api_secret = os.getenv("DELTA_API_SECRET", "")
    if not api_key or not api_secret:
        raise SystemExit("DELTA_API_KEY and DELTA_API_SECRET are required in the environment.")
    client = DeltaRestClient(
        DeltaClientConfig(
            api_key=api_key,
            api_secret=api_secret,
            base_url=args.base_url,
            environment="testnet",
        )
    )
    products = DeltaProductCatalog.from_response(client.get_products())
    DeltaProductCatalogStore(args.product_cache_file).save(products)
    positions = client.get_positions()
    report = TestnetValidationStore(args.report_file).initialize(
        base_url=args.base_url,
        authenticated=True,
    )
    print(json.dumps({
        "status": "authenticated",
        "environment": "testnet",
        "products": len(products.by_id),
        "product_cache_file": args.product_cache_file,
        "positions_response_ok": isinstance(positions, dict),
        "remaining_lifecycle_checks": report["missing_checks"],
    }, indent=2))


if __name__ == "__main__":
    main()
