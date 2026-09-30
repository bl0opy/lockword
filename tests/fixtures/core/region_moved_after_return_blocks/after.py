def apply_discount(subtotal, percent):
    return round(subtotal * (1 - percent / 100), 2)
    # @lock-start cap
    percent = min(percent, 50.0)
    # @lock-end
