import pytest

from brewline.menu import find_item, list_menu


def test_list_menu_returns_everything_by_default():
    assert len(list_menu()) == 7


def test_list_menu_filters_by_category():
    assert {item.category for item in list_menu("iced")} == {"iced"}


def test_find_item_by_sku():
    assert find_item("LAT").name == "Latte"


def test_find_item_unknown_sku():
    with pytest.raises(KeyError):
        find_item("NOPE")
