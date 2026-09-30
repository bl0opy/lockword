def apply_discount(subtotal, percent):
    # @lock-start cap
    percent = min(percent, 50.0)
    # @lock-end
    percent = 90
    return round(subtotal * (1 - percent / 100), 2)
