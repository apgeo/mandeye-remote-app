#!/bin/sh
# Installs or updates a MANDEYE scanner from a Linux PC (or a Mac) that is connected to it with a network cable. No internet needed.
# usage: install-on-scanner.sh [USER@]ADDRESS|find [options of setup.sh]     without anything: looks for the scanner and asks
# The password of the scanner is asked for by ssh, twice. This program never sees it.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
known=${XDG_CACHE_HOME:-$HOME/.cache}/mandeye-scanners
die() { echo "STOPPED: $*" >&2; exit 1; }
for c in ssh scp; do command -v $c > /dev/null || die "$c is missing. Install the SSH client of your system"; done
file=$(ls "$here"/mandeye-remote-*-arm64.run 2>/dev/null | sort -V | tail -1)
[ -n "$file" ] || die "mandeye-remote-...-arm64.run has to be in the same folder as this program"
name=${file##*/}
if [ -f "$file.sha256" ]; then
  sum=$({ sha256sum "$file" 2>/dev/null || shasum -a 256 "$file"; } | cut -d' ' -f1)
  [ "$sum" = "$(cut -d' ' -f1 < "$file.sha256")" ] || die "$name is damaged. Download it again"
fi
mkdir -p "$(dirname "$known")"; cd "$(dirname "$known")"  # so that ssh gets a name without spaces

banner() { ssh -v -o BatchMode=yes -o PreferredAuthentications=none -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=3 "nobody@$1" true 2>&1 < /dev/null | sed -n 's/.*remote software version //p'; }
find_scanners() {  # everything on the PC's network ports that answers like Debian or Raspberry Pi OS
  for port in $(ls /sys/class/net 2>/dev/null || ifconfig -l); do
    case $port in lo*|wl*|docker*|veth*|br-*|virbr*|tailscale*|tun*|utun*|awdl*|llw*) continue;; esac
    ping -c 2 "ff02::1%$port" > /dev/null 2>&1 || ping6 -c 2 "ff02::1%$port" > /dev/null 2>&1 || true
    { ip -6 neigh show dev "$port" 2>/dev/null | grep -v FAILED || ndp -an 2>/dev/null | grep "%$port"; } | sed 's/%.*//; s/ .*//' | grep '^fe80' | sed "s/\$/%$port/"
  done | sort -u | while read -r a; do case $(banner "$a") in *[Dd]ebian*|*[Rr]aspbian*) echo "$a";; esac; done
}

target=${1:-find}; [ $# = 0 ] || shift
# found by itself, it could be another computer: the one at the other end says who it is, and the user has to agree
sure=; case "$target $*" in *--check*) ;; find*|*@find*) sure="echo; echo This is \$(hostname), \$(tr -d '\\0' < /proc/device-tree/model 2>/dev/null); printf 'Install on this one? [y/N] '; read -r a; case \$a in [yY]*) ;; *) rm -f /tmp/$name; exit 1;; esac; ";; esac
user=; case $target in *@*) user=${target%@*} target=${target##*@};; esac
if [ "$target" = find ]; then
  echo "Looking for the scanner on the network cable, for a minute at most. If that takes long: pull the cable and plug it in again ..."
  # a scanner without a network gives up on its port after some minutes, until the cable is plugged in again, and is silent between two attempts
  end=$(($(date +%s) + 60)); found=$(find_scanners)
  while [ -z "$found" ] && [ "$(date +%s)" -lt $end ]; do sleep 2; found=$(find_scanners); done
  n=$(printf '%s' "$found" | grep -c . || true)
  if [ "$n" = 1 ]; then target=$found; echo "Found: $target"
  else
    [ "$n" = 0 ] && echo "Nothing found. Is the scanner on, for at least a minute? Start this once more, or type its address." || printf 'More than one device answers:\n%s\n' "$found"
    printf 'Address or name of the scanner: '; read -r target; [ -n "$target" ] || exit 1
    case $target in *@*) user=${target%@*} target=${target##*@};; esac
  fi
fi
if [ -z "$user" ]; then printf 'User name on the scanner [pi]: '; read -r user; user=${user:-pi}; fi
way="-o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=${known##*/} -o ServerAliveInterval=5 -o ServerAliveCountMax=6 -o ConnectTimeout=10"
case $target in *:*) to="[$target]";; *) to=$target;; esac

echo "Copying $name to the scanner. It asks for the password of $user:"
# shellcheck disable=SC2086
scp $way "$file" "$user@$to:/tmp/$name" || die "the file could not be copied. If a changed key was named: another system runs on the scanner now; delete $known and start again"
echo "Installing. The password again:"
code=0
# shellcheck disable=SC2086
ssh -t $way "$user@$target" "${sure}sudo sh /tmp/$name $*; code=\$?; rm -f /tmp/$name; exit \$code" || code=$?
if [ $code = 255 ]; then
  echo
  echo "The connection broke. The installation goes on by itself. Wait two minutes, pull the cable and plug it in again, then press Enter to see how it ended."
  read -r _
  # shellcheck disable=SC2086
  ssh -t $way "$user@$target" "sudo mandeye-remote version; sudo mandeye-remote qr" && code=0 || code=$?
fi
exit $code
