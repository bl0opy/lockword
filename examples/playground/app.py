import sys

# @lock-start settings
API_URL = "https://api.example.com"
TIMEOUT_SECONDS = 10
MAX_RETRIES = 3
# @lock-end


# @lock
def parse_config(text: str) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in text.splitlines() if "=" in line)
    return {key.strip(): value.strip() for key, value in pairs}


def greet(name: str) -> str:
    return f"hello {name}"


class Client:
    def __init__(self, base_url: str = API_URL):
        self.base_url = base_url

    # @lock
    def build_url(self, path: str) -> str:
        return f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"

    def describe(self) -> str:
        return f"Client({self.base_url})"


def main() -> None:
    config = parse_config("name = world\n")
    print(greet(config["name"]))
    print(Client().build_url(sys.argv[1] if len(sys.argv) > 1 else "status"))


if __name__ == "__main__":
    main()
