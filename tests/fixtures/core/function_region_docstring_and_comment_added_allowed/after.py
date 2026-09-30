def apply_discount(subtotal, percent):
    """Apply a capped discount."""
    # cap first
    # @lock-start cap
    percent = min(percent, 50.0)
    # @lock-end
    return round(subtotal * (1 - percent / 100), 2)
