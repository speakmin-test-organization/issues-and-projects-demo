import pytest

from brewline.cart import Cart


def test_add_accumulates_quantity():
    cart = Cart()
    cart.add("LAT")
    cart.add("LAT", 2)
    assert cart.lines == {"LAT": 3}


def test_remove_never_goes_below_zero():
    cart = Cart()
    cart.add("ESP", 2)
    cart.remove("ESP", 5)
    assert cart.lines == {}


def test_add_unknown_sku_raises():
    with pytest.raises(KeyError):
        Cart().add("NOPE")


def test_tax_rounds_to_the_nearest_cent():
    cart = Cart()
    cart.add("ESP")  # $2.75
    cart.add("LAT")  # $4.50 -> subtotal $7.25, tax 59.8125c
    assert cart.tax_cents() == 60
    assert cart.total_cents() == 785


def test_subtotal_and_total_include_tax():
    cart = Cart()
    cart.add("LAT", 2)  # 2 x $4.50
    assert cart.subtotal_cents() == 900
    assert cart.total_cents() == cart.subtotal_cents() + cart.tax_cents()
