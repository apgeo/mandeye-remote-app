#!/bin/sh
# Installs the phone connection on a MANDEYE scanner. No internet needed. See README.md.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
state=/var/lib/mandeye-remote
country= ; check= ; keep= ; wifi=1 ; iface=
say() { printf '%s\n' "$*"; }
die() { printf 'STOPPED: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case $1 in
    --check) check=1;;
    --country) shift; country=${1:-};;
    --interface) shift; iface=${1:-};;
    --keep-controller) keep=1;;
    --no-wifi) wifi=;;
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
installed=$(dpkg-query -W -f='${Version}' mandeye-multisensor 2>/dev/null || true)
profile=
case $installed in *mandeye-direct-cm5.h*) profile=mandeye-direct-cm5;; *mandeye-standard-rpi5.h*) profile=mandeye-standard-rpi5;; esac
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
say "System:      ${PRETTY_NAME:-$VERSION_CODENAME}, $arch"
say "Controller:  ${installed:-not installed as a package}"
say "Profile:     ${profile:-unknown}"
say "Runs as:     $user"
say "WiFi:        ${iface:-no USB adapter found}"
if [ -n "$check" ]; then  # what may limit adapter and calculations; nothing is changed
  power() { vcgencmd "$@" 2>/dev/null || echo unknown; }
  say "Memory:      $(awk '/^MemTotal/{t=$2} /^MemAvailable/{a=$2} END{printf "%.1f GB, %.1f GB free", t/1048576, a/1048576}' /proc/meminfo)"
  say "Power:       $(power get_throttled) (0x0 is good), $(power get_config usb_max_current_enable) (1: full current for USB)"
  say "Temperature: $(awk '{printf "%.0f C", $1/1000}' /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo unknown)"
  say "USB:         $(cat /sys/bus/usb/devices/*/product 2>/dev/null | grep -vi 'host controller' | sort | paste -sd, - || true)"
  say "Processes:   $(uptime | sed 's/.*load average/load/'), $(nproc) cores"
fi
replace=
if [ -z "$keep" ]; then
  case $installed in
    0.82-*) [ -n "$profile" ] && [ -f "$here/controller/$profile/control_program" ] && replace=1;;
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
  printf '%s' "$country" | grep -Eq '^[A-Z]{2}$' || die "please give your country, for example: --country RO"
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
printf '%s\n' "$address" > "$state/address"
if [ ! -f /etc/mandeye-gateway.toml ]; then
  sed -e "s/^token = .*/token = \"$(cat "$state/token")\"/" -e "s/^listen_address = .*/listen_address = \"$address\"/" \
    "$here/gateway.toml" > /etc/mandeye-gateway.toml
fi
chown "root:$(id -gn "$user")" /etc/mandeye-gateway.toml
chmod 640 /etc/mandeye-gateway.toml
for s in mandeye-gateway mandeye-live; do sed "s/@USER@/$user/" "$here/files/$s.service" > /etc/systemd/system/$s.service; done
install -m 755 "$here/files/mandeye-remote" /usr/local/sbin/mandeye-remote
cp "$here/files/qr.py" /opt/mandeye-gateway/qr.py

# --- controller -------------------------------------------------------------------------------------------------------
if [ -n "$replace" ]; then
  for f in control_program liblivox2_lib.so; do
    [ -f "$state/original/$f" ] || cp -p "/opt/mandeye/$f" "$state/original/$f"
    install -m 755 "$here/controller/$profile/$f" "/opt/mandeye/$f.new"
    mv "/opt/mandeye/$f.new" "/opt/mandeye/$f"
  done
fi

# --- access point -----------------------------------------------------------------------------------------------------
if [ -n "$wifi" ]; then
  mac=$(tr -d ':\n' < "/sys/class/net/$iface/address" 2>/dev/null || echo 000000)
  ssid=$(cat "$state/ssid" 2>/dev/null || printf 'mandeye-%s' "$(printf '%s' "$mac" | tail -c 4)")
  printf '%s' "$ssid" > "$state/ssid"
  mkdir -p /etc/mandeye-remote
  for f in hostapd.conf dnsmasq.conf nftables.conf network.sh; do
    sed -e "s/@IFACE@/$iface/g" -e "s/@COUNTRY@/$country/g" -e "s/@SSID@/$ssid/g" -e "s/@PASSWORD@/$(cat "$state/password")/g" \
      "$here/files/$f" > "/etc/mandeye-remote/$f"
  done
  chmod 600 /etc/mandeye-remote/hostapd.conf
  chmod 755 /etc/mandeye-remote/network.sh
  cp "$here/files/mandeye-ap-net.service" "$here/files/mandeye-ap.service" "$here/files/mandeye-ap-dhcp.service" /etc/systemd/system/
  if [ -d /etc/NetworkManager/conf.d ]; then
    printf '[keyfile]\nunmanaged-devices=interface-name:%s\n' "$iface" > /etc/NetworkManager/conf.d/mandeye-remote.conf
  fi
  touch "$state/wifi"
fi

systemctl daemon-reload
if [ -n "$wifi" ]; then
  systemctl try-reload-or-restart NetworkManager.service 2>/dev/null || true
  systemctl enable mandeye-ap-net.service mandeye-ap.service mandeye-ap-dhcp.service
  systemctl restart mandeye-ap-net.service mandeye-ap.service mandeye-ap-dhcp.service || say "WARNING: the access point did not start. See: journalctl -u mandeye-ap"
fi
[ -z "$replace" ] || systemctl restart --no-block mandeye_controller.service
systemctl enable mandeye-gateway.service mandeye-live.service
systemctl restart mandeye-gateway.service mandeye-live.service
say "Done. Scan this code with the app:"
/usr/local/sbin/mandeye-remote qr
