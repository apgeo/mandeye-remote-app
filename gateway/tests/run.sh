#!/bin/sh
# All gateway checks with the package versions of both Raspberry Pi OS releases, side by side.
export PATH="$PATH:$HOME/.local/bin"
cd "$(dirname "$0")/.." || exit 1
one() { PYTHONPATH=.:tests uv run -q --no-project -p "$2" --with "aiohttp==$3,pyzmq==$4,pyyaml,jsonschema,openapi-spec-validator,rko_lio==0.4.3,numpy==2.4.6" \
  python -W ignore -m unittest discover -s tests >".tests-$1.log" 2>&1 && echo "PASS $1: $(grep ^Ran ".tests-$1.log")" || { echo "FAIL $1"; tail -40 ".tests-$1.log"; return 1; }; }
one bookworm 3.11 3.8.4 24.0.1 & a=$!
one trixie 3.13 3.11.16 26.4.0 & b=$!
wait $a; ra=$?; wait $b; rb=$?
exit $((ra + rb))
