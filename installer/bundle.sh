#!/bin/sh
# Builds the folder for the USB stick. usage: bundle.sh CONTROLLER_BUILD_DIR [ARCH]
# CONTROLLER_BUILD_DIR holds the packages of `simulator/build-controller.sh ... deb integration`. ARCH: arm64 (default) or amd64 for trials.
set -eu
here=$(cd "$(dirname "$0")" && pwd); build=$(cd "$1" && pwd); arch=${2:-arm64}
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$here/../gateway/mandeye_gateway/__init__.py")
out=$here/../dist/mandeye-remote-$version-$arch
mkdir -p "$out/packages" "$out/controller" "$out/gateway"; out=$(cd "$out" && pwd)
cp -r "$here/setup.sh" "$here/README.md" "$here/files" "$out/"
cp "$here/../gateway/config.toml" "$out/gateway.toml"
[ -f "$here/../gateway/web/index.html" ] || "$here/../app/build-web.sh"  # the web version of the app
rm -rf "$out/gateway/web"; mkdir -p "$out/gateway"; cp -r "$here/../gateway/web" "$out/gateway/web"
mkdir -p "$out/gateway/mandeye_gateway"; cp "$here"/../gateway/mandeye_gateway/*.py "$out/gateway/mandeye_gateway/"
machine=aarch64; [ "$arch" = arm64 ] || machine=x86_64
for python in 311 313; do  # for the trajectory; setup.sh installs the one that fits
  "$here/../gateway/fetch-lib.sh" $python $machine
  mkdir -p "$out/track"; rm -rf "$out/track/cp$python"; cp -r "$here/../gateway/lib/cp$python-$machine" "$out/track/cp$python"
done
for suite in bookworm trixie; do
  mkdir -p "$out/packages/$suite-$arch"
  docker run --rm -v "$out/packages/$suite-$arch:/out" -v "$here/fetch-packages.sh:/fetch.sh:ro" -e "ARCH=$arch" -e "OWNER=$(id -u):$(id -g)" "debian:$suite-slim" sh /fetch.sh &
done
wait
for profile in mandeye-direct-cm5 mandeye-standard-rpi5; do
  mkdir -p "$out/controller/$profile"
  if [ "$arch" = arm64 ]; then
    # shellcheck disable=SC2012
    deb=$(ls -t "$build"/mandeye-multisensor-*-"$profile".h-*.deb | head -1)
    docker run --rm -v "$deb:/c.deb:ro" -v "$out/controller/$profile:/out" --user "$(id -u):$(id -g)" debian:bookworm-slim \
      sh -c 'dpkg-deb --fsys-tarfile /c.deb | tar xO ./opt/mandeye/control_program > /out/control_program; dpkg-deb --fsys-tarfile /c.deb | tar xO ./opt/mandeye/liblivox2_lib.so > /out/liblivox2_lib.so; chmod 755 /out/*'
  else
    cp "$build/run-gcc-integration-$profile/control_program" "$build/run-gcc-integration-$profile/liblivox2_lib.so" "$out/controller/$profile/"
  fi
done
(cd "$out" && find . -type f ! -name SHA256SUMS -exec sha256sum {} + > SHA256SUMS)
du -sh "$out"; ls "$out"
