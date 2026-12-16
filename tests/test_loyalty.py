import pytest

from brewline.loyalty import LoyaltyAccount, points_for_order


def test_ten_points_per_dollar():
    assert points_for_order(1000) == 100


def test_points_round_down():
    assert points_for_order(199) == 19


def test_negative_totals_are_rejected():
    with pytest.raises(ValueError):
        points_for_order(-1)


def test_earn_updates_balance():
    account = LoyaltyAccount()
    assert account.earn(785) == 78
    assert account.balance == 78
