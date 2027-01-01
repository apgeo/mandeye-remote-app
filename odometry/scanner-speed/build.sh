#!/bin/sh
# Builds the speed test for the scanner (64 bit Raspberry Pi OS, Bookworm or newer) in the image mandeye-builder-arm64.
# usage: build.sh [arm64|amd64]      the result is dist/scanner-speed-arm64.tar.gz; amd64 is for trying it on a PC
set -eu
arch=${1:-arm64}
here=$(cd "$(dirname "$0")" && pwd); top=$(cd "$here/../.." && pwd)
name=scanner-speed-$arch
out=$top/dist/$name; rm -rf "$out"; mkdir -p "$out"
"$top/odometry/build-tool.sh" "$arch" "$out"
cp "$here/run.sh" "$here/README.txt" "$out/"
cp "$top/LICENSE" "$out/"
{ git -C "$top" describe --always --dirty; sed -n 's/^one hdmapping [^ ]* \([0-9a-f]*\).*/HDMapping \1/p' "$top/odometry/fetch.sh"; } > "$out/VERSION"
tar -C "$top/dist" -czf "$top/dist/$name.tar.gz" "$name"
ls -l "$top/dist/$name.tar.gz"
