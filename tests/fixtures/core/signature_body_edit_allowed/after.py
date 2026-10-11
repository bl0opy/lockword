import functools


# @lock signature
@functools.cache
def charge(amount: float, currency: str = "usd") -> float:
    """Charge a customer."""
    return round(amount * 1.10, 2)


def greet(name):
    return f"hi {name}"
