import os

# @lock
def parse_config(text):
    # tweak
    return dict(line.split("=") for line in text.splitlines())


def greet(name):
    return f"hello {name}"


class Client:
    # @lock
    def send(self):
        return 1

    def close(self):
        return 2


# @lock-start db
HOST = "prod"
# @lock-end
