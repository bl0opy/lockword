import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "openrouter/free"


def load_env(path: Path = Path(__file__).parent / ".env") -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def stream_chat(messages: list[dict], api_key: str, model: str):
    body = json.dumps({"model": model, "messages": messages, "stream": True}).encode()
    request = urllib.request.Request(
        API_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "X-Title": "agentlock",
        },
    )
    with urllib.request.urlopen(request) as response:
        for raw in response:
            line = raw.decode().strip()
            if not line.startswith("data: "):
                continue
            data = line.removeprefix("data: ")
            if data == "[DONE]":
                break
            chunk = json.loads(data)
            if "error" in chunk:
                raise RuntimeError(chunk["error"].get("message", chunk["error"]))
            delta = chunk["choices"][0]["delta"].get("content")
            if delta:
                yield delta


def main() -> None:
    load_env()
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        sys.exit("OPENROUTER_API_KEY not set (add it to .env)")
    model = os.environ.get("OPENROUTER_MODEL", DEFAULT_MODEL)

    messages = [{"role": "system", "content": "You are a helpful assistant."}]
    print(f"chatting with {model} — ctrl+c or 'exit' to quit\n")

    while True:
        try:
            user_input = input("you › ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if user_input.lower() in {"exit", "quit"}:
            break
        if not user_input:
            continue

        messages.append({"role": "user", "content": user_input})
        print("ai  › ", end="", flush=True)
        reply = ""
        try:
            for token in stream_chat(messages, api_key, model):
                print(token, end="", flush=True)
                reply += token
        except urllib.error.HTTPError as e:
            print(f"\n[error {e.code}] {e.read().decode()}")
            messages.pop()
            continue
        except (urllib.error.URLError, RuntimeError) as e:
            print(f"\n[error] {e}")
            messages.pop()
            continue
        print("\n")
        messages.append({"role": "assistant", "content": reply})


if __name__ == "__main__":
    main()
