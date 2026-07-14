from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import Decimal
import json
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class DeltaProductMetadata:
    product_id: int
    symbol: str
    state: str
    tick_size: Decimal
    contract_value: Decimal
    minimum_order_size: int
    maximum_order_size: int | None
    contract_type: str
    settlement_asset: str | None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["tick_size"] = str(self.tick_size)
        payload["contract_value"] = str(self.contract_value)
        payload["min_order_size"] = self.minimum_order_size
        payload["trading_status"] = self.state
        return payload


class DeltaProductCatalog:
    def __init__(self, products: list[DeltaProductMetadata]) -> None:
        self.by_id = {row.product_id: row for row in products}
        self.by_symbol = {row.symbol: row for row in products}

    @classmethod
    def from_response(cls, response: dict[str, Any]) -> "DeltaProductCatalog":
        raw = response.get("result") or response.get("products") or []
        if isinstance(raw, dict):
            raw = raw.get("products") or raw.get("data") or []
        products = []
        for row in raw if isinstance(raw, list) else []:
            if not isinstance(row, dict) or row.get("id") is None or not row.get("symbol"):
                continue
            products.append(
                DeltaProductMetadata(
                    product_id=int(row["id"]),
                    symbol=str(row["symbol"]),
                    state=str(row.get("state") or row.get("status") or "unknown").lower(),
                    tick_size=Decimal(str(row.get("tick_size") or row.get("price_tick_size") or "0")),
                    contract_value=Decimal(str(row.get("contract_value") or row.get("contract_size") or "1")),
                    minimum_order_size=int(row.get("minimum_order_size") or row.get("min_size") or 1),
                    maximum_order_size=int(row["maximum_order_size"]) if row.get("maximum_order_size") is not None else None,
                    contract_type=str(row.get("contract_type") or row.get("product_type") or "unknown"),
                    settlement_asset=(str((row.get("settling_asset") or {}).get("symbol")) if isinstance(row.get("settling_asset"), dict) else str(row.get("settlement_asset")) if row.get("settlement_asset") else None),
                )
            )
        if not products:
            raise ValueError("Delta product response contained no usable products.")
        return cls(products)

    def require_tradable(self, product_id: int, symbol: str, size: int) -> DeltaProductMetadata:
        product = self.by_id.get(int(product_id))
        if product is None:
            raise ValueError(f"Unknown Delta product_id: {product_id}.")
        if product.symbol != symbol:
            raise ValueError(f"Delta symbol/product mismatch: {symbol}/{product_id}.")
        if product.state not in {"live", "active", "open"}:
            raise ValueError(f"Delta product is not live: {symbol} ({product.state}).")
        if int(size) < product.minimum_order_size:
            raise ValueError(f"Order size is below Delta minimum for {symbol}.")
        if product.maximum_order_size is not None and int(size) > product.maximum_order_size:
            raise ValueError(f"Order size exceeds Delta maximum for {symbol}.")
        return product

    @staticmethod
    def validate_price(product: DeltaProductMetadata, price: float | None) -> None:
        if price is None:
            return
        value = Decimal(str(price))
        if value <= 0:
            raise ValueError("Order price must be positive.")
        if product.tick_size > 0 and value % product.tick_size != 0:
            raise ValueError(f"Order price does not align to tick size {product.tick_size}.")


class DeltaProductCatalogStore:
    def __init__(self, file_path: str = "data/delta_product_catalog.json") -> None:
        self.file_path = Path(file_path)

    def save(self, catalog: DeltaProductCatalog) -> dict[str, Any]:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": "delta_product_catalog.v1",
            "products": [
                row.to_dict()
                for row in sorted(catalog.by_id.values(), key=lambda product: product.product_id)
            ],
        }
        temp = self.file_path.with_suffix(self.file_path.suffix + ".tmp")
        temp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temp.replace(self.file_path)
        return payload

    def load(self) -> DeltaProductCatalog:
        payload = json.loads(self.file_path.read_text(encoding="utf-8-sig"))
        if payload.get("schema_version") != "delta_product_catalog.v1":
            raise ValueError("Unsupported Delta product catalog schema.")
        return DeltaProductCatalog([
            DeltaProductMetadata(
                product_id=int(row["product_id"]),
                symbol=str(row["symbol"]),
                state=str(row.get("state") or row.get("trading_status") or "unknown"),
                tick_size=Decimal(str(row["tick_size"])),
                contract_value=Decimal(str(row["contract_value"])),
                minimum_order_size=int(row.get("minimum_order_size") or row.get("min_order_size") or 1),
                maximum_order_size=(
                    int(row["maximum_order_size"])
                    if row.get("maximum_order_size") is not None
                    else None
                ),
                contract_type=str(row.get("contract_type") or "unknown"),
                settlement_asset=(
                    str(row["settlement_asset"])
                    if row.get("settlement_asset") is not None
                    else None
                ),
            )
            for row in payload.get("products") or []
        ])

    def refresh(self, response: dict[str, Any]) -> DeltaProductCatalog:
        catalog = DeltaProductCatalog.from_response(response)
        self.save(catalog)
        return catalog
