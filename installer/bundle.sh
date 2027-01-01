#!/bin/sh
# Builds the release for the scanner: dist/mandeye-remote-VERSION-ARCH.run, one file that installs or updates, and the folder it is made from.
# usage: bundle.sh CONTROLLER_BUILD_DIR [ARCH]
# CONTROLLER_BUILD_DIR holds one build of the recorder: arm64 (default) the packages of `simulator/build-controller.sh ... deb integration`,
# amd64 (for trials) the programs of `... gcc integration`.
set -eu
here=$(cd "$(dirname "$0")" && pwd); build=$(cd "$1" && pwd); arch=${2:-arm64}
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$here/../gateway/mandeye_gateway/__init__.py")
app=$(sed -n 's/^ *"version": "\(.*\)",/\1/p' "$here/../app/app.json" | head -1)
name=mandeye-remote-$version-$arch
rm -rf "$here/../dist/$name"; mkdir -p "$here/../dist/$name"; dist=$(cd "$here/../dist" && pwd); out=$dist/$name
mkdir -p "$out/packages" "$out/controller/bookworm" "$out/gateway" "$out/track"
cp -r "$here/setup.sh" "$here/README.md" "$here/files" "$out/"
cp "$here/../LICENSE" "$here/../THIRD-PARTY-NOTICES.md" "$out/"
cp "$here/../gateway/config.toml" "$out/gateway.toml"
[ -f "$here/../gateway/web/index.html" ] || "$here/../app/build-web.sh"  # the web version of the app
cp -r "$here/../gateway/web" "$out/gateway/web"
mkdir -p "$out/gateway/mandeye_gateway"; cp "$here"/../gateway/mandeye_gateway/*.py "$out/gateway/mandeye_gateway/"
"$here/../odometry/build-tool.sh" "$arch" "$out/gateway"  # HDMapping's calculation of the map
machine=aarch64; [ "$arch" = arm64 ] || machine=x86_64
for python in 311 313; do  # for the trajectory; setup.sh installs the one that fits
  "$here/../gateway/fetch-lib.sh" $python $machine
  cp -r "$here/../gateway/lib/cp$python-$machine" "$out/track/cp$python"
done
for suite in bookworm trixie; do
  mkdir -p "$out/packages/$suite-$arch"
  docker run --rm -v "$out/packages/$suite-$arch:/out" -v "$here/fetch-packages.sh:/fetch.sh:ro" -e "ARCH=$arch" -e "OWNER=$(id -u):$(id -g)" "debian:$suite-slim" sh /fetch.sh &
  jobs="${jobs:-} $!"
done
for j in $jobs; do wait "$j"; done
# The recorder, for Bookworm only: its sources need libgpiod 1, and Trixie has version 2.
if [ "$arch" = arm64 ]; then
  recorder=$(for f in "$build"/mandeye-multisensor-*.deb; do basename "$f"; done | cut -d- -f4 | sort -u)
  [ "$(printf '%s\n' "$recorder" | wc -l)" = 1 ] || { echo "packages of more than one build in $build:" $recorder >&2; exit 1; }
  for deb in "$build"/mandeye-multisensor-*.deb; do
    profile=${deb##*-"$recorder"-}; to=$out/controller/bookworm/${profile%%.h-*}; mkdir -p "$to"
    docker run --rm -v "$deb:/c.deb:ro" -v "$to:/out" --user "$(id -u):$(id -g)" debian:bookworm-slim \
      sh -c 'for f in control_program liblivox2_lib.so; do dpkg-deb --fsys-tarfile /c.deb | tar xO ./opt/mandeye/$f > /out/$f; done; chmod 755 /out/*'
  done
else
  recorder=$(cat "$build"/run-gcc-integration-*/HASH | sort -u)
  for run in "$build"/run-gcc-integration-*; do
    to=$out/controller/bookworm/${run##*/run-gcc-integration-}; mkdir -p "$to"; cp "$run/control_program" "$run/liblivox2_lib.so" "$to/"
  done
fi
for f in "$out"/controller/bookworm/*/control_program; do
  LC_ALL=C tr -c '[:print:]' '\n' < "$f" | grep -qx "$recorder" || { echo "$f does not say that it is build $recorder" >&2; exit 1; }
done
# recorder_replaces: versions of the original whose place ours can take
printf 'version=%s\napp=%s\nrecorder=%s\nrecorder_replaces="0.82"\n' "$version" "$app" "$recorder" > "$out/RELEASE"
(cd "$out" && find . -type f ! -name SHA256SUMS -exec sha256sum {} + > SHA256SUMS)
tar cz --owner=0 --group=0 --numeric-owner -C "$dist" -f "$dist/$name.tgz" "$name"
sed "s/@VERSION@/$version/; s/@ARCH@/$arch/; s/@SHA@/$(sha256sum "$dist/$name.tgz" | cut -d' ' -f1)/; s/@MB@/$(($(du -sk "$out" | cut -f1) / 1000 + 50))/" "$here/run-header.sh" | cat - "$dist/$name.tgz" > "$dist/$name.run"
rm "$dist/$name.tgz"
(cd "$dist" && sha256sum "$name.run" > "$name.run.sha256")
cat "$out/RELEASE"; ls "$out/controller/bookworm"; du -h "$dist/$name.run"
