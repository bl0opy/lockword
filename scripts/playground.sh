#!/bin/sh
# Build a git repo with agentlock set up, from examples/playground.
#
# Usage:
#   scripts/playground.sh                 create ./playground in the agentlock repo
#   scripts/playground.sh --reset         delete ./playground (unsealing first) and rebuild it
#   scripts/playground.sh <destination>   create it somewhere else
set -eu

repo_root="$(cd "$(dirname "$0")/.." && pwd)"
source_dir="$repo_root/examples/playground"

reset=false
if [ "${1:-}" = "--reset" ]; then
    reset=true
    shift
fi
dest="${1:-$repo_root/playground}"

if ! command -v agentlock >/dev/null 2>&1; then
    echo "agentlock is not on PATH. Install it first: pipx install -e $repo_root" >&2
    exit 1
fi

if [ -e "$dest" ] && [ -n "$(ls -A "$dest" 2>/dev/null)" ]; then
    if [ "$reset" = false ]; then
        echo "$dest already exists. Use --reset to delete and rebuild it." >&2
        exit 1
    fi

    # a sealed lockfile can't be deleted, so unseal it first
    if ls -lO "$dest/.agentlock.json" 2>/dev/null | grep -q schg; then
        (cd "$dest" && agentlock unseal)
    fi
    rm -rf "$dest"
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
