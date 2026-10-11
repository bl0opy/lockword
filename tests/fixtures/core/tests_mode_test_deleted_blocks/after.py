import pytest

# @lock tests


@pytest.fixture
def prices():
    return {"basic": 10}


def helper(x):
    return x * 2


class TestCharge:
    def test_tax(self):
        assert round(10 * 1.08, 2) == 10.8

    def make_amount(self):
        return 10
