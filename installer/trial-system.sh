#!/bin/sh
# Tries the amd64 bundle on a whole virtual scanner (Debian Bookworm with systemd, simulated WiFi radios) that is set up like
# the real one: controller built from source, an access point with hostapd, dnsmasq and dhcpcd, SSH over that WiFi.
# The recorder is the real one, with a simulated lidar and a memory disk as its stick.
# usage: trial-system.sh BUNDLE_DIR CONTROLLER_RUN_DIR [OLD_BUNDLE_DIR...]     needs /dev/kvm and, the first time, internet
# With older bundles: updates from each of them, power cuts and broken versions. Without: first installations.
set -eu
here=$(cd "$(dirname "$0")" && pwd); bundle=$(cd "$1" && pwd); ctl=$(cd "$2" && pwd); shift 2
cache=${CACHE:-$HOME/.cache/mandeye-trial}; mkdir -p "$cache"
olds=; mounts=
for old in "$@"; do
  v=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$old/gateway/mandeye_gateway/__init__.py"); olds="$olds $v"; mounts="$mounts -v $(cd "$old" && pwd):/old/$v:ro"
done
docker build -q -t mandeye-qemu - >/dev/null <<'D'
FROM debian:bookworm-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends qemu-system-x86 qemu-utils cloud-image-utils openssh-client dosfstools genisoimage curl ca-certificates >/dev/null
D
# shellcheck disable=SC2086
docker run --rm --name "mandeye-system-$$" --cpus "${CPUS:-8}" --device /dev/kvm -v "$bundle:/bundle:ro" -v "$ctl:/ctl:ro" -v "$cache:/cache" $mounts -e "OLDS=$olds" -e "ONLY=${ONLY:-}" -e "AT_ONCE=${AT_ONCE:-5}" -v "$here/../simulator/livox_sim.py:/livox_sim.py:ro" \
  -v "$here/trial-system-host.sh:/host.sh:ro" -v "$here/trial-system-inside.sh:/inside.sh:ro" mandeye-qemu bash /host.sh
