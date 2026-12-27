#!/bin/sh
# In a container: download the packages and everything they need that is not part of every Debian.
set -e
dpkg --add-architecture "$ARCH"
apt-get update -qq
if [ "$ARCH" = "$(dpkg --print-architecture)" ]; then s=; else s=:$ARCH; fi
want=
for p in python3 python3-aiohttp python3-zmq hostapd dnsmasq-base nftables iw qrencode; do want="$want $p$s"; done
# A pretended empty system of the target architecture, so that every dependency is listed.
mkdir -p /r/var/lib/dpkg /r/var/cache/apt/archives/partial; : > /r/var/lib/dpkg/status
# shellcheck disable=SC2086
apt-get -qq -o Dir::State::status=/r/var/lib/dpkg/status -o Dir::Cache::archives=/r/var/cache/apt/archives -o APT::Architecture="$ARCH" \
  -o APT::Install-Recommends=0 -o APT::Sandbox::User=root --download-only -y install $want >/tmp/log 2>&1 || { tail -20 /tmp/log; exit 1; }
cp /r/var/cache/apt/archives/*.deb /out/
chown -R "$OWNER" /out
