import functools


# @lock signature
@functools.cache
def charge(amount: float, currency: str = "usd") -> float:
    """Charge a customer."""
    return amount * 1.08


def greet(name):
    return f"hi {name}"


def charge(amount):
    return amount
