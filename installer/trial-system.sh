#!/bin/sh
# Tries the amd64 bundle on a whole virtual scanner (Debian Bookworm with systemd, simulated WiFi radios) that is set up like
# the real one: controller built from source, an access point with hostapd, dnsmasq and dhcpcd, SSH over that WiFi.
# usage: trial-system.sh BUNDLE_DIR CONTROLLER_RUN_DIR [CACHE_DIR]     needs /dev/kvm and, the first time, internet
set -eu
here=$(cd "$(dirname "$0")" && pwd); bundle=$(cd "$1" && pwd); ctl=$(cd "$2" && pwd)
cache=${3:-$HOME/.cache/mandeye-trial}; mkdir -p "$cache"
docker build -q -t mandeye-qemu - >/dev/null <<'D'
FROM debian:bookworm-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends qemu-system-x86 qemu-utils cloud-image-utils openssh-client curl ca-certificates >/dev/null
D
docker run --rm --name "mandeye-system-$$" --cpus "${CPUS:-8}" --device /dev/kvm -v "$bundle:/bundle:ro" -v "$ctl:/ctl:ro" -v "$cache:/cache" \
  -v "$here/trial-system-host.sh:/host.sh:ro" -v "$here/trial-system-inside.sh:/inside.sh:ro" mandeye-qemu bash /host.sh
