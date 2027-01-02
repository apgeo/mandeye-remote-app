#!/bin/sh
# Tries the program for the PC, pc/install-on-scanner.sh: a bare virtual scanner at the other end of a virtual network cable, where nobody gives
# out addresses and there is no internet. Needs the bare systems that trial-system.sh prepares.
# usage: trial-pc.sh AMD64_BUNDLE.run CONTROLLER_RUN_DIR [12|13]
set -eu
here=$(cd "$(dirname "$0")" && pwd); run=$(realpath "$1"); ctl=$(cd "$2" && pwd)
docker build -q -t mandeye-qemu-pc - >/dev/null <<"D"
FROM mandeye-qemu
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends iproute2 iputils-ping >/dev/null
D
docker run --rm --name "mandeye-pc-$$" --cpus 4 --device /dev/kvm --device /dev/net/tun --cap-add NET_ADMIN --sysctl net.ipv6.conf.all.disable_ipv6=0 --sysctl net.ipv6.conf.default.disable_ipv6=0 \
  -e "WAIT=${WAIT:-}" -v "$run:/bundle.run:ro" -v "${run%.run}:/bundle:ro" -v "$ctl:/ctl:ro" -v "${CACHE:-$HOME/.cache/mandeye-trial}:/cache" -v "$here/pc:/pc:ro" -v "$here/../simulator/livox_sim.py:/livox_sim.py:ro" \
  -v "$here/trial-pc-host.sh:/host.sh:ro" -v "$here/trial-system-inside.sh:/inside.sh:ro" mandeye-qemu-pc bash /host.sh "${3:-12}"
