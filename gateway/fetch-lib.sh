#!/bin/sh
# Fetches what the trajectory needs (numpy, and the core of RKO-LIO without its command line) into lib/.
# usage: fetch-lib.sh 311|313 x86_64|aarch64      (Python of Bookworm is 3.11, of Trixie 3.13)
set -eu
export PATH="$PATH:$HOME/.local/bin"
out=$(cd "$(dirname "$0")" && pwd)/lib/cp$1-$2
[ ! -d "$out" ] || { echo "$out exists"; exit 0; }
tmp=$(mktemp -d)
uvx -q pip download -q --no-deps --only-binary=:all: --python-version "$1" --platform "manylinux_2_28_$2" --platform "manylinux_2_27_$2" --platform "manylinux2014_$2" \
  -d "$tmp" rko_lio==0.4.3 numpy==2.4.6
mkdir -p "$out"
for w in "$tmp"/*.whl; do python3 -I -m zipfile -e "$w" "$out"; done
find "$out/rko_lio" -name "*.py" -delete; : > "$out/rko_lio/__init__.py"  # its Python part needs many more packages
echo "$out: $(du -sh "$out" | cut -f1)"
