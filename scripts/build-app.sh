#!/bin/sh
# Compile lockword into a standalone native app: build/app/lockword.dist/lockword
# No Python source or bytecode ships; docstrings are stripped. Run on each target platform
# (macOS arm64, macOS x86_64, Linux): Nuitka doesn't cross-compile.
set -eu
cd "$(dirname "$0")/.."
python -m pip install -q -e . nuitka
python -m nuitka \
  --standalone \
  --assume-yes-for-downloads \
  --python-flag=no_docstrings \
  --python-flag=no_asserts \
  --include-package=lockword \
  --include-package=tree_sitter \
  --include-package=tree_sitter_python \
  --nofollow-import-to=pytest \
  --output-dir=build/app \
  --output-filename=lockword \
  --quiet \
  packaging/entry.py
rm -rf build/app/lockword.dist && mv build/app/entry.dist build/app/lockword.dist
echo "built build/app/lockword.dist/lockword ($(du -sh build/app/lockword.dist | cut -f1))"
