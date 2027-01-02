#!/bin/sh
# Runs in the container that plays the scanner, see trial.sh. systemctl is replaced by a recorder.
set -eu
fail() { echo "  FAIL: $*"; exit 1; }
sums() { (cd / && find etc opt usr/local var/lib/mandeye-remote usr/sbin/policy-rc.d -type f 2>/dev/null | grep -vE '^etc/(ld.so.cache|hosts|hostname|resolv.conf|group|passwd|shadow|gshadow|subuid|subgid|mtab|\.pwd.lock)' | sort | xargs sha256sum); }
stand_ins() {  # for what a container has not: systemd (it only starts the gateway) and a disk of its own
  cat > /usr/local/bin/systemctl <<'S'
#!/bin/sh
exec 9>&-
echo "$@" >> /systemctl.log
case "$*" in
  *"-p User"*) echo pi;;
  is-active*mandeye_controller*) echo inactive; exit 3;;
  restart*mandeye-gateway*)
    [ ! -f /run/gateway.pid ] || kill "$(cat /run/gateway.pid)" 2>/dev/null
    grep -q "^listen_address = \"$(ip -4 -o address show dev eth0 | awk '{print $4}' | cut -d/ -f1 | tail -1)\"" /etc/mandeye-gateway.toml || exit 0
    setpriv --reuid pi --regid pi --clear-groups env PYTHONPATH=/opt/mandeye-gateway PYTHONDONTWRITEBYTECODE=1 python3 -m mandeye_gateway > /tmp/gateway.log 2>&1 &
    echo $! > /run/gateway.pid;;
esac
S
  printf '#!/bin/sh\n' > /usr/local/bin/sync  # a real one flushes every disk of the host
  chmod +x /usr/local/bin/systemctl /usr/local/bin/sync
}
. /etc/os-release
case $1 in
install)
  useradd -m pi
  # as `make install` leaves it: no Debian package
  mkdir -p /opt/mandeye; cp /ctl/control_program /ctl/liblivox2_lib.so /opt/mandeye/
  for f in /ctl/*.so*; do case $f in */liblivox2_lib.so) ;; *) cp -a "$f" /usr/lib/;; esac; done; ldconfig
  stand_ins
  printf '#!/bin/sh\nprintf "type AP\\nchannel 36\\n"\n' > /usr/local/bin/iw; chmod +x /usr/local/bin/iw  # no radio here
  sums > /before
  ! sh /media/usb/bundle/setup.sh >/tmp/no 2>&1 && grep -q country /tmp/no || fail "ran without a country"
  ! sh /media/usb/bundle/setup.sh --interface eth0 --country Romania >/tmp/no 2>&1 || fail "accepted a wrong country"
  sh /media/usb/bundle/setup.sh --check > /tmp/check; sums | cmp - /before || fail "--check changed something"
  grep -E "Version|Profile|Recorder|Libraries" /tmp/check | sed 's/^/  /'
  ip address add 10.55.0.1/24 dev eth0
  (umask 077; sh /media/usb/bundle/setup.sh --interface eth0 --country RO) > /tmp/install 2>&1 || { tail -20 /tmp/install; fail install; }
  [ -z "$(find /opt/mandeye-gateway ! -perm -o=r | head -3)" ] || fail "the services cannot read their files"
  grep -q '^mandeye://connect?url=http://10.55.0.1:8080&token=[0-9a-f]\{32\}&ssid=mandeye-....&password=[0-9a-f]\{16\}' /tmp/install || fail "no code printed"
  grep -q '█' /tmp/install || fail "no QR picture"
  dropin=/etc/systemd/system/mandeye_controller.service.d/mandeye-remote.conf
  if grep -q "Recorder:.*replaced" /tmp/check; then
    grep -q '=300$' $dropin || fail "the lidar does not rest"
    ! mandeye-remote rest 1h 2>/dev/null || fail "accepted a wrong time"
    mandeye-remote rest off >/dev/null
  else [ ! -e $dropin ] || fail "a setting for a controller that does not know it"; fi
  chmod -R go-rwx /opt/mandeye-gateway
  sh /media/usb/bundle/setup.sh --interface eth0 --country RO > /tmp/install2 2>&1 || fail "second installation"
  [ -z "$(find /opt/mandeye-gateway ! -perm -o=r | head -3)" ] || fail "second installation did not repair the rights"
  [ "$(grep ^mandeye: /tmp/install)" = "$(mandeye-remote qr | grep ^mandeye:)" ] || fail "second installation changed the code"
  if grep -q "Recorder:.*replaced" /tmp/check; then
    grep -q '=0$' $dropin || fail "second installation changed the setting of the owner"
    ! cmp -s /ctl/control_program /opt/mandeye/control_program || fail "controller not replaced"
    ! ldd /opt/mandeye/control_program | grep 'not found' || fail "controller misses libraries"
  else cmp -s /ctl/control_program /opt/mandeye/control_program || fail "controller replaced by one that cannot start"; fi
  grep -q "Recorder:.*replaced" /tmp/check || fail "recorder does not fit $VERSION_CODENAME: $(grep Recorder: /tmp/check)"
  dnsmasq --test --conf-file=/etc/mandeye-remote/dnsmasq.conf 2>&1 | sed 's/^/  dnsmasq: /'
  (timeout 5 hostapd /etc/mandeye-remote/hostapd.conf || true) > /tmp/hostapd 2>&1
  ! grep -iE "^Line|errors? found|unknown" /tmp/hostapd || fail "hostapd settings"
  /etc/mandeye-remote/network.sh up 2>/tmp/net || { cat /tmp/net; fail "network.sh"; }
  # the gateway from its installed place, and listeners that the phone must not reach
  mkdir -p /tmp/none
  systemctl restart mandeye-gateway.service
  for port in 22 8003 5556; do (python3 -m http.server $port >/dev/null 2>&1 &); done
  setpriv --reuid pi --regid pi --clear-groups --inh-caps +net_raw --ambient-caps +net_raw --bounding-set -all,+net_raw --no-new-privs \
    env PYTHONPATH=/opt/mandeye-gateway PYTHONDONTWRITEBYTECODE=1 python3 -m mandeye_gateway.live > /tmp/live.log 2>&1 &
  sleep 3; [ ! -s /tmp/live.log ] || { cat /tmp/live.log; fail "live view does not run"; }
  (cd /tmp; PYTHONPATH=/opt/mandeye-gateway:/opt/mandeye-gateway/track-lib timeout 15 python3 -m mandeye_gateway.track 2>/tmp/track.log | head -c 4 | grep -q MPX1) || { cat /tmp/track.log; fail "trajectory does not run"; }
  [ "$(/opt/mandeye-gateway/mandeye-odometry follow < /dev/null | head -c 4)" = MPX1 ] || fail "HDMapping's calculation does not run"
  grep -q "listening on 10.55.0.1:8080" /tmp/gateway.log || { cat /tmp/gateway.log; fail "gateway does not run"; }
  python3 -c 'import urllib.request as u; assert b"MANDEYE" in u.urlopen("http://10.55.0.1:8080/").read()' || fail "no web page"
  grep -q '^http://10.55.0.1:8080/#token=[0-9a-f]\{32\}$' /tmp/install || fail "no link for the browser"
  grep -q '^SupplementaryGroups=systemd-journal$' /etc/systemd/system/mandeye-gateway.service || fail "the service may not read the log"
  allowed() { PYTHONPATH=/opt/mandeye-gateway PYTHONDONTWRITEBYTECODE=1 python3 -c 'import mandeye_gateway.config as c; x = c.load("/etc/mandeye-gateway.toml"); print(x.statistics.allowed, x.logs.allowed)'; }
  cp -p /etc/mandeye-gateway.toml /tmp/settings; mkdir -p /var/lib/mandeye-gateway; touch /var/lib/mandeye-gateway/statistics-off  # as the app leaves it
  mandeye-remote statistics off >/dev/null; mandeye-remote logs off >/dev/null; [ "$(allowed)" = "False False" ] || fail "statistics and logs not forbidden: $(allowed)"
  mandeye-remote logs on >/dev/null; [ "$(allowed)" = "False True" ] || fail "wrong one allowed"
  [ -e /var/lib/mandeye-gateway/statistics-off ] || fail "the choice of the app is lost"
  mandeye-remote statistics on >/dev/null; [ "$(allowed)" = "True True" ] && [ ! -e /var/lib/mandeye-gateway/statistics-off ] || fail "not allowed again"
  ! mandeye-remote statistics maybe 2>/dev/null || fail "accepted a wrong word"
  cmp /tmp/settings /etc/mandeye-gateway.toml || fail "other settings changed"
  sed -i '/^\[statistics\]/,/^\[/{/^allowed/d}' /etc/mandeye-gateway.toml; mandeye-remote statistics off >/dev/null; [ "$(allowed)" = "False True" ] || fail "a missing line is not added"
  sed -i '/^\[statistics\]/,$d' /etc/mandeye-gateway.toml; mandeye-remote statistics off >/dev/null; [ "$(allowed)" = "False True" ] || fail "settings of an older version"
  printf 'logs = { allowed = true }\n' | cat - /tmp/settings > /etc/mandeye-gateway.toml; cp /etc/mandeye-gateway.toml /tmp/odd
  ! mandeye-remote logs off >/dev/null 2>&1 && cmp /tmp/odd /etc/mandeye-gateway.toml || fail "settings changed that cannot be read"
  cp -p /tmp/settings /etc/mandeye-gateway.toml
  [ "$(stat -c '%a %U' /tmp/settings)" = "$(stat -c '%a %U' /etc/mandeye-gateway.toml)" ] || fail "other rights on the settings"
  touch /var/lib/mandeye-gateway/logs-off
  echo "  installed twice without internet, settings valid, gateway runs";;
update)  # from the older bundle in /old to /new.run
  useradd -m pi; mkdir -p /opt/mandeye; cp /ctl/control_program /ctl/liblivox2_lib.so /opt/mandeye/
  for f in /ctl/*.so*; do case $f in */liblivox2_lib.so) ;; *) cp -a "$f" /usr/lib/;; esac; done; ldconfig
  stand_ins; printf '#!/bin/sh\nprintf "type AP\\nchannel 36\\n"\n' > /usr/local/bin/iw; chmod +x /usr/local/bin/iw
  ip link add eth0 type dummy; ip link set eth0 up; ip address add 10.55.0.1/24 dev eth0
  sums > /before
  sh /old/setup.sh --interface eth0 --country RO > /tmp/old 2>&1 || { tail /tmp/old; fail "old installation"; }
  code=$(mandeye-remote qr | grep ^mandeye:); was=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' /opt/mandeye-gateway/mandeye_gateway/__init__.py)
  sed -i 's/^scanner_name = .*/scanner_name = "cave"/' /etc/mandeye-gateway.toml; cp /etc/mandeye-gateway.toml /tmp/settings
  own='mandeye-update-recover|mandeye-remote/update/'  # of the updater, in every version since 0.4.10
  sums > /all-sums; grep -vE "$own" /all-sums > /old-sums
  sh /new.run --check > /tmp/check || { cat /tmp/check; fail "--check"; }; sums | cmp - /all-sums || fail "--check changed something"
  grep -E "Version|Recorder" /tmp/check | sed 's/^/  /'
  head -c 50000000 /new.run > /tmp/half.run; ! sh /tmp/half.run > /tmp/no 2>&1 && grep -q damaged /tmp/no || fail "took half a file"
  # a version that does not answer: everything goes back by itself. The address code of the new service is broken here
  mkdir /tmp/x; tail -n +$(($(grep -an '^__ARCHIVE__$' /new.run | cut -d: -f1) + 1)) /new.run | tar xz -C /tmp/x; bad=$(echo /tmp/x/*)
  echo 'raise SystemExit("broken")' > "$bad/gateway/mandeye_gateway/__main__.py"; (cd "$bad" && find . -type f ! -name SHA256SUMS -exec sha256sum {} + > SHA256SUMS)
  sed -i 's/time.monotonic() + 60/time.monotonic() + 8/' "$bad/files/updater.py"; (cd "$bad" && sha256sum files/updater.py >> SHA256SUMS && sed -i '0,/files.updater.py/{/files.updater.py/d}' SHA256SUMS)
  ! sh "$bad/setup.sh" > /tmp/bad 2>&1 && grep -q "Went back to: $was" /tmp/bad || { cat /tmp/bad; fail "a broken version did not go back"; }
  sums | grep -vE "$own" > /bad-sums; diff /old-sums /bad-sums > /tmp/diff || { head /tmp/diff; fail "not as before"; }
  sh /new.run > /tmp/new 2>&1 || { tail -20 /tmp/new; fail "update"; }
  tail -2 /tmp/new | sed 's/^/  /'
  v=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' /opt/mandeye-gateway/mandeye_gateway/__init__.py)
  mandeye-remote version | grep -q "to go back\|To go back to $was" || { mandeye-remote version; fail "no way back"; }
  [ "$code" = "$(mandeye-remote qr | grep ^mandeye:)" ] || fail "another access code or WiFi"
  cmp /tmp/settings /etc/mandeye-gateway.toml || fail "settings changed"
  grep -q '^country_code=RO$' /etc/mandeye-remote/hostapd.conf || fail "country lost"
  python3 -c 'import json, sys, tomllib, urllib.request as u; t = tomllib.load(open("/etc/mandeye-gateway.toml", "rb"))["token"]
assert json.load(u.urlopen(u.Request("http://10.55.0.1:8080/v1/info", headers={"X-Mandeye-Token": t})))["gateway_version"] == sys.argv[1]' "$v" || fail "another version answers"
  sh /new.run > /tmp/again 2>&1 || { tail /tmp/again; fail "the same version again"; }
  sh /new.run --check | grep -qE "Recorder: +stays as it is: (it is up to date|there is none|it was not replaced at the installation)" || fail "would replace the same recorder"
  if [ "$was" != "$v" ]; then  # an older one only on purpose
    sed -i '1s/.*/__version__ = "99.0"/' /opt/mandeye-gateway/mandeye_gateway/__init__.py; ! sh /new.run > /tmp/no 2>&1 && grep -q -- --older /tmp/no || fail "went to an older version unasked"
    sed -i "1s/.*/__version__ = \"$v\"/" /opt/mandeye-gateway/mandeye_gateway/__init__.py
  fi
  mandeye-remote uninstall > /tmp/un 2>&1 || { cat /tmp/un; fail uninstall; }
  sums > /after; ! diff /before /after | grep '^<' || fail "changed or removed something that was there before"
  ! diff /before /after | grep '^>' | grep -iE 'mandeye|NetworkManager' || fail "left files behind";;
uninstall)
  mandeye-remote uninstall > /tmp/un 2>&1 || { cat /tmp/un; fail uninstall; }
  sums > /after
  # Debian's own packages stay, so their settings files may be new. Anything else must be as before.
  ! diff /before /after | grep '^<' || fail "changed or removed something that was there before"
  diff /before /after | sed -n 's/^> [0-9a-f]*  //p' | while read -r f; do dpkg -S "/$f" >/dev/null 2>&1 || echo "$f"; done > /tmp/left
  ! grep -iE 'mandeye|policy-rc|NetworkManager' /tmp/left || fail "left files behind"
  [ ! -s /tmp/left ] || echo "  written by Debian packages:" $(cat /tmp/left)
  cmp -s /ctl/control_program /opt/mandeye/control_program || fail "original controller not restored"
  [ ! -e /var/lib/mandeye-gateway ] || fail "left what the app switched off"
  echo "  removed, the original controller is back";;
esac
