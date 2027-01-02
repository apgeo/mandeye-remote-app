#!/bin/sh
# Installs the phone connection on a MANDEYE scanner, or updates it. No internet needed. See README.md.
set -eu
umask 022  # the services run as another user and must be able to read their files
here=$(cd "$(dirname "$0")" && pwd)
state=/var/lib/mandeye-remote
up=$state/update  # the version from before, and "pending" while files are being replaced
country= ; check= ; keep= ; wifi= ; iface= ; old_wifi= ; ssh= ; insist= ; stop= ; anyway= ; older= ; device= ; as_user=
libs=$here/recorder/opt/lib:$here/recorder/lib-trixie
say() { printf '%s\n' "$*" 2>/dev/null || true; }  # the terminal may be gone, because it came over the WiFi
die() { printf 'STOPPED: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case $1 in
    --check) check=1;;
    --country) shift; country=${1:-};;
    --interface) shift; iface=${1:-};;
    --keep-controller) keep=1;;
    --replace-controller) insist=1;;
    --stop-recording) stop=1;;
    --anyway) anyway=1;;
    --older) older=1;;
    --device) shift; device=${1:-}; device=${device%.h};;
    --user) shift; as_user=${1:-};;
    --no-wifi) wifi=no;;
    --replace-wifi) old_wifi=replace;;
    --keep-wifi) old_wifi=keep;;
    --ssh-on-wifi) ssh=1;;
    *) die "unknown option $1";;
  esac
  shift
done
[ "$(id -u)" = 0 ] || die "please run with sudo"
trap '' PIPE
trap 'exit 1' INT TERM HUP  # without this, what is set for EXIT would not run
ask() { PYTHONPATH="$here/gateway:$here/track/${python:-}" PYTHONDONTWRITEBYTECODE=1 python3 "$here/files/updater.py" "$@" 9>&-; }
no_recording() {  # goes on only when nothing is being recorded, or the user wants it stopped. $now: state of the recorder
  now=off
  case $(systemctl is-active mandeye_controller.service 2>/dev/null || true) in
    active) now=$(ask state) || now=offline;;
    activating) say "The recorder is just starting, please wait"; now=$(ask state 60) || now=offline;;
  esac
  case $now in
    off|idle|starting|lidar_error|storage_error) return 0;;
    offline) [ -n "$anyway" ] || die "the recorder does not answer, so nobody knows whether it is recording. Nothing changed. If you are sure that it is not: --anyway"
      return 0;;
  esac
  if [ -z "$stop" ] && [ -t 0 ] && [ -t 1 ]; then
    printf 'The scanner is recording. Stop and save the recording, then go on? [y/N] '
    read -r answer || answer=
    case $answer in [yY]*) stop=1;; esac
  fi
  [ -n "$stop" ] || die "the scanner is recording. Nothing changed. Stop it first, or use --stop-recording"
  say "Stopping the recording and waiting until it is saved"
  now=$(ask stop) || now=failed
  case $now in
    saved) now=idle; say "The recording is saved. The next one has to be started by hand, unless this scanner begins by itself";;
    lidar_error|storage_error) say "WARNING:     the recording has ended, but the recorder reports an error ($now). Please check the last recording";;
    *) die "the recording could not be stopped. Nothing changed";;
  esac
}

exec 9> /run/mandeye-remote.lock
flock -n 9 || die "another installation is running"
(cd "$here" && sha256sum --quiet -c SHA256SUMS) || die "files on the stick are damaged. Copy the bundle again"
version= ; app= ; recorder= ; recorder_replaces=
# shellcheck source=/dev/null
. "$here/RELEASE"  # version, app, recorder (its build), recorder_replaces (versions of the original)
if [ -e "$up/pending" ]; then
  [ -z "$check" ] || die "an update was interrupted. Restart the scanner, or run setup without --check: both go back first"
  no_recording
  say "An update was interrupted. Going back first:"
  sh "$up/back.sh" now 9>&- || die "going back did not work"
fi

# On a cable to a PC nobody gives out addresses. NetworkManager would give up on that port after some minutes, and this terminal with it.
# This holds until the cable is pulled or the scanner restarts.
if [ -z "$check" ] && command -v nmcli > /dev/null; then
  for port in $(nmcli -t -f DEVICE,TYPE,STATE device 2>/dev/null | sed -n "s/^\([^:]*\):ethernet:connecting.*/\1/p"); do
    nmcli device modify "$port" ipv4.method link-local ipv6.method link-local > /dev/null 2>&1 || true
  done
fi

# --- look, before changing anything -----------------------------------------------------------------------------------
. /etc/os-release
case ${VERSION_CODENAME:-} in bookworm|trixie) ;; *) die "Debian ${VERSION_CODENAME:-unknown} is not supported (Bookworm or Trixie)";; esac
arch=$(dpkg --print-architecture)
packages=$here/packages/$VERSION_CODENAME-$arch
[ -d "$packages" ] || die "this bundle has no packages for $VERSION_CODENAME on $arch"
# The program itself says what it is. The Debian package may be missing or older: many scanners are built from source.
program=/opt/mandeye/control_program
marks() { [ -f "$program" ] || return 0; LC_ALL=C tr -c '[:print:]' '\n' < "$program" 2>/dev/null | grep -xE "$1" | sort -u || true; }
installed=$(marks '[0-9]+\.[0-9]{2}(-[0-9a-z]+)?')
profile=$(marks 'mandeye-[a-z0-9-]+\.h' | sed 's/\.h$//')
service=$(systemctl show -p User --value mandeye_controller.service 2>/dev/null || true)
user=${service:-pi}
devices=$(cd "$here/controller/bookworm" 2>/dev/null && ls || true)
model=$(tr -d '\0' 2>/dev/null < /proc/device-tree/model || true)
previous=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' /opt/mandeye-gateway/mandeye_gateway/__init__.py 2>/dev/null || true)
[ -f "$state/token" ] || previous=
base=  # no recorder here: it is installed with everything it needs. Not when somebody runs one in another way, or did without it until now
if [ ! -f "$program" ] && [ -z "$keep" ] && [ -d "$here/recorder" ] && { [ -n "$device" ] || [ -z "$previous$(systemctl show -p FragmentPath --value mandeye_controller.service 2>/dev/null || true)" ]; }; then
  base=1; user=$as_user
  [ -n "$user" ] || [ "${SUDO_USER:-root}" = root ] || user=$SUDO_USER
  [ -n "$user" ] || user=$(getent passwd 1000 | cut -d: -f1)
  [ -n "$user" ] || die "no user for the recorder. Name one: --user NAME"
  profile=$device
  [ -n "$profile" ] || case $model in
    *"Compute Module 5"*) profile=mandeye-direct-cm5;; *"Pi 5"*) profile=mandeye-standard-rpi5;;
    *"Compute Module 4"*) profile=mandeye-pro-cm4-bookworm;; *"Pi 4"*) profile=mandeye-standard-rpi4;;
  esac
  if [ -z "$device$check" ] && [ -t 0 ] && [ -t 1 ]; then
    say "There is no recorder on this system yet. It is made for the wiring of one kind of scanner:"
    printf '  %s\n' $devices
    printf 'Which one is this%s? ' "${profile:+ [Enter: $profile, because this is a $model]}"
    read -r answer || answer=
    [ -z "$answer" ] || profile=$answer
  fi
  [ -n "$profile" ] || [ -n "$check" ] || die "there is no recorder on this system. Say which kind of scanner this is, with --device and one of: $(echo $devices)"
  [ -z "$profile" ] || printf '%s\n' "$devices" | grep -qxF "$profile" || die "unknown device $profile. Known: $(echo $devices)"
fi
# An update goes on with what was chosen at the installation.
own_conf=/etc/mandeye-remote/hostapd.conf
waiting=/etc/mandeye-remote/waiting  # the access point, prepared for an adapter that was never there yet
if [ -n "$previous" ]; then
  if [ -z "$wifi$country$old_wifi" ] && [ ! -f "$state/wifi" ]; then wifi=no; fi
  [ -n "$country" ] || country=$(cat $own_conf $waiting/hostapd.conf 2>/dev/null | sed -n 's/^country_code=//p' | head -1)
  if [ -z "$iface" ]; then iface=$(sed -n 's/^interface=//p' "$(cat "$state/kept" 2>/dev/null || echo $own_conf)" 2>/dev/null | head -1 || true); fi
  if [ "$previous" != "$version" ] && [ "$(printf '%s\n' "$previous" "$version" | sort -V | tail -1)" = "$previous" ] && [ -z "$older" ]; then
    die "version $previous is installed, and this is the older version $version. To install it all the same: --older"
  fi
fi
if [ "$wifi" = no ]; then wifi= ; else wifi=1; fi
if [ -z "$iface" ]; then
  # the USB adapter: a wireless interface that hangs on a USB bus
  for d in /sys/class/net/*/wireless; do
    [ -d "$d" ] || continue
    d=${d%/wireless}
    case $(readlink -f "$d/device" 2>/dev/null) in */usb*) iface=${d##*/};; esac
  done
fi
later= ; [ -z "$wifi" ] || [ -n "$iface" ] || later=1  # the access point begins with the first adapter that is plugged in
# An access point that somebody set up on this adapter before, with Debian's own hostapd service
old_conf= ; old_ssid= ; absent=
if [ -n "$wifi" ] && { systemctl is-enabled --quiet hostapd.service || systemctl is-active --quiet hostapd.service; } 2>/dev/null; then
  conf=$(sed -n 's/^DAEMON_CONF="\{0,1\}\([^"]*\)"\{0,1\}[[:space:]]*$/\1/p' /etc/default/hostapd 2>/dev/null | tail -1)
  conf=${conf:-/etc/hostapd/hostapd.conf}
  if [ -n "$later" ]; then absent=$(sed -n 's/^interface=\([^[:space:]]*\).*/\1/p' "$conf" 2>/dev/null | head -1)
    [ ! -e "/sys/class/net/${absent:-none}" ] || absent=  # not on a USB adapter: it has nothing to do with ours
  elif grep -Eq "^interface=${iface}[[:space:]]*$" "$conf" 2>/dev/null; then old_conf=$conf; old_ssid=$(sed -n 's/^ssid=//p' "$conf"); fi
fi
say "Version:     ${previous:-not installed} -> $version"
say "System:      ${PRETTY_NAME:-$VERSION_CODENAME}, $arch"
say "Controller:  ${installed:-unknown version, or not installed}"
say "Profile:     ${profile:-unknown}"
say "Runs as:     $user"
say "WiFi:        ${iface:-no USB adapter found}"
[ -z "$old_conf" ] || say "             already an access point: $old_ssid"
[ -z "$later" ] || [ -n "$absent" ] || say "             everything is installed all the same; the access point starts when one is plugged in"
[ -z "$absent" ] || say "             already an access point on $absent. Plug in its adapter before the installation"
if [ -n "$check" ]; then  # what may limit adapter and calculations; nothing is changed
  power() { vcgencmd "$@" 2>/dev/null || echo unknown; }
  say "Memory:      $(awk '/^MemTotal/{t=$2} /^MemAvailable/{a=$2} END{printf "%.1f GB, %.1f GB free", t/1048576, a/1048576}' /proc/meminfo)"
  say "Power:       $(power get_throttled) (0x0 is good), $(power get_config usb_max_current_enable) (1: full current for USB)"
  say "Temperature: $(awk '{printf "%.0f C", $1/1000}' /sys/class/thermal/thermal_zone0/temp 2>/dev/null || echo unknown)"
  say "USB:         $(cat /sys/bus/usb/devices/*/product 2>/dev/null | grep -vi 'host controller' | sort | paste -sd, - || true)"
  say "Processes:   load $(cut -d' ' -f1-3 /proc/loadavg), $(nproc) cores"
fi
# The recorder is replaced only when its build is another one, and never when somebody else put in the one that is there.
replace= ; ours= ; why= ; bundled=$here/controller/bookworm/$profile
if [ -f "$state/ours" ]; then
  if sha256sum --quiet --status -c "$state/ours" 2>/dev/null; then ours=1; else ours=changed; fi
elif [ -f "$state/original/control_program" ]; then ours=1; fi  # installed before 0.2.1
known= ; for v in $recorder_replaces; do [ "$installed" != "$v" ] || known=1; done
if [ -n "$base" ]; then replace=1
elif [ -n "$keep" ]; then why="as you asked"
elif [ ! -f "$program" ]; then why="there is none at $program. To install ours: --device and the kind of scanner"
elif [ -z "$profile" ] || [ ! -f "$bundled/control_program" ]; then why="there is none for ${profile:-an unknown device} on Debian $VERSION_CODENAME in this package"
elif [ "$ours" = 1 ] && marks '[0-9a-f]{7,40}' | grep -qx "$recorder"; then why="it is up to date"
elif [ "$ours" = 1 ]; then replace=1
elif [ -z "$known" ]; then why="ours takes the place of version $recorder_replaces only"
elif [ -z "$previous" ] || [ -n "$insist" ]; then replace=1
elif [ "$ours" = changed ]; then why="somebody put in another one since the installation. To replace it: --replace-controller"
else why="it was not replaced at the installation. To replace it now: --replace-controller"; fi
# Never put in one that cannot start on this system.
if [ -n "$replace" ]; then
  lost=
  [ -n "$base" ] || lost=$(for f in control_program liblivox2_lib.so; do LD_LIBRARY_PATH=$here/recorder/lib-trixie ldd "$bundled/$f" 2>&1; done | grep -E 'not found|not a dynamic|GLIBC' || true)
  if [ -n "$lost" ]; then replace= ; why="ours does not fit this system"; say "Libraries:   $lost"; fi
fi
if [ -n "$base" ]; then say "Recorder:    will be installed (build $recorder for ${profile:-a device that you name with --device}), with its services, for the user $user"
elif [ -n "$replace" ]; then say "Recorder:    will be replaced by build $recorder and restarted (the one from before is kept)"
else say "Recorder:    stays as it is: $why"; fi
[ -z "$check" ] || exit 0
id "$user" >/dev/null 2>&1 || die "the user $user does not exist"
if [ -n "$base" ] && [ -z "$anyway" ]; then  # the lidar's network, on another port than eth0
  same_net=$(ip -4 -o address show 2>/dev/null | awk '$2 != "eth0" && $4 ~ /^192\.168\.1\./ {print $2; exit}')
  if [ -n "$same_net" ]; then
    say "This system is in a network 192.168.1.x, on $same_net. The lidar uses the same addresses on eth0, so from the next start the system can no longer be reached over $same_net. Better: give that network other addresses"
    answer= ; if [ -t 0 ] && [ -t 1 ]; then printf 'Install all the same? [y/N] '; read -r answer || answer= ; fi
    case $answer in [yY]*) ;; *) die "Nothing changed. To install all the same: --anyway";; esac
  fi
fi
if [ -n "$wifi" ]; then
  [ -z "$absent" ] || die "this scanner already is an access point, on $absent, and no USB WiFi adapter is plugged in. Plug it in, so that you can choose what happens to it, or name it with --interface $absent, or use --no-wifi"
  [ -z "$later" ] || [ "$old_wifi" != keep ] || die "--keep-wifi: there is no access point that could be kept"
  if [ -z "$old_conf" ] && [ -z "$old_wifi" ] && [ -f "$state/kept" ]; then old_conf=$(cat "$state/kept"); fi
  if [ -n "$old_conf" ]; then
    old_address=$(ip -4 -o address show dev "$iface" | awk '{print $4; exit}')
    [ -n "$old_wifi" ] || { [ ! -f "$state/kept" ] || old_wifi=keep; }
    if [ -z "$old_wifi" ] && [ -t 0 ] && [ -t 1 ]; then
      say "This scanner already is an access point: $old_ssid
  r  replace it by a new one, protected: the phone reaches only what it needs. The old one comes back with 'mandeye-remote uninstall'
  k  keep it as it is. Everybody with its password reaches everything on the scanner"
      printf 'r or k? '; read -r answer || answer=
      case $answer in [rR]*) old_wifi=replace;; [kK]*) old_wifi=keep;; esac
    fi
    case $old_wifi in
      keep) if [ -z "$old_address" ] && [ -f "$state/kept" ]; then old_address=$(cat "$state/address"); fi
        [ -n "$old_address" ] || die "$iface has no address. Is the access point $old_ssid running?";;
      replace) ! grep -Es '^interface=' /etc/dnsmasq.conf /etc/dnsmasq.d/* | grep -qvE "=${iface}[[:space:]]*$" \
        || die "the scanner's own dnsmasq also serves other networks. Use --keep-wifi";;
      *) die "this scanner already is an access point, $old_ssid. Choose:
  --replace-wifi  a new one, protected: the phone reaches only the gateway. It comes back with 'mandeye-remote uninstall'
  --keep-wifi     leave it as it is. Everybody with its password reaches everything on the scanner";;
    esac
  else old_wifi=; fi
  if [ "$old_wifi" != keep ] && [ -z "$country" ] && [ -t 0 ] && [ -t 1 ]; then
    printf 'In which country is the scanner? Two letters, for example RO. Radio rules depend on it: '
    read -r country || country=
    country=$(printf '%s' "$country" | tr '[:lower:]' '[:upper:]')
  fi
  [ "$old_wifi" = keep ] || printf '%s' "$country" | grep -Eq '^[A-Z]{2}$' || die "please give your country, for example: --country RO"
fi
own_wifi=$wifi; [ "$old_wifi" != keep ] || own_wifi=
if [ -n "$own_wifi" ] && [ -z "$ssh" ] && [ ! -f "$state/ssh" ]; then
  say "Note:        SSH will not work over the scanner's WiFi, only by cable. To allow it: --ssh-on-wifi"
fi
python=$(python3 -c 'import sys; print("cp%d%d" % sys.version_info[:2])' 2>/dev/null || case $VERSION_CODENAME in bookworm) echo cp311;; *) echo cp313;; esac)
size() { du -skc "$@" 2>/dev/null | tail -1 | cut -f1; }
need=$((2 * $(size /opt/mandeye-gateway) + $(size "$here/gateway" "$here/track/$python" ${base:+"$here/recorder"}) + 100000))
for d in /opt /var/lib; do
  free=$(df -Pk $d | awk 'NR == 2 {print $4}')
  [ "$free" -gt $need ] || die "too little space on the scanner's own disk: $((need / 1000)) MB are needed in $d, $((free / 1000)) MB are free"
done

# --- packages ---------------------------------------------------------------------------------------------------------
say "Installing packages"
# Only what is missing: replacing newer system packages with the bundle's could break other things.
! grep -qs '^# mandeye-remote$' /usr/sbin/policy-rc.d || rm -f /usr/sbin/policy-rc.d  # left by a power cut
missing=
for deb in "$packages"/*.deb ${base:+"$packages"/recorder/*.deb}; do
  name=$(dpkg-deb -f "$deb" Package)
  dpkg-query -W -f='${Status}' "$name" 2>/dev/null | grep -q 'install ok installed' || missing="$missing $deb"
done
if [ -n "$missing" ]; then
  # keep Debian from starting hostapd and dnsmasq with their own settings
  if [ ! -e /usr/sbin/policy-rc.d ]; then
    trap 'rm -f /usr/sbin/policy-rc.d' EXIT
    printf '#!/bin/sh\n# mandeye-remote\nexit 101\n' > /usr/sbin/policy-rc.d; chmod +x /usr/sbin/policy-rc.d
  fi
  # shellcheck disable=SC2086
  DEBIAN_FRONTEND=noninteractive dpkg -i $missing > /tmp/mandeye-remote-dpkg.log 2>&1 || { tail -5 /tmp/mandeye-remote-dpkg.log; die "packages could not be installed"; }
  ! grep -qs '^# mandeye-remote$' /usr/sbin/policy-rc.d || rm -f /usr/sbin/policy-rc.d
  trap - EXIT
  case $missing in *linuxptp*) systemctl disable timemaster.service 2>/dev/null || true;; esac  # would take the clock away from the services below
fi
if [ -n "$base" ]; then
  lost=$(for f in control_program liblivox2_lib.so; do LD_LIBRARY_PATH=$libs ldd "$bundled/$f" 2>&1; done | grep -E 'not found|not a dynamic|GLIBC' || true)
  [ -z "$lost" ] || die "the recorder does not fit this system: $lost"
fi

# --- does it fit, and is nothing being recorded? ------------------------------------------------------------------------
python=$(python3 -c 'import sys; print("cp%d%d" % sys.version_info[:2])')
ask fits > /tmp/mandeye-remote-fits.log 2>&1 || { tail -1 /tmp/mandeye-remote-fits.log; die "this version does not run with the Python or the settings (/etc/mandeye-gateway.toml) of this scanner. Nothing changed"; }
no_recording
if [ -n "$replace" ]; then  # off from here on, so that no recording begins that would be cut off
  trap 'systemctl start --no-block mandeye_controller.service' EXIT
  systemctl stop mandeye_controller.service 2>/dev/null || true
fi

# --- from here on: everything, or back to the version from before --------------------------------------------------------
[ ! -f "$up/history" ] || cp -p "$up/history" "$state/history"
rm -rf "$up"; mkdir -p "$up"
chmod 700 "$state" "$up"
[ ! -f "$state/history" ] || mv "$state/history" "$up/history"
{ sh "$here/files/back.sh" list; [ -z "$replace" ] || [ -n "$base" ] || printf '%s\n' opt/mandeye/control_program opt/mandeye/liblivox2_lib.so; } > "$up/list"
tar czf "$up/before.tgz" -C / -T "$up/list"
printf '%s\n' "${previous:-none}" > "$up/version"
printf '%s\n' "$version" > "$up/to"
[ -z "$replace" ] || touch "$up/recorder"
cp "$here/files/back.sh" "$up/back.sh"
cp "$here/files/mandeye-update-recover.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable mandeye-update-recover.service 2>/dev/null
went_wrong() {
  code=$?; trap '' INT TERM; trap - EXIT
  [ $code != 0 ] || return 0
  say "Going back to the version from before"
  [ -z "${lent:-}" ] || ip address del "$lent/32" dev lo 2>/dev/null || true
  sh "$up/back.sh" now 9>&- 2>&1 || true
  [ -z "$replace" ] || systemctl start --no-block mandeye_controller.service 2>/dev/null || true  # also when going back broke off
  exit 1
}
sync
trap went_wrong EXIT
trap '' HUP  # goes on when the terminal is gone
touch "$up/pending"; sync

had_address=$(cat "$state/address" 2>/dev/null || true)
had_ap= ; [ -z "$previous" ] || [ ! -f $own_conf ] || ! systemctl is-enabled --quiet mandeye-ap.service 2>/dev/null || had_ap=1  # not when an installation broke off before it
mkdir -p "$state/original"
rm -rf /opt/mandeye-gateway; mkdir -p /opt/mandeye-gateway
# --- gateway ----------------------------------------------------------------------------------------------------------
cp -r "$here/gateway/." /opt/mandeye-gateway/
if [ -d "$here/track/$python" ]; then cp -r "$here/track/$python" /opt/mandeye-gateway/track-lib; fi
odometry=/opt/mandeye-gateway/mandeye-odometry
if [ -f $odometry ] && ! $odometry settings > /dev/null 2>&1; then
  say "Note:        HDMapping's calculation does not run on this system, so the map is calculated with RKO-LIO."
  rm -f $odometry
fi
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
[ -f /etc/systemd/system/mandeye-live.service ] || new_live=1  # switched off by the owner of the scanner: stays off
for s in mandeye-gateway mandeye-live; do sed "s/@USER@/$user/" "$here/files/$s.service" > /etc/systemd/system/$s.service; done
[ -f /etc/systemd/system/mandeye-poweroff.path ] || new_poweroff=1  # switched off by the owner of the scanner: stays off
cp "$here/files/mandeye-poweroff.path" "$here/files/mandeye-poweroff.service" /etc/systemd/system/
install -m 755 "$here/files/mandeye-remote" /usr/local/sbin/mandeye-remote
cp "$here/files/qr.py" "$here/files/updater.py" /opt/mandeye-gateway/
chmod -R a+rX /opt/mandeye-gateway  # also what an earlier installation left unreadable
if [ -n "$wifi" ]; then  # USB 3 beside the adapter disturbs its 2.4 GHz, and Debian's hostapd does not notice an adapter that comes back
  [ -f /etc/systemd/system/mandeye-usb-stick.service ] || new_stick=1  # switched off by the owner of the scanner: stays off
  install -m 755 "$here/files/mandeye-usb-wifi" /usr/local/sbin/mandeye-usb-wifi
  cp "$here/files/mandeye-usb-stick.service" "$here/files/mandeye-wifi-again.service" /etc/systemd/system/
  mkdir -p /etc/udev/rules.d
  if [ -n "$later" ]; then grep -v '^#' "$here/files/first-adapter.rules" > /etc/udev/rules.d/90-mandeye-wifi.rules
  else sed "s/@IFACE@/$iface/" "$here/files/90-mandeye-wifi.rules" > /etc/udev/rules.d/90-mandeye-wifi.rules; fi
fi

# --- a system without recorder: what its package and the guide of the project set up -------------------------------------
if [ -n "$base" ]; then
  say "Installing the recorder"
  : > "$state/base"; sync  # every file that goes back or is uninstalled
  put() {  # FROM TO MODE
    [ ! -e "/$2" ] || { say "Note:        /$2 was there already and stays"; return 0; }
    echo "$2" >> "$state/base"; mkdir -p "/$(dirname "$2")"
    case $1 in *.service) sed "s/@USER@/$user/; s/^User=pi\$/User=$user/" "$1" > "/$2"; chmod "$3" "/$2";; *) install -m "$3" "$1" "/$2";; esac
  }
  switch_on() { ! systemctl is-enabled --quiet "$1" 2>/dev/null || return 0; echo "etc/systemd/system/multi-user.target.wants/$1" >> "$state/base"; systemctl enable "$1" 2>/dev/null; }
  for from in "$here/recorder/opt" "$bundled/more"; do
    [ -d "$from" ] || continue
    for f in $(cd "$from" && find . -type f | sed 's,^\./,,'); do case $f in *.conf|*.sh|lib/*) m=644;; *) m=755;; esac; put "$from/$f" "opt/mandeye/$f" $m; done
  done
  [ "$VERSION_CODENAME" = bookworm ] || put "$here/recorder/lib-trixie/libgpiod.so.2" opt/mandeye/lib/libgpiod.so.2 644
  echo /opt/mandeye/lib > /etc/ld.so.conf.d/mandeye.conf; echo etc/ld.so.conf.d/mandeye.conf >> "$state/base"
  for f in "$here"/recorder/system/*.service; do put "$f" "usr/lib/systemd/system/${f##*/}" 644; done
  for f in "$here"/recorder/*.rules; do put "$f" "etc/udev/rules.d/${f##*/}" 644; done
  getent group gpio > /dev/null || groupadd -r gpio
  for g in gpio dialout video; do ! getent group $g > /dev/null || usermod -aG $g "$user"; done
  if ! dpkg-query -W -f='${Status}' usbmount 2>/dev/null | grep -q 'install ok installed'; then
    put "$here/recorder/mandeye-stick" usr/local/sbin/mandeye-stick 755
    put "$here/recorder/mandeye-stick@.service" usr/lib/systemd/system/mandeye-stick@.service 644
    mkdir -p /media/usb
  fi
  lidar_net=
  if grep -rqsE '192\.168\.1\.5([^0-9]|$)' /etc/NetworkManager/system-connections /etc/dhcpcd.conf /etc/network /etc/systemd/network; then lidar_net=there
  elif systemctl is-enabled --quiet NetworkManager.service 2>/dev/null; then
    lidar_net=new; put "$here/recorder/mandeye-lidar.nmconnection" etc/NetworkManager/system-connections/mandeye-lidar.nmconnection 600
  fi
  ldconfig; systemctl daemon-reload; switch_on mandeye_controller.service
  case $profile in *cm5|*rpi5) switch_on mandeye_ptp4l-gm-eth0.service; switch_on mandeye_phc2sys-gm-eth0.service;; esac  # only these can give the lidar the time
  udevadm control --reload 2>/dev/null || true
  udevadm trigger --action=add --subsystem-match=gpio 2>/dev/null || true
  udevadm trigger --action=add --subsystem-match=block --property-match=ID_BUS=usb 2>/dev/null || true
elif [ -n "$replace" ] && [ -f "$state/base" ]; then  # a newer recorder may need newer libraries
  for f in $(cd "$here/recorder/opt" && find . -type f | sed 's,^\./,,'); do ! grep -qxF "opt/mandeye/$f" "$state/base" || cp "$here/recorder/opt/$f" "/opt/mandeye/$f"; done
  ldconfig
fi

# --- controller -------------------------------------------------------------------------------------------------------
if [ -n "$replace" ]; then
  # The original is what was there before ours. If somebody put in another program since, that one is the original now.
  if [ "$ours" != 1 ] && [ -z "$base" ]; then
    for f in control_program liblivox2_lib.so; do cp -p "/opt/mandeye/$f" "$state/original/$f"; done
  fi
  if [ "$VERSION_CODENAME" != bookworm ] && [ ! -e /opt/mandeye/lib/libgpiod.so.2 ]; then  # Debian 13 has only its successor. The recorder looks there
    mkdir -p /opt/mandeye/lib; install -m 644 "$here/recorder/lib-trixie/libgpiod.so.2" /opt/mandeye/lib/; touch "$state/gpiod"
  fi
  for f in control_program liblivox2_lib.so; do
    install -m 755 "$bundled/$f" "/opt/mandeye/$f.new"
    mv "/opt/mandeye/$f.new" "/opt/mandeye/$f"
  done
  sha256sum /opt/mandeye/control_program /opt/mandeye/liblivox2_lib.so > "$state/ours"
  [ -f /etc/systemd/system/mandeye_controller.service.d/mandeye-remote.conf ] || /bin/sh "$here/files/mandeye-remote" rest 5 > /dev/null  # what the owner of the scanner set stays
fi

# --- access point -----------------------------------------------------------------------------------------------------
rm -f "$state/kept"
[ -n "$wifi" ] || rm -f "$state/wifi"
rm -rf $waiting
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
  # without an adapter the scanner's own network port gives the name: it is in the code for the phone and has to stay
  mac=$(cat "/sys/class/net/$iface/address" /sys/class/net/eth0/address 2>/dev/null | head -1 | tr -d ':\n'); [ -n "$mac" ] || mac=$(od -An -N2 -tx1 /dev/urandom | tr -d ' \n')
  ssid=$(cat "$state/ssid" 2>/dev/null || printf 'mandeye-%s' "$(printf '%s' "$mac" | tail -c 4)")
  printf '%s' "$ssid" > "$state/ssid"
  ap=$(mktemp -d)  # made here first: an access point that stays the same is not interrupted
  [ -z "$later" ] || iface=@IFACE@  # stays open
  for f in hostapd.conf dnsmasq.conf nftables.conf network.sh; do
    sed -e "s/@IFACE@/$iface/g" -e "s/@COUNTRY@/$country/g" -e "s/@SSID@/$ssid/g" -e "s/@PASSWORD@/$(cat "$state/password")/g" -e "s/@PORTS@/$ports/" \
      "$here/files/$f" > "$ap/$f"
  done
  mkdir -p /etc/mandeye-remote
  install -m 755 "$here/files/wifi-switch" /etc/mandeye-remote/wifi-switch
  device=$(printf '%s' "$iface" | sed 's/-/\\\\x2d/g'); [ -z "$later" ] || device=@DEVICE@
  for s in mandeye-ap-net mandeye-ap mandeye-ap-dhcp; do sed "s/@DEVICE@/$device/" "$here/files/$s.service" > "$ap/$s.service"; done
  [ "$old_wifi" != replace ] || had_ap=  # it was not running
  same=$had_ap
  plain() { grep -vE '^(hw_mode|channel|ieee80211ac)=' "$1" 2>/dev/null || true; }  # wifi-switch chooses these
  for f in hostapd.conf dnsmasq.conf nftables.conf network.sh; do [ "$(plain "$ap/$f")" = "$(plain /etc/mandeye-remote/$f)" ] || same= ; done
  for s in mandeye-ap-net mandeye-ap mandeye-ap-dhcp; do cmp -s "$ap/$s.service" /etc/systemd/system/$s.service || same= ; done
  if [ -n "$later" ]; then  # mandeye-usb-wifi puts in the name of the adapter and starts it
    chmod 600 "$ap/hostapd.conf"; cp "$here/files/90-mandeye-wifi.rules" "$ap/"
    mkdir -p -m 700 $waiting; cp -p "$ap"/* $waiting/
  elif [ -z "$same" ]; then
    for f in dnsmasq.conf nftables.conf; do install -m 644 "$ap/$f" /etc/mandeye-remote/$f; done
    install -m 600 "$ap/hostapd.conf" /etc/mandeye-remote/hostapd.conf
    install -m 755 "$ap/network.sh" /etc/mandeye-remote/network.sh
    for s in mandeye-ap-net mandeye-ap mandeye-ap-dhcp; do install -m 644 "$ap/$s.service" /etc/systemd/system/$s.service; done
  fi
  rm -rf "$ap"
  if [ -d /etc/NetworkManager/conf.d ] && [ -z "$later" ]; then
    printf '[keyfile]\nunmanaged-devices=interface-name:%s\n' "$iface" > /etc/NetworkManager/conf.d/mandeye-remote.conf
  fi
  touch "$state/wifi"
fi

sync
since=$(date +%s)
systemctl daemon-reload
systemctl enable mandeye-gateway.service
[ -z "${new_live:-}" ] || systemctl enable mandeye-live.service
[ -z "${new_poweroff:-}" ] || systemctl enable --now mandeye-poweroff.path
[ -z "${new_stick:-}" ] || systemctl enable mandeye-usb-stick.service  # counts from the next start: the stick may be in use now
[ -z "$wifi" ] || udevadm control --reload 2>/dev/null || true
for s in mandeye-gateway.service mandeye-live.service mandeye-poweroff.path; do ! systemctl is-enabled --quiet $s || systemctl restart $s; done

# --- does it work? ------------------------------------------------------------------------------------------------------
if [ -n "$own_wifi" ] && [ -n "$had_ap" ] && [ -z "$same" ] && [ -e "/sys/class/net/$iface" ]; then
  say "The settings of the access point changed. It starts again now; the phone joins by itself."
  touch "$up/access-point"
  /etc/mandeye-remote/wifi-switch own only > "$state/wifi-switch.log" 2>&1 9>&- || die "the access point does not start with the new settings"
fi
say "Waiting until the new version answers"
code=0; ask answers "$version" || code=$?
if [ $code = 3 ] && [ -n "$wifi" ] && [ ! -e "/sys/class/net/$iface" ]; then  # no adapter, so nobody has the address: the scanner lends it to itself to try the service
  lent=$(cat "$state/address"); ip address add "$lent/32" dev lo 2>/dev/null || lent=
  if [ -n "$lent" ]; then
    systemctl restart mandeye-gateway.service; code=0; ask answers "$version" || code=$?
    ip address del "$lent/32" dev lo 2>/dev/null || true; lent=
  fi
fi
case $code in
  0) ! journalctl -u mandeye-gateway -u mandeye-live --since "@$since" --no-pager 2>/dev/null | grep -A20 Traceback || die "the service has an error";;
  3) [ -z "$previous" ] || say "Note:        the scanner's WiFi is off or its adapter is not plugged in, so the service could not be tried.";;
  *) die "the service does not answer";;
esac
if [ -n "$replace" ]; then
  say "Waiting for the recorder (about a minute)"
  systemctl start --no-block mandeye_controller.service  # only now: it may begin to record by itself, and that must not be cut off
  sleep 1
  case $(systemctl is-active mandeye_controller.service 2>/dev/null || true) in active|activating) runs=1;; *) runs=;; esac
  if [ -z "$runs" ] || ! ask recorder "$recorder"; then
    case $now in
      idle|starting|lidar_error) die "the new recorder does not answer";;
      *) say "Note:        the new recorder does not answer, but the one from before did not either. Is the USB stick plugged in?";;
    esac
  fi
fi
trap '' INT TERM; trap - EXIT
echo "$(date '+%F %T') installed $version, before: ${previous:-none}" >> "$up/history"
rm -f "$up/pending"; sync  # INT and TERM stay ignored: the switch of the WiFi below must not break off either
if [ -n "$previous" ]; then
  if [ "$previous" = "$version" ]; then say "Installed $version again."; else say "Updated from $previous to $version. To go back: sudo mandeye-remote back"; fi
  say "The app for it: version $app or newer."
  if [ -n "$own_wifi" ] && [ -n "$had_ap" ]; then exit 0; fi
  if [ -z "$own_wifi" ] && [ "$had_address" = "$(cat "$state/address")" ]; then exit 0; fi
fi

if [ -n "$base" ]; then
  case $lidar_net in
    new) say "From the next start the network port eth0 belongs to the lidar (the scanner is 192.168.1.5 there). With a PC on that cable the scanner answers as $(hostname).local";;
    there) ;;
    *) say "Note:        give the network port of the lidar the fixed address 192.168.1.5/24. Setup does that only where NetworkManager is in charge";;
  esac
  say "Restart the scanner once: sudo reboot"
fi

if [ -z "$own_wifi" ]; then
  say "Done. Scan this code with the app:"
  /usr/local/sbin/mandeye-remote qr 2>/dev/null || true
  exit 0
fi

if [ -n "$later" ]; then
  say "Done. There is no WiFi adapter yet. Plug one in now or later: $ssid comes on about half a minute after that."
  say "Code for the app, for then:"
  /usr/local/sbin/mandeye-remote qr 2>/dev/null || true
  systemctl start --no-block mandeye-wifi-again.service 2>/dev/null || true  # it may have been plugged in meanwhile. Waits until this has ended
  exit 0
fi

# --- switch the WiFi, last: whoever works over the old one is cut off here ----------------------------------------------
systemctl try-reload-or-restart NetworkManager.service 2>/dev/null || true
[ "$old_wifi" != replace ] || say "Now $old_ssid goes off and $ssid comes on. If $ssid is not there after two minutes, $old_ssid comes back."
say "Code for the app, for $ssid:"
/usr/local/sbin/mandeye-remote qr 2>/dev/null || true  # the terminal may be gone
code=0; /etc/mandeye-remote/wifi-switch own > "$state/wifi-switch.log" 2>&1 9>&- || code=$?
sync
if [ $code = 0 ]; then
  say "Done. $(tail -1 "$state/wifi-switch.log")" 2>/dev/null || true
else
  say "WARNING: the new access point did not start. See $state/wifi-switch.log and: journalctl -u mandeye-ap" 2>/dev/null || true
  [ ! -f "$state/kept" ] || { say "$old_ssid runs again. Code for the app:"; /usr/local/sbin/mandeye-remote qr; } 2>/dev/null || true
  exit 1
fi
