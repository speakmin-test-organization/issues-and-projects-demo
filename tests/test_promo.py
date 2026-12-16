import pytest

from brewline.promo import apply_promo


def test_percent_promo():
    assert apply_promo(1000, "welcome10") == 900


def test_unknown_code():
    with pytest.raises(KeyError):
        apply_promo(1000, "NOPE")
