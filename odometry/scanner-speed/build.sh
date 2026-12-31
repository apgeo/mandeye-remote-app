#!/bin/sh
# Builds the speed test for the scanner (64 bit Raspberry Pi OS, Bookworm or newer) in the image mandeye-builder-arm64.
# usage: build.sh [arm64|amd64]      the result is dist/scanner-speed-arm64.tar.gz; amd64 is for trying it on a PC
set -eu
arch=${1:-arm64}
here=$(cd "$(dirname "$0")" && pwd); top=$(cd "$here/../.." && pwd)
sh "$top/odometry/fetch.sh"
name=scanner-speed-$arch
out=$top/dist/$name; rm -rf "$out"; mkdir -p "$out"
[ "$arch" = arm64 ] && tools="-DCMAKE_TOOLCHAIN_FILE=/src/simulator/arm64.cmake" || tools=
docker run --rm --cpus "${CPUS:-8}" -v "$top:/src:ro" -v "$out:/out" -e OWNER="$(id -u):$(id -g)" mandeye-builder-arm64 sh -c "
  set -e
  mkdir /b && cp -r /src/odometry /b/odometry # fetch.sh wants to write beside the sources
  cmake -S /b/odometry -B /b/build -G Ninja $tools -DCMAKE_EXE_LINKER_FLAGS='-static-libstdc++ -static-libgcc' > /dev/null
  ninja -C /b/build -j ${CPUS:-8} mandeye-odometry > /b/log || { tail -n 40 /b/log; exit 1; }
  if [ $arch = arm64 ]; then aarch64-linux-gnu-strip /b/build/mandeye-odometry; else strip /b/build/mandeye-odometry; fi
  cp /b/build/mandeye-odometry /out/ && chown -R \$OWNER /out"
cp "$here/run.sh" "$here/README.txt" "$out/"
cp "$top/LICENSE" "$top/odometry/THIRD_PARTY.md" "$out/"
mkdir "$out/licences"
for p in "$top"/odometry/third_party/*/; do
  for f in "$p"LICENSE* "$p"COPYING* "$p"LICENSES/*; do [ ! -f "$f" ] || cp "$f" "$out/licences/$(basename "$p")-$(basename "$f")"; done
done
{ git -C "$top" describe --always --dirty; sed -n 's/^one hdmapping [^ ]* \([0-9a-f]*\).*/HDMapping \1/p' "$top/odometry/fetch.sh"; } > "$out/VERSION"
tar -C "$top/dist" -czf "$top/dist/$name.tar.gz" "$name"
ls -l "$top/dist/$name.tar.gz"
