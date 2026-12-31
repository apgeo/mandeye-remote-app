#!/bin/sh
# Build branches of mandeye_controller in the mandeye-builder image.
# usage: build-controller.sh CHECKOUT OUT_DIR KIND BRANCH...
# KIND: gcc | clang   strict builds of both profiles, as in the project's own CI
#       tsan          thread-sanitizer build (Pi 5 profile)
#       deb           arm64 Debian packages, every hardware profile
set -e
here=$(cd "$(dirname "$0")" && pwd)
src=$(cd "$1" && pwd); mkdir -p "$2"; out=$(cd "$2" && pwd); kind=$3; shift 3
common=$(cd "$src" && cd "$(git rev-parse --git-common-dir)" && pwd)
image=mandeye-builder; [ "$kind" != deb ] || image=mandeye-builder-arm64
docker run --rm --cpus "${CPUS:-12}" -v "$src:$src:ro" -v "$(dirname "$common"):$(dirname "$common"):ro" -v "$here:/sim:ro" -v "$out:/out" \
  -v mandeye-build:/b -e SRC="$src" -e SUB="$(dirname "$common")" -e KIND="$kind" -e OWNER="$(id -u):$(id -g)" "$image" sh /sim/build-inside.sh "$@"
