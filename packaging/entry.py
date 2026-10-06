import sys


def main() -> None:
    # Hooks run on every agent tool call: dispatch them before importing the CLI framework.
    if len(sys.argv) > 1 and sys.argv[1] == "hook":
        from lockword.hook import main as hook_main

        sys.exit(hook_main(sys.argv[2:]))
    from lockword.cli import app

    app(prog_name="lockword")


if __name__ == "__main__":
    main()
