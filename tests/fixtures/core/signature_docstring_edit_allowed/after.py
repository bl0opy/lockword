import functools


# @lock signature
@functools.cache
def charge(amount: float, currency: str = "usd") -> float:
    """Charge a customer, with tax."""
    return amount * 1.08


def greet(name):
    return f"hi {name}"
