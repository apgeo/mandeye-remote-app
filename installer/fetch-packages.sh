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
# And what the recorder needs beside that, for a system without it
mkdir -p /out/recorder; . /etc/os-release
case $VERSION_CODENAME in bookworm) more="libpistache0 libserial1 libgpiod2 linuxptp";; *) more="libpistache0t64 libserial1 linuxptp";; esac
for p in $more; do want="$want $p$s"; done
# shellcheck disable=SC2086
apt-get -qq -o Dir::State::status=/r/var/lib/dpkg/status -o Dir::Cache::archives=/r/var/cache/apt/archives -o APT::Architecture="$ARCH" \
  -o APT::Install-Recommends=0 -o APT::Sandbox::User=root --download-only -y install $want >/tmp/log 2>&1 || { tail -20 /tmp/log; exit 1; }
for f in /r/var/cache/apt/archives/*.deb; do [ -e "/out/${f##*/}" ] || cp "$f" /out/recorder/; done
if [ "$VERSION_CODENAME" = bookworm ]; then  # Debian 13 has only its successor
  mkdir -p /out/recorder-lib; dpkg-deb --fsys-tarfile /out/recorder/libgpiod2_*.deb | tar xO --wildcards './usr/lib/*/libgpiod.so.2.*' > /out/recorder-lib/libgpiod.so.2
fi
chown -R "$OWNER" /out
