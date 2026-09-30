def outer():
    def inner():
        # @lock-start r
        x = 1
        # @lock-end
        return x
    return inner
