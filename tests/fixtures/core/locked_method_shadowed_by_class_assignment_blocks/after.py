class A:
    # @lock
    def send(self):
        return 1

    send = staticmethod(lambda: 2)
