from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional


@dataclass(frozen=True)
class MenuItem:
    sku: str
    name: str
    price_cents: int
    category: str


MENU = [
    MenuItem("ESP", "Espresso", 275, "hot"),
    MenuItem("LAT", "Latte", 450, "hot"),
    MenuItem("CAP", "Cappuccino", 425, "hot"),
    MenuItem("CLD", "Cold Brew", 425, "iced"),
    MenuItem("ICL", "Iced Latte", 475, "iced"),
    MenuItem("CRS", "Croissant", 350, "bakery"),
    MenuItem("MUF", "Blueberry Muffin", 325, "bakery"),
]


def list_menu(category: Optional[str] = None) -> List[MenuItem]:
    """Return every menu item, or only the items in `category`."""
    if category is None:
        return list(MENU)
    return [item for item in MENU if item.category == category]


def find_item(sku: str) -> MenuItem:
    for item in MENU:
        if item.sku == sku:
            return item
    raise KeyError(f"Unknown SKU: {sku}")
