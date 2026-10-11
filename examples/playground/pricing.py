from billing import tax_rate_for


# @lock signature
def price_with_tax(subtotal: float, region: str = "MI") -> float:
    """The public API: callers depend on this signature. The body may change."""
    return round(subtotal * (1 + tax_rate_for(region)), 2)


# @lock signature
class PriceList:
    def __init__(self, prices: dict[str, float]):
        self.prices = prices

    def lookup(self, sku: str) -> float:
        return self.prices[sku]
