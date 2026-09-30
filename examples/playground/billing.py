from dataclasses import dataclass
from functools import cache


# @lock
@dataclass
class Invoice:
    subtotal: float
    tax_rate: float

    def tax(self) -> float:
        return round(self.subtotal * self.tax_rate, 2)

    def total(self) -> float:
        return round(self.subtotal + self.tax(), 2)


# @lock
@cache
def tax_rate_for(region: str) -> float:
    rates = {"MI": 0.06, "CA": 0.0725, "NY": 0.04}
    return rates.get(region, 0.0)


def format_invoice(invoice: Invoice) -> str:
    return f"subtotal {invoice.subtotal:.2f} + tax {invoice.tax():.2f} = {invoice.total():.2f}"


def apply_discount(subtotal: float, percent: float) -> float:
    # @lock-start discount-cap
    percent = min(percent, 50.0)
    # @lock-end
    return round(subtotal * (1 - percent / 100), 2)
