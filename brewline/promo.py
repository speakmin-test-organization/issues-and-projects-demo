from __future__ import annotations

# code -> (kind, value). Only percentage discounts are supported so far.
PROMOS = {
    "WELCOME10": ("percent", 10),
    "FREESHOT": ("fixed", 75),
}


def apply_promo(subtotal_cents: int, code: str) -> int:
    """Return the discounted subtotal in cents."""
    kind, value = PROMOS[code.upper()]
    if kind == "percent":
        return subtotal_cents - subtotal_cents * value // 100
    # TODO(#17): fixed-amount promos, expiry dates and stacking rules
    raise NotImplementedError(f"{kind} promos are not implemented yet")
