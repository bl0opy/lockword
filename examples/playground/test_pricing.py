import pytest

from pricing import PriceList, price_with_tax

# @lock tests


@pytest.fixture
def prices():
    return PriceList({"basic": 10.0, "pro": 25.0})


def test_michigan_tax():
    assert price_with_tax(100.0, "MI") == 106.0


def test_unknown_region_is_tax_free():
    assert price_with_tax(100.0, "ZZ") == 100.0


class TestPriceList:
    def test_lookup(self, prices):
        assert prices.lookup("pro") == 25.0
