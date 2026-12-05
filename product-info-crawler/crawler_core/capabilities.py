from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional


@dataclass(frozen=True)
class InventoryProvider:
    brand_id: str
    needs_browser: bool
    fetch: Callable[[object, str], list[str]]
    preflight_hint: str
    manages_retries: bool = False


def get_inventory_provider(brand_id: str) -> Optional[InventoryProvider]:
    if brand_id == "dior":
        from utils.dior_stock_api import fetch_stores_with_stock_via_driver

        return InventoryProvider(
            brand_id="dior",
            needs_browser=False,
            fetch=fetch_stores_with_stock_via_driver,
            preflight_hint="네트워크 연결과 Dior API 상태를 확인하세요.",
            manages_retries=True,
        )
    return None


def inventory_brand_ids() -> frozenset[str]:
    """Brands with a manual checklist or an automatic inventory provider."""
    return frozenset({"lv", "dior"})
