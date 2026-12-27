#!/bin/sh
# Builds the web page into gateway/web, from where the gateway serves it.
set -eu
cd "$(dirname "$0")"
out=../gateway/web
rm -rf dist
EXPO_NO_TELEMETRY=1 CI=1 npx expo export --platform web --output-dir dist
rm -f dist/metadata.json
find dist -type f \( -name '*.js' -o -name '*.html' \) -exec gzip -9 -k -n {} +
rm -rf "$out"; mv dist "$out"
du -sh "$out"
