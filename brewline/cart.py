from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict

from .menu import find_item

TAX_RATE = Decimal("0.0825")


@dataclass
class Cart:
    lines: Dict[str, int] = field(default_factory=dict)

    def add(self, sku: str, qty: int = 1) -> None:
        find_item(sku)  # raises KeyError for unknown SKUs
        if qty < 1:
            raise ValueError("qty must be at least 1")
        self.lines[sku] = self.lines.get(sku, 0) + qty

    def remove(self, sku: str, qty: int = 1) -> None:
        if sku not in self.lines:
            return
        remaining = self.lines[sku] - qty
        if remaining > 0:
            self.lines[sku] = remaining
        else:
            del self.lines[sku]

    def item_count(self) -> int:
        return sum(self.lines.values())

    def subtotal_cents(self) -> int:
        return sum(find_item(sku).price_cents * qty for sku, qty in self.lines.items())

    def tax_cents(self) -> int:
        tax = Decimal(self.subtotal_cents()) * TAX_RATE
        return int(tax.quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    def total_cents(self) -> int:
        return self.subtotal_cents() + self.tax_cents()

    def receipt(self) -> dict:
        count = self.item_count()
        return {
            "items": count,
            "subtotal_cents": self.subtotal_cents(),
            "tax_cents": self.tax_cents(),
            "total_cents": self.total_cents(),
            "avg_item_cents": self.total_cents() // count,
        }
