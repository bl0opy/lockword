#!/bin/sh
# Create a throwaway git repo with agentlock set up, from examples/playground.
# Usage: scripts/playground.sh [destination]   (default: a new temp directory)
set -eu

if ! command -v agentlock >/dev/null 2>&1; then
    echo "agentlock is not on PATH. Install it first: pipx install -e <path-to-agentlock>" >&2
    exit 1
fi

source_dir="$(cd "$(dirname "$0")/../examples/playground" && pwd)"
dest="${1:-$(mktemp -d)/agentlock-playground}"

if [ -e "$dest" ] && [ -n "$(ls -A "$dest" 2>/dev/null)" ]; then
    echo "$dest already exists and isn't empty" >&2
    exit 1
fi

mkdir -p "$dest"
cp "$source_dir"/*.py "$source_dir"/TRY.md "$dest"/
cd "$dest"

git init -q
agentlock init
git add -A
git commit -q -m "playground"

echo
echo "playground ready: $dest"
echo "next: cd $dest && cat TRY.md"
