#!/bin/sh
# Installs the phone connection on a MANDEYE scanner. No internet needed. See README.md.
set -eu
umask 022  # the services run as another user and must be able to read their files
here=$(cd "$(dirname "$0")" && pwd)
state=/var/lib/mandeye-remote
country= ; check= ; keep= ; wifi=1 ; iface= ; old_wifi= ; ssh=
say() { printf '%s\n' "$*"; }
die() { printf 'STOPPED: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case $1 in
    --check) check=1;;
    --country) shift; country=${1:-};;
    --interface) shift; iface=${1:-};;
    --keep-controller) keep=1;;
    --no-wifi) wifi=;;
    --replace-wifi) old_wifi=replace;;
    --keep-wifi) old_wifi=keep;;
    --ssh-on-wifi) ssh=1;;
    *) die "unknown option $1";;
  esac
  shift
done
[ "$(id -u)" = 0 ] || die "please run with sudo"

(cd "$here" && sha256sum --quiet -c SHA256SUMS) || die "files on the stick are damaged. Copy the bundle again"

# --- look, before changing anything -----------------------------------------------------------------------------------
. /etc/os-release
case ${VERSION_CODENAME:-} in bookworm|trixie) ;; *) die "Debian ${VERSION_CODENAME:-unknown} is not supported (Bookworm or Trixie)";; esac
arch=$(dpkg --print-architecture)
packages=$here/packages/$VERSION_CODENAME-$arch
[ -d "$packages" ] || die "this bundle has no packages for $VERSION_CODENAME on $arch"
# The program itself says what it is. The Debian package may be missing or older: many scanners are built from source.
program=/opt/mandeye/control_program
marks() { LC_ALL=C tr -c '[:print:]' '\n' < "$program" 2>/dev/null | grep -xE "$1" | sort -u || true; }
installed=$(marks '[0-9]+\.[0-9]{2}(-[0-9a-z]+)?')
profile=$(marks 'mandeye-[a-z0-9-]+\.h' | sed 's/\.h$//')
service=$(systemctl show -p User --value mandeye_controller.service 2>/dev/null || true)
user=${service:-pi}
if [ -z "$iface" ]; then
  # the USB adapter: a wireless interface that hangs on a USB bus
  for d in /sys/class/net/*/wireless; do
    [ -d "$d" ] || continue
    d=${d%/wireless}
    case $(readlink -f "$d/device" 2>/dev/null) in */usb*) iface=${d##*/};; esac
  done
fi
# An access point that somebody set up on this adapter before, with Debian's own hostapd service
old_conf= ; old_ssid=
if [ -n "$iface" ] && { systemctl is-enabled --quiet hostapd.service || systemctl is-active --quiet hostapd.service; } 2>/dev/null; then
  conf=$(sed -n 's/^DAEMON_CONF="\{0,1\}\([^"]*\)"\{0,1\}[[:space:]]*$/\1/p' /etc/default/hostapd 2>/dev/null | tail -1)
  conf=${conf:-/etc/hostapd/hostapd.conf}
  if grep -Eq "^interface=${iface}[[:space:]]*$" "$conf" 2>/dev/null; then old_conf=$conf; old_ssid=$(sed -n 's/^ssid=//p' "$conf"); fi
fi
say "System:      ${PRETTY_NAME:-$VERSION_CODENAME}, $arch"
say "Controller:  ${installed:-unknown version, or not installed}"
say "Profile:     ${profile:-unknown}"
say "Runs as:     $user"
say "WiFi:        ${iface:-no USB adapter found}"
[ -z "$old_conf" ] || say "             already an access point: $old_ssid"
if [ -n "$check" ]; then  # what may limit adapter and calculations; nothing is changed
  power() { vcgencmd "$@" 2>/dev/null || echo unknown; }
  say "Memory:      $(awk '/^MemTotal/{t=$2} /^MemAvailable/{a=$2} END{printf "%.1f GB, %.1f GB free", t/1048576, a/1048576}' /proc/meminfo)"
  say "Power:       $(power get_throttled) (0x0 is good), $(power get_config usb_max_current_enable) (1: full current for USB)"
  say "Temperature: $(awk '{printf "%.0f C", $1/1000}' /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo unknown)"
  say "USB:         $(cat /sys/bus/usb/devices/*/product 2>/dev/null | grep -vi 'host controller' | sort | paste -sd, - || true)"
  say "Processes:   load $(cut -d' ' -f1-3 /proc/loadavg), $(nproc) cores"
fi
replace=
if [ -z "$keep" ]; then
  case $installed in
    0.82) [ -n "$profile" ] && [ -f "$here/controller/$profile/control_program" ] && replace=1;;
  esac
  # The program was built for Bookworm. Never put in one that cannot start on this system.
  if [ -n "$replace" ]; then
    lost=$(for f in control_program liblivox2_lib.so; do ldd "$here/controller/$profile/$f" 2>&1; done | grep -E 'not found|not a dynamic|GLIBC' || true)
    if [ -n "$lost" ]; then replace=; say "Libraries:   the fixed program does not fit this system:"; say "$lost"; fi
  fi
  [ -n "$replace" ] && say "Plan:        replace the controller program (original is kept)" \
    || say "Plan:        leave the controller as it is. The fixed program fits only version 0.82 of a known profile on Bookworm"
fi
[ -z "$check" ] || exit 0
id "$user" >/dev/null 2>&1 || die "the user $user does not exist"
if [ -n "$wifi" ]; then
  [ -n "$iface" ] || die "no USB WiFi adapter found. Plug it in, or use --no-wifi"
  if [ -n "$old_conf" ]; then
    old_address=$(ip -4 -o address show dev "$iface" | awk '{print $4; exit}')
    [ -n "$old_wifi" ] || { [ ! -f "$state/kept" ] || old_wifi=keep; }
    case $old_wifi in
      keep) [ -n "$old_address" ] || die "$iface has no address. Is the access point $old_ssid running?";;
      replace) ! grep -Es '^interface=' /etc/dnsmasq.conf /etc/dnsmasq.d/* | grep -qvE "=${iface}[[:space:]]*$" \
        || die "the scanner's own dnsmasq also serves other networks. Use --keep-wifi";;
      *) die "this scanner already is an access point, $old_ssid. Choose:
  --replace-wifi  a new one, protected: the phone reaches only the gateway. It comes back with 'mandeye-remote uninstall'
  --keep-wifi     leave it as it is. Everybody with its password reaches everything on the scanner";;
    esac
  else old_wifi=; fi
  [ "$old_wifi" = keep ] || printf '%s' "$country" | grep -Eq '^[A-Z]{2}$' || die "please give your country, for example: --country RO"
fi
own_wifi=$wifi; [ "$old_wifi" != keep ] || own_wifi=
if [ -n "$own_wifi" ] && [ -z "$ssh" ] && [ ! -f "$state/ssh" ]; then
  say "Note:        SSH will not work over the scanner's WiFi, only by cable. To allow it: --ssh-on-wifi"
fi
if [ -n "$replace" ]; then
  say "Note:        the controller will be restarted. A running recording ends."
fi

# --- packages ---------------------------------------------------------------------------------------------------------
say "Installing packages"
# Only what is missing: replacing newer system packages with the bundle's could break other things.
missing=
for deb in "$packages"/*.deb; do
  name=$(dpkg-deb -f "$deb" Package)
  dpkg-query -W -f='${Status}' "$name" 2>/dev/null | grep -q 'install ok installed' || missing="$missing $deb"
done
if [ -n "$missing" ]; then
  # keep Debian from starting hostapd and dnsmasq with their own settings
  if [ ! -e /usr/sbin/policy-rc.d ]; then printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d; chmod +x /usr/sbin/policy-rc.d; blocked=1; fi
  # shellcheck disable=SC2086
  DEBIAN_FRONTEND=noninteractive dpkg -i $missing > /tmp/mandeye-remote-dpkg.log 2>&1 || { rm -f ${blocked:+/usr/sbin/policy-rc.d}; tail -5 /tmp/mandeye-remote-dpkg.log; die "packages could not be installed"; }
  [ -z "${blocked:-}" ] || rm -f /usr/sbin/policy-rc.d
fi

mkdir -p "$state/original" /opt/mandeye-gateway
chmod 700 "$state"
# --- gateway ----------------------------------------------------------------------------------------------------------
cp -r "$here/gateway/." /opt/mandeye-gateway/
python=$(python3 -c 'import sys; print("cp%d%d" % sys.version_info[:2])')
if [ -d "$here/track/$python" ]; then rm -rf /opt/mandeye-gateway/track-lib; cp -r "$here/track/$python" /opt/mandeye-gateway/track-lib; fi
[ -f "$state/token" ] || (umask 077; od -An -N16 -tx1 /dev/urandom | tr -d ' \n' > "$state/token")
[ -f "$state/password" ] || (umask 077; od -An -N32 -tx1 /dev/urandom | tr -d ' \n' | cut -c1-16 > "$state/password")
address=10.55.0.1
[ -n "$wifi" ] || address=127.0.0.1
[ "$old_wifi" != keep ] || address=${old_address%/*}
printf '%s\n' "$address" > "$state/address"
if [ ! -f /etc/mandeye-gateway.toml ]; then
  sed "s/^token = .*/token = \"$(cat "$state/token")\"/" "$here/gateway.toml" > /etc/mandeye-gateway.toml
fi
sed -i "s/^listen_address = .*/listen_address = \"$address\"/" /etc/mandeye-gateway.toml
chown "root:$(id -gn "$user")" /etc/mandeye-gateway.toml
chmod 640 /etc/mandeye-gateway.toml
for s in mandeye-gateway mandeye-live; do sed "s/@USER@/$user/" "$here/files/$s.service" > /etc/systemd/system/$s.service; done
[ -f /etc/systemd/system/mandeye-poweroff.path ] || new_poweroff=1  # switched off by the owner of the scanner: stays off
cp "$here/files/mandeye-poweroff.path" "$here/files/mandeye-poweroff.service" /etc/systemd/system/
install -m 755 "$here/files/mandeye-remote" /usr/local/sbin/mandeye-remote
cp "$here/files/qr.py" /opt/mandeye-gateway/qr.py
chmod -R a+rX /opt/mandeye-gateway  # also what an earlier installation left unreadable
if [ -n "$wifi" ]; then  # USB 3 beside the adapter disturbs its 2.4 GHz, and Debian's hostapd does not notice an adapter that comes back
  [ -f /etc/systemd/system/mandeye-usb-stick.service ] || new_stick=1  # switched off by the owner of the scanner: stays off
  install -m 755 "$here/files/mandeye-usb-wifi" /usr/local/sbin/mandeye-usb-wifi
  cp "$here/files/mandeye-usb-stick.service" "$here/files/mandeye-wifi-again.service" /etc/systemd/system/
  mkdir -p /etc/udev/rules.d
  sed "s/@IFACE@/$iface/" "$here/files/90-mandeye-wifi.rules" > /etc/udev/rules.d/90-mandeye-wifi.rules
fi

# --- controller -------------------------------------------------------------------------------------------------------
if [ -n "$replace" ]; then
  # The original is what was there before ours. If somebody put in another program since, that one is the original now.
  if [ ! -f "$state/ours" ] || ! sha256sum --quiet --status -c "$state/ours" 2>/dev/null; then
    for f in control_program liblivox2_lib.so; do cp -p "/opt/mandeye/$f" "$state/original/$f"; done
  fi
  for f in control_program liblivox2_lib.so; do
    install -m 755 "$here/controller/$profile/$f" "/opt/mandeye/$f.new"
    mv "/opt/mandeye/$f.new" "/opt/mandeye/$f"
  done
  sha256sum /opt/mandeye/control_program /opt/mandeye/liblivox2_lib.so > "$state/ours"
  [ -f /etc/systemd/system/mandeye_controller.service.d/mandeye-remote.conf ] || /bin/sh "$here/files/mandeye-remote" rest 5 > /dev/null  # what the owner of the scanner set stays
fi

# --- access point -----------------------------------------------------------------------------------------------------
rm -f "$state/kept"
if [ "$old_wifi" = keep ]; then
  printf '%s\n' "$old_conf" > "$state/kept"
  touch "$state/wifi"
fi
if [ -n "$own_wifi" ]; then
  if [ "$old_wifi" = replace ]; then  # what wifi-switch needs to bring it back
    mkdir -p "$state/old"
    printf '%s\n' "$old_conf" > "$state/old/hostapd-conf"
    ip -4 -o address show dev "$iface" | awk '{print $4}' > "$state/old/addresses"
    for s in hostapd dnsmasq; do ! systemctl is-enabled --quiet $s.service 2>/dev/null || echo $s.service; done > "$state/old/services"
  fi
  [ -z "$ssh" ] || touch "$state/ssh"
  ports='8080, 8081'; [ ! -f "$state/ssh" ] || ports="22, $ports"
  mac=$(tr -d ':\n' < "/sys/class/net/$iface/address" 2>/dev/null || echo 000000)
  ssid=$(cat "$state/ssid" 2>/dev/null || printf 'mandeye-%s' "$(printf '%s' "$mac" | tail -c 4)")
  printf '%s' "$ssid" > "$state/ssid"
  mkdir -p /etc/mandeye-remote
  for f in hostapd.conf dnsmasq.conf nftables.conf network.sh; do
    sed -e "s/@IFACE@/$iface/g" -e "s/@COUNTRY@/$country/g" -e "s/@SSID@/$ssid/g" -e "s/@PASSWORD@/$(cat "$state/password")/g" -e "s/@PORTS@/$ports/" \
      "$here/files/$f" > "/etc/mandeye-remote/$f"
  done
  chmod 600 /etc/mandeye-remote/hostapd.conf
  chmod 755 /etc/mandeye-remote/network.sh
  install -m 755 "$here/files/wifi-switch" /etc/mandeye-remote/wifi-switch
  device=$(printf '%s' "$iface" | sed 's/-/\\\\x2d/g')
  for s in mandeye-ap-net mandeye-ap mandeye-ap-dhcp; do sed "s/@DEVICE@/$device/" "$here/files/$s.service" > /etc/systemd/system/$s.service; done
  if [ -d /etc/NetworkManager/conf.d ]; then
    printf '[keyfile]\nunmanaged-devices=interface-name:%s\n' "$iface" > /etc/NetworkManager/conf.d/mandeye-remote.conf
  fi
  touch "$state/wifi"
fi

systemctl daemon-reload
[ -z "$replace" ] || systemctl restart --no-block mandeye_controller.service
systemctl enable mandeye-gateway.service mandeye-live.service
[ -z "${new_poweroff:-}" ] || systemctl enable --now mandeye-poweroff.path
[ -z "${new_stick:-}" ] || systemctl enable mandeye-usb-stick.service  # counts from the next start: the stick may be in use now
[ -z "$wifi" ] || udevadm control --reload 2>/dev/null || true
systemctl restart mandeye-gateway.service mandeye-live.service
if [ -z "$own_wifi" ]; then
  say "Done. Scan this code with the app:"
  /usr/local/sbin/mandeye-remote qr
  exit 0
fi

# --- switch the WiFi, last: whoever works over the old one is cut off here ----------------------------------------------
systemctl try-reload-or-restart NetworkManager.service 2>/dev/null || true
[ "$old_wifi" != replace ] || say "Now $old_ssid goes off and $ssid comes on. If $ssid is not there after two minutes, $old_ssid comes back."
say "Code for the app, for $ssid:"
/usr/local/sbin/mandeye-remote qr
trap '' HUP PIPE  # go on when the terminal is gone
if /etc/mandeye-remote/wifi-switch own > "$state/wifi-switch.log" 2>&1; then
  say "Done. $(tail -1 "$state/wifi-switch.log")" 2>/dev/null || true
else
  say "WARNING: the new access point did not start. See $state/wifi-switch.log and: journalctl -u mandeye-ap" 2>/dev/null || true
  [ ! -f "$state/kept" ] || { say "$old_ssid runs again. Code for the app:"; /usr/local/sbin/mandeye-remote qr; } 2>/dev/null || true
  exit 1
fi
