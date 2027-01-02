#!/bin/sh
# Puts back what was there before the last installation or update. usage: back.sh list | now | boot
# list: every file of the phone connection, as setup.sh saves them. boot: from mandeye-update-recover.service, after a power cut.
# "pending" goes away last, so when the power goes off in the middle this begins again at the next start.
set -u
up=$(cd "$(dirname "$0")" && pwd)
state=/var/lib/mandeye-remote
recorder="opt/mandeye/control_program opt/mandeye/liblivox2_lib.so"
cd / || exit 1
list() {
  for f in opt/mandeye-gateway etc/mandeye-gateway.toml etc/mandeye-remote etc/udev/rules.d/90-mandeye-wifi.rules etc/NetworkManager/conf.d/mandeye-remote.conf \
    etc/systemd/system/mandeye_controller.service.d/mandeye-remote.conf usr/local/sbin/mandeye-remote usr/local/sbin/mandeye-usb-wifi; do
    [ ! -e "$f" ] || echo "$f"
  done
  for f in token password address country ours original kept wifi ssh ssid old gpiod; do [ ! -e "$state/$f" ] || echo "${state#/}/$f"; done
  [ ! -e "$state/gpiod" ] || echo opt/mandeye/lib/libgpiod.so.2
  if [ -f "$state/base" ]; then echo "${state#/}/base"; while read -r f; do if [ -f "$f" ] || [ -L "$f" ]; then echo "$f"; fi; done < "$state/base"; fi  # the recorder, where there was none. Never a folder
  find etc/systemd/system ! -name mandeye-update-recover.service -name 'mandeye-*' -prune -print
}
case ${1:-} in list) list; exit 0;; now|boot) ;; *) sed -n 2p "$0"; exit 2;; esac
[ -f "$up/before.tgz" ] && tar tzf "$up/before.tgz" > /dev/null 2>&1 || { echo "The copy of the earlier version is missing or damaged. Nothing changed." >&2; exit 1; }
# Later somebody may have put in another recorder. That one stays.
if [ -e "$up/recorder" ] && [ ! -e "$up/pending" ] && ! sha256sum --quiet --status -c "$state/ours" 2>/dev/null; then
  echo "The recorder was changed since then, so it stays as it is."; rm -f "$up/recorder"
fi
trap '' INT TERM HUP PIPE QUIT  # half of it would leave the scanner without its phone connection
touch "$up/pending"; sync
if [ "$1" = now ]; then
  systemctl stop mandeye-gateway.service mandeye-live.service 2>/dev/null
  [ ! -e "$up/recorder" ] || systemctl stop mandeye_controller.service 2>/dev/null
fi
if [ -f "$state/base" ] && [ "$1" = now ] && [ "$(cat "$up/version")" = none ]; then systemctl stop mandeye_phc2sys-gm-eth0.service mandeye_ptp4l-gm-eth0.service 'mandeye-stick@*.service' 2>/dev/null; fi
base=; [ ! -f "$state/base" ] || base=1
list | xargs -r -d '\n' rm -rf
# shellcheck disable=SC2086
[ ! -e "$up/recorder" ] || rm -f $recorder  # they come back below, if there were any
without=; [ -e "$up/recorder" ] || for f in $recorder; do without="$without --exclude=$f"; done
[ -z "$base" ] || find opt/mandeye -depth -type d -empty -delete 2>/dev/null  # the folders of a recorder that was not there before
# shellcheck disable=SC2086
tar xzpf "$up/before.tgz" -C / $without || {
  echo "Going back did not work. It is tried again at the next start of the scanner." >&2
  [ "$1" = boot ] || [ ! -e "$up/recorder" ] || systemctl start --no-block mandeye_controller.service
  exit 1
}
rmdir etc/systemd/system/mandeye_controller.service.d 2>/dev/null
sync
was=$(cat "$up/version"); systemctl daemon-reload
if [ "$1" = now ]; then
  udevadm control --reload 2>/dev/null
  [ ! -e "$up/access-point" ] || systemctl restart mandeye-ap-net.service mandeye-ap.service mandeye-ap-dhcp.service
  for s in mandeye-gateway mandeye-live; do ! systemctl is-enabled --quiet $s.service 2>/dev/null || systemctl restart $s.service; done
  [ ! -e "$up/recorder" ] || systemctl start --no-block mandeye_controller.service 2>/dev/null
fi
echo "$(date '+%F %T') went back from $(cat "$up/to") to $was$([ "$1" = now ] || echo ', after an interrupted update')" >> "$up/history"
rm -f "$up/pending"; sync
rm -f "$up/before.tgz" "$up/recorder" "$up/access-point"
# setup.sh brings it again with the next update; the "uninstall" of an older version does not know it
systemctl disable mandeye-update-recover.service 2>/dev/null; rm -f etc/systemd/system/mandeye-update-recover.service; systemctl daemon-reload; sync
echo "Went back to: $was"
# This start was planned with the files as they were, perhaps without the links that switch our services on. So start once more.
# Not when "pending" would be there again (card read-only, or changes only in memory): that would never end.
[ "$1" = now ] || [ "$was" = none ] || [ -e "$up/pending" ] || [ "$(findmnt -n -o FSTYPE /)" = overlay ] || systemctl --no-block reboot
