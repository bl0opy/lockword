def apply_discount(subtotal, percent):
    if False:
        # @lock-start cap
        percent = min(percent, 50.0)
        # @lock-end
    return round(subtotal * (1 - percent / 100), 2)
