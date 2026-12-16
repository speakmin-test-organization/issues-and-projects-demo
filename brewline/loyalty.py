from __future__ import annotations

from dataclasses import dataclass

POINTS_PER_DOLLAR = 10


def points_for_order(total_cents: int) -> int:
    """Whole points earned for an order total (10 points per dollar, rounded down)."""
    if total_cents < 0:
        raise ValueError("total_cents must not be negative")
    return total_cents * POINTS_PER_DOLLAR // 100


@dataclass
class LoyaltyAccount:
    balance: int = 0

    def earn(self, total_cents: int) -> int:
        points = points_for_order(total_cents)
        self.balance += points
        return points
