#!/bin/sh
# MANDEYE phone connection @VERSION@ for the scanner (@ARCH@). Installs it, or updates what is there. No internet needed.
# usage: sudo sh THIS_FILE [--check] [other options of setup.sh, see README.md in this package]
# Below the last line of this script is a compressed archive.
set -eu
die() { echo "STOPPED: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "please run with sudo"
exec 8> /run/mandeye-remote-file.lock
flock -n 8 || die "another installation is running"
renice -n 19 $$ > /dev/null 2>&1 || true; ionice -c 3 -p $$ 2>/dev/null || true  # a recording on the same stick comes first
begin=$(($(grep -an '^__ARCHIVE__$' "$0" | head -1 | cut -d: -f1) + 1))
[ "$(tail -n +$begin "$0" | sha256sum | cut -d' ' -f1)" = @SHA@ ] || die "this file is damaged or not complete. Copy it again"
rm -rf /var/tmp/mandeye-remote.*  # left by a power cut
free=$(df -Pm /var/tmp | awk 'NR == 2 {print $4}')
[ "$free" -gt @MB@ ] || die "too little space on the scanner's own disk: @MB@ MB are needed in /var/tmp, $free MB are free"
work=$(mktemp -d /var/tmp/mandeye-remote.XXXXXX)
trap 'rm -rf "$work"' EXIT
trap : INT TERM  # setup.sh gets these too, and puts back what was there before
trap '' HUP
tail -n +$begin "$0" | tar xz -C "$work" --no-same-owner
code=0; sh "$work"/mandeye-remote-*/setup.sh "$@" 8>&- || code=$?
exit $code
__ARCHIVE__
