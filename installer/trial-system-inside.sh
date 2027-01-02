#!/bin/sh
# Runs in the virtual scanner, see trial-system.sh. wlan0 is the scanner's adapter, wlan1 the phone, in its own network world.
set -eu
fail() { echo "  FAIL: $*"; journalctl -b --no-pager -n 25 -u hostapd -u dnsmasq -u 'mandeye-*' | cut -c1-160; ip -br address; cat /var/lib/mandeye-remote/wifi-switch.log 2>/dev/null || true; exit 1; }
ok() { echo "  ok: $*"; }
state=/var/lib/mandeye-remote
setup=/root/bundle/setup.sh
sums() { (cd / && find etc opt/mandeye usr/local -type f 2>/dev/null | grep -vE '^etc/modules-load.d/hwsim|^etc/(ld.so.cache|resolv.conf|group|passwd|shadow|gshadow|hosts|hostname|\.pwd.lock|.*-$)|^etc/(netplan|cloud|systemd/network|ssh)/' | sort | xargs -d '\n' sha256sum); }
phone_stop() { ip netns pids phone 2>/dev/null | xargs -r kill 2>/dev/null || true; sleep 1; }
# joins WiFi NAME PASSWORD like a phone and asks for an address
phone_joins() {
  phone_stop
  ip netns add phone 2>/dev/null || true
  phy=$(cat /sys/class/net/wlan1/phy80211/name 2>/dev/null || true)
  [ -z "$phy" ] || { ip link set wlan1 down; iw phy "$phy" set netns name phone; }
  wpa_passphrase "$1" "$2" > /run/phone.conf
  ip netns exec phone ip address flush dev wlan1; ip netns exec phone ip link set lo up
  ip netns exec phone wpa_supplicant -B -i wlan1 -c /run/phone.conf > /run/wpa.log 2>&1 || true
  until=$(($(date +%s) + 60))
  while [ "$(date +%s)" -lt $until ]; do
    if ip netns exec phone iw dev wlan1 link | grep -q "SSID: $1"; then
      ip netns exec phone busybox udhcpc -i wlan1 -n -q -t 3 -T 2 -s /root/udhcpc > /run/dhcp.log 2>&1 && return 0
    fi
    sleep 1
  done
  return 1
}
phone() { ip netns exec phone "$@"; }
reach() { phone python3 -c 'import socket,sys; socket.create_connection((sys.argv[1], int(sys.argv[2])), 3)' "$1" "$2" 2>/dev/null; }
code() { mandeye-remote qr | grep '^mandeye://'; }
part() { code | sed -n "s/.*[?&]$1=\([^&]*\).*/\1/p"; }
gateway() {  # the app's first question, with the data of the code
  i=0; while [ $i -lt 15 ]; do
    [ "$(phone curl -s -m 3 -o /dev/null -w '%{http_code}' -H "X-Mandeye-Token: $(part token)" "$(part url)/v1/status")" = 200 ] && return 0; sleep 1; i=$((i + 1)); done
  return 1
}
version() { sed -n 's/^__version__ = "\(.*\)"/\1/p' /opt/mandeye-gateway/mandeye_gateway/__init__.py; }
mine() { (cd / && find $(sh /root/bundle/files/back.sh list) opt/mandeye/control_program opt/mandeye/liblivox2_lib.so -type f ! -name '*.pyc' | sort | xargs -d '\n' sha256sum); find /etc/systemd/system -type l -name 'mandeye*' ! -name '*recover*' | sort; }
state() {
  if ! python3 -c 'import zmq, aiohttp' 2>/dev/null; then  # before the first installation
    case $(journalctl -b -u mandeye_controller -o cat --no-pager | grep -o 'to [A-Z_]*$' | tail -1) in *SCANNING) echo recording;; *IDLE) echo idle;; *) echo starting;; esac; return
  fi
  PYTHONPATH=/root/bundle/gateway PYTHONDONTWRITEBYTECODE=1 python3 /root/bundle/files/updater.py state 40
}
until_state() { i=0; until [ "$(state)" = "$1" ]; do i=$((i + 1)); [ $i -lt 90 ] || fail "the recorder is $(state) instead of $1"; sleep 1; done; }
packed() { rm -rf /root/bad; cp -r /root/bundle /root/bad; }  # a version with a fault; then: sealed
sealed() { (cd /root/bad && find . -type f ! -name SHA256SUMS -exec sha256sum {} + > SHA256SUMS); }
goes_back() {  # with /root/bad
  ! sh /root/bad/setup.sh --stop-recording > /tmp/out 2>&1 || fail "a broken version was installed"
  grep -q "Went back to: $(cat /root/old-version)" /tmp/out || { tail -15 /tmp/out; fail "did not go back"; }
  mine | diff /root/old-files - > /tmp/diff || { head /tmp/diff; fail "not as before"; }
  [ ! -e $state/update/pending ] || fail "still pending"; until_state recording; }
power_off_when() { ( while ! eval "$1"; do :; done; echo b > /proc/sysrq-trigger ) & sh $setup --stop-recording ${2:-} > /root/cut-out 2>&1; sleep 5; echo "  the power did not go off: $1"; tail -3 /root/cut-out; }
case $1 in
prepare)
  export DEBIAN_FRONTEND=noninteractive
  cloud-init status --wait >/dev/null || true
  apt-get update -qq; apt-get install -y -qq hostapd dnsmasq dhcpcd5 wpasupplicant iw busybox curl wireless-regdb iputils-ping libpistache0 libserial1 libgpiod2 libzmq5 >/dev/null 2>&1
  modinfo mac80211_hwsim >/dev/null
  echo 'options mac80211_hwsim radios=2' > /etc/modprobe.d/hwsim.conf; echo mac80211_hwsim > /etc/modules-load.d/hwsim.conf
  systemctl disable --now wpa_supplicant >/dev/null 2>&1; systemctl mask wpa_supplicant >/dev/null 2>&1
  # the access point as on the real scanner
  printf 'interface=wlan0\ndriver=nl80211\nssid=TEST-AP\nhw_mode=g\nchannel=6\nieee80211n=1\nwmm_enabled=1\nht_capab=[HT40][SHORT-GI-20][DSSS_CCK-40]\nmacaddr_acl=0\nauth_algs=1\nignore_broadcast_ssid=0\nwpa=2\nwpa_key_mgmt=WPA-PSK\nwpa_passphrase=old pass&word=1\nrsn_pairwise=CCMP\n' > /etc/hostapd/hostapd.conf
  printf 'interface=wlan0\ndomain-needed\nbogus-priv\ndhcp-range=192.168.4.10,192.168.4.150,12h\n' > /etc/dnsmasq.conf
  printf 'interface wlan0  \nstatic ip_address=192.168.4.1/24\nstatic routers=172.24.4.1\nstatic domain_name_servers=8.8.8.8\n' > /etc/dhcpcd.conf
  # Raspberry Pi OS has no systemd-resolved; here it would keep dnsmasq from port 53
  systemctl disable --now systemd-resolved >/dev/null 2>&1; rm -f /etc/resolv.conf; echo nameserver 10.0.2.3 > /etc/resolv.conf
  systemctl unmask hostapd >/dev/null 2>&1; systemctl enable hostapd dnsmasq dhcpcd >/dev/null 2>&1
  printf '#!/bin/sh\n[ "$1" != bound ] || ip address replace "$ip/${mask:-24}" dev "$interface"\n' > /root/udhcpc; chmod +x /root/udhcpc
  ssh-keygen -q -t ed25519 -N '' -f /root/.ssh/phone; cat /root/.ssh/phone.pub >> /root/.ssh/authorized_keys
  useradd -m pi || true;;
prepare_bare)  # only what the trial itself needs, and no_resolved as on Raspberry Pi OS
  export DEBIAN_FRONTEND=noninteractive
  cloud-init status --wait >/dev/null || true
  apt-get update -qq; apt-get install -y -qq network-manager wpasupplicant busybox curl wireless-regdb python3 >/dev/null 2>&1
  modinfo mac80211_hwsim >/dev/null; echo 'options mac80211_hwsim radios=2' > /etc/modprobe.d/hwsim.conf
  systemctl disable --now wpa_supplicant >/dev/null 2>&1; systemctl mask wpa_supplicant >/dev/null 2>&1
  systemctl disable --now systemd-resolved >/dev/null 2>&1 || true; rm -f /etc/resolv.conf; echo nameserver 10.0.2.3 > /etc/resolv.conf
  printf '#!/bin/sh\n[ "$1" != bound ] || ip address replace "$ip/${mask:-24}" dev "$interface"\n' > /root/udhcpc; chmod +x /root/udhcpc
  useradd -m caver;;
bare_place)
  mkdir -p /etc/systemd/system/mandeye_controller.service.d /etc/systemd/system/mandeye-wifi-again.service.d
  printf '[Service]\nEnvironment=MANDEYE_GPIO_SIM=1 MANDEYE_DISABLE_BUZZER=1 MANDEYE_LIDAR_SDK=LIVOX_SDK2 MANDEYE_LIVOX_LISTEN_IP=127.0.0.1\n' > /etc/systemd/system/mandeye_controller.service.d/trial.conf
  printf '[Service]\nEnvironment=BUS=/\n' > /etc/systemd/system/mandeye-wifi-again.service.d/trial.conf  # the simulated adapter is on no bus
  printf '[Service]\nExecStart=/usr/bin/python3 -I /root/livox_sim.py --points-per-second 20000 --device-type 41\nRestart=always\n[Install]\nWantedBy=multi-user.target\n' > /etc/systemd/system/trial-lidar.service
  systemctl daemon-reload; systemctl enable --now trial-lidar >/dev/null 2>&1; sums > /root/before; sync;;
bare_install)
  sums > /root/now
  [ ! -e /opt/mandeye ] && ! ls /sys/class/net/wlan* >/dev/null 2>&1 || fail "not bare"
  ! SUDO_USER=caver sh $setup --country RO > /tmp/out 2>&1 || fail "guessed the kind of scanner"; grep -q -- '--device' /tmp/out || { tail -3 /tmp/out; fail "another reason"; }
  ! sh $setup --country RO --device mandeye-toaster > /tmp/out 2>&1 || fail "accepted an unknown device"
  # a recorder that somebody runs in another way is left alone; a network with the lidar's addresses stops it
  unit=/etc/systemd/system/mandeye_controller.service; printf '[Service]\nExecStart=/bin/sleep 9999\n' > $unit; systemctl daemon-reload
  sh $setup --check | grep -q 'stays as it is: there is none at' || fail "would replace a recorder of another kind"; rm $unit; systemctl daemon-reload
  port=$(ip -o route show default | sed 's/.* dev \([^ ]*\).*/\1/' | head -1); ip address add 192.168.1.55/24 dev "$port"
  ! SUDO_USER=caver sh $setup --country RO --device mandeye-direct-cm5 > /tmp/out 2>&1 || fail "took the address of a network in use"; grep -q -- '--anyway' /tmp/out || { tail -3 /tmp/out; fail "another reason"; }
  ip address del 192.168.1.55/24 dev "$port"
  sums | cmp - /root/now || fail "changed something"
  SUDO_USER=caver sh $setup --country RO --device mandeye-direct-cm5 > /tmp/out 2>&1 || { tail -15 /tmp/out; fail "installation"; }
  grep -E 'Recorder|Note|network port|Restart' /tmp/out | sed 's/^/    /'
  grep -q '^mandeye://.*ssid=mandeye-....&' /tmp/out || fail "no code"; code > /root/first-code
  [ "$(systemctl show -p User --value mandeye_controller)" = caver ] || fail "another user"
  nmcli -g ipv4.addresses,ipv4.link-local connection show mandeye-lidar 2>/dev/null | tr '\n' ' ' | grep -q '192.168.1.5/24 enabled' || { nmcli connection reload; nmcli -g ipv4.addresses,ipv4.link-local connection show mandeye-lidar; }
  ok "installed on a bare $(. /etc/os-release; echo "$PRETTY_NAME")";;
bare_records)
  findmnt -n -o FSTYPE,SOURCE /media/usb | grep vfat || fail "the stick is not at /media/usb"
  until_state recording; sleep 25; n=$(find /media/usb -name '*.laz' -size +1k | wc -l); [ "$n" -gt 0 ] || { ls -R /media/usb | head -20; fail "nothing recorded"; }
  curl -s 127.0.0.1:8003/json/capabilities | grep -q "$(sed -n s/^recorder=//p /root/bundle/RELEASE)" || fail "another recorder"
  system=$(findmnt -n -o SOURCE / | sed 's,/dev/,,'); mandeye-stick "$system" caver | grep -q 'belongs to the system' || fail "would mount the system's own partition"
  disk=$(lsblk -n -o PKNAME "/dev/$system"); for p in /sys/class/block/$disk/$disk*; do mandeye-stick "${p##*/}" caver | grep -q 'belongs to the system' || fail "would mount ${p##*/}"; done
  ok "records on the USB stick by itself ($n files with points)";;
bare_own_build)  # somebody put in another recorder: it is not deleted
  (cat /opt/mandeye/control_program; echo) > /opt/mandeye/own; chmod 755 /opt/mandeye/own; mv /opt/mandeye/own /opt/mandeye/control_program; sum=$(sha256sum < /opt/mandeye/control_program); mandeye-remote uninstall > /tmp/un 2>&1 || { cat /tmp/un; fail uninstall; }
  [ "$sum" = "$(sha256sum < /opt/mandeye/control_program)" ] || fail "the other recorder is gone"; grep -o 'The controller was changed.*stays as it is' /tmp/un; rm -r /opt/mandeye; ok "another recorder stays";;
bare_fault)  # everything goes away again
  packed; printf 'raise SystemExit("broken")\n' > /root/bad/gateway/mandeye_gateway/__main__.py; sed -i 's/time.monotonic() + 60/time.monotonic() + 8/' /root/bad/files/updater.py; sealed
  ! SUDO_USER=caver sh /root/bad/setup.sh --country RO --device mandeye-direct-cm5 > /tmp/out 2>&1 || fail "a broken version was installed"
  grep -q "Went back to: none" /tmp/out || { tail -15 /tmp/out; fail "did not go back"; }; [ ! -e /opt/mandeye/control_program ] && [ ! -e /opt/mandeye-gateway ] || fail "something is left"; ok "went back to nothing";;
no_wifi_yet)  # the original recorder, no access point and no adapter
  systemctl disable --now hostapd dnsmasq >/dev/null 2>&1; rm -f /etc/modules-load.d/hwsim.conf; sed -i "/^interface wlan0/,\$d" /etc/dhcpcd.conf; modprobe -r mac80211_hwsim || true
  mkdir -p /etc/systemd/system/mandeye-wifi-again.service.d; printf '[Service]\nEnvironment=BUS=/\n' > /etc/systemd/system/mandeye-wifi-again.service.d/trial.conf
  sums > /root/before; sync;;
by_cable)
  until_state recording; ! ls /sys/class/net/wlan* >/dev/null 2>&1 || fail "an adapter is there"
  ! sh $setup --stop-recording > /tmp/out 2>&1 || fail "installed without a country"; grep -q country /tmp/out || fail "another reason"
  sh $setup --country RO --stop-recording > /tmp/out 2>&1 || { tail /tmp/out; fail "installation"; }
  grep -q 'no WiFi adapter yet' /tmp/out && grep -q '^mandeye://.*ssid=mandeye-....&' /tmp/out || { tail /tmp/out; fail "no code"; }; code > /root/first-code
  ! cmp -s /root/ctl/control_program /opt/mandeye/control_program || fail "recorder not replaced"; until_state recording; ok "installed without an adapter";;
by_cable_again) sh $setup --stop-recording > /tmp/out 2>&1 || { tail /tmp/out; fail "second installation"; }; code | cmp - /root/first-code || fail "another code"; ok "installed again without an adapter and without options, same code";;
nothing_on_air) ! ip -4 address show dev lo | grep -q 10.55 || fail "the lent address is still there"; [ -z "$(systemctl list-units --failed --no-legend 'mandeye-*')" ] || fail "a service failed"; ok "no service failed";;
bad_adapter)
  mkdir -p /etc/systemd/system/mandeye-ap.service.d; printf '[Service]\nExecStart=\nExecStart=/bin/false\n' > /etc/systemd/system/mandeye-ap.service.d/trial.conf; systemctl daemon-reload
  modprobe mac80211_hwsim; i=0; until journalctl -b -u mandeye-wifi-again -o cat --no-pager | grep -q 'does not start with the adapter'; do i=$((i + 1)); [ $i -lt 120 ] || fail "nothing said"; sleep 1; done
  [ -d /etc/mandeye-remote/waiting ] || fail "waits no longer"; rm -r /etc/systemd/system/mandeye-ap.service.d; systemctl daemon-reload; ok "an adapter that does not work: goes on waiting";;
no_adapter) modprobe -r mac80211_hwsim; sleep 3;;
good_adapter|after_cut)
  [ $1 = after_cut ] || modprobe mac80211_hwsim
  i=0; while [ -d /etc/mandeye-remote/waiting ]; do i=$((i + 1)); [ $i -lt 90 ] || { journalctl -b -u mandeye-wifi-again -o cat --no-pager; fail "the access point did not start"; }; sleep 1; done
  echo mac80211_hwsim > /etc/modules-load.d/hwsim.conf; echo etc/modules-load.d/hwsim.conf > /dev/null
  code | cmp - /root/first-code || fail "another code than the one printed at the installation"; sleep 20; ! ip -4 address show dev wlan0 | grep 169.254 || fail "dhcpcd gives the adapter an address"; ok "the access point started $i s after the adapter came";;
cut_plug) echo mac80211_hwsim > /etc/modules-load.d/hwsim.conf; sync
  ( while ! grep -q '^interface=wlan' /etc/mandeye-remote/hostapd.conf 2>/dev/null; do :; done; echo b > /proc/sysrq-trigger ) & modprobe mac80211_hwsim; sleep 30; echo "  the power did not go off";;
place)  # the controller as `make install` leaves it: no Debian package
  mkdir -p /opt/mandeye; cp /root/ctl/control_program /root/ctl/liblivox2_lib.so /opt/mandeye/
  for f in /root/ctl/*.so*; do case $f in */liblivox2_lib.so) ;; *) cp -a "$f" /usr/lib/;; esac; done; ldconfig
  # the real recorder: simulated buttons and lidar, a memory disk as the stick. Its profile begins to record by itself.
  mkdir -p /media/usb /etc/systemd/system/mandeye_controller.service.d; echo "tmpfs /media/usb tmpfs size=300m,uid=$(id -u pi),gid=$(id -g pi) 0 0" >> /etc/fstab; mount /media/usb
  printf '[Unit]\nDescription=Mandeye\nAfter=multi-user.target\n[Service]\nUser=pi\nExecStartPre=/bin/sleep 5\nExecStart=/opt/mandeye/control_program\nStandardInput=null\nRestart=always\n[Install]\nWantedBy=multi-user.target\n' > /etc/systemd/system/mandeye_controller.service
  printf '[Service]\nEnvironment=MANDEYE_GPIO_SIM=1 MANDEYE_DISABLE_BUZZER=1 MANDEYE_LIDAR_SDK=LIVOX_SDK2 MANDEYE_LIVOX_LISTEN_IP=127.0.0.1\n' > /etc/systemd/system/mandeye_controller.service.d/trial.conf
  printf '[Service]\nExecStart=/usr/bin/python3 -I /root/livox_sim.py --points-per-second 20000 --device-type 41\nRestart=always\n[Install]\nWantedBy=multi-user.target\n' > /etc/systemd/system/trial-lidar.service
  systemctl daemon-reload; systemctl enable --now trial-lidar mandeye_controller >/dev/null 2>&1
  sums > /root/before; sync;;
old_works)
  phone_joins TEST-AP 'old pass&word=1' || fail "the old access point does not work"
  reach 192.168.4.1 22 || fail "no SSH over the old access point"
  ! grep -q mandeye /etc/dhcpcd.conf || fail "line left in dhcpcd.conf"
  ok "phone joins the old access point, SSH answers";;
refuses)
  ! sh $setup --interface wlan0 --country RO > /tmp/out 2>&1 || fail "installed without asking about the access point"
  grep -q 'TEST-AP. Choose' /tmp/out || { cat /tmp/out; fail "no choice shown"; }
  sums | cmp - /root/before || fail "changed something"
  sh $setup --check --interface wlan0 | grep -E 'Controller|Profile|WiFi|already|Plan' | sed 's/^/    /'
  ok "stops and asks when there is an access point";;
replace)  # over SSH through the WiFi that goes away
  phone_joins TEST-AP 'old pass&word=1' || fail "phone cannot join"
  # the lidar on the scanner's fixed network: nothing may disturb it, a recording may be running
  ip netns add lidar; ip link add eth0 type veth peer name lidar netns lidar
  ip address add 192.168.1.5/24 dev eth0; ip link set eth0 up
  ip netns exec lidar ip address add 192.168.1.10/24 dev lidar; ip netns exec lidar ip link set lidar up; sleep 12
  ping -i 0.05 192.168.1.10 > /run/lidar.log 2>&1 & lidar=$!
  phone timeout 300 ssh -tt -i /root/.ssh/phone -o StrictHostKeyChecking=no -o ServerAliveInterval=3 -o ServerAliveCountMax=3 root@192.168.4.1 \
    "sh $setup --interface wlan0 --country RO --replace-wifi --stop-recording" > /tmp/out 2>&1 </dev/null || true
  grep -q '^mandeye://' /tmp/out || { tail /tmp/out; fail "no code before the switch"; }
  i=0; while pgrep -f wifi-switch >/dev/null && [ $i -lt 90 ]; do sleep 1; i=$((i + 1)); done
  sed 's/^/    /' $state/wifi-switch.log | grep GHz || true
  kill -INT $lidar; sleep 1; lost=$(sed -n 's/^\([0-9]*\) packets transmitted, \([0-9]*\) received.*/\1 \2/p' /run/lidar.log)
  [ -n "$lost" ] && [ $((${lost% *} - ${lost#* })) -le 1 ] || { tail -3 /run/lidar.log; fail "the lidar's network was disturbed"; }
  ok "lidar's network not disturbed (sent and received: $lost)"
  ! cmp -s /root/ctl/control_program /opt/mandeye/control_program || fail "controller not replaced"
  ok "installed over the old WiFi";;
own_works)
  phone_joins "$(part ssid)" "$(part password)" || { cat /run/wpa.log /run/dhcp.log; fail "the new access point does not work"; }
  gateway || fail "gateway does not answer the phone"
  ! reach 10.55.0.1 22 || fail "SSH reachable"; ! reach 10.55.0.1 8003 || fail "controller reachable"
  ! ip -4 address show dev wlan0 | grep -q 192.168.4.1 || fail "old address still there"
  for s in hostapd dnsmasq; do ! systemctl is-active --quiet $s || fail "$s still runs"; done
  ok "phone joins the new access point ($(iw dev wlan0 info | sed -n 's/.*channel \([0-9]*\).*/channel \1/p')), gateway answers, SSH and controller closed";;
logs_and_statistics)  # with systemd, its journal and a radio, and only the rights of the service
  get() { phone curl -s -m 25 -H "X-Mandeye-Token: $(part token)" "$(part url)/v1/$1"; }
  put() { phone curl -s -m 9 -X PUT -H "X-Mandeye-Token: $(part token)" -H 'Content-Type: application/json' -d "$1" "$(part url)/v1/switches"; }
  get 'logs?part=phone&start=0&level=all' > /run/answer; grep -q 'listening on' /run/answer || { head -c 600 /run/answer; fail "no log of the service"; }
  get 'logs?part=kernel&start=0&level=all' | grep -q . || fail "no log of the kernel"
  get 'logs?part=wifi&start=0&level=all' > /run/answer; ! grep -qF "$(part password)" /run/answer && ! grep -qF "$(part token)" /run/answer || fail "a secret in the log"
  get statistics > /run/statistics; python3 -c '
import json; x = json.load(open("/run/statistics")); w = x["wifi"]; print("    signal", w and w["signal_dbm"], "dBm; services", [(s["name"], s["cpu"], s["memory_mb"], s["restarts"]) for s in x["services"]])
assert w and w["signal_dbm"] < 0, w
assert all(s["running"] and s["memory_mb"] and s["cpu"] is not None and s["restarts"] is not None for s in x["services"] if s["name"] in ("recorder", "phone")), x["services"]' || fail "statistics"
  put '{"statistics": false}' | grep -q '"statistics": *"off"' || fail "not switched off"
  [ "$(find /var/lib/mandeye-gateway -printf '%m %U %f\n' | sort | tr '\n' ,)" = "$(printf '644 %s statistics-off,700 %s mandeye-gateway,' "$(id -u pi)" "$(id -u pi)")" ] || { ls -laR /var/lib/mandeye-gateway; fail "kept in another way"; }
  systemctl restart mandeye-gateway; gateway || fail "gateway does not answer"
  get statistics | grep -q 'switched off' || fail "on again after a restart"
  mandeye-remote statistics off >/dev/null; gateway || fail "gateway does not answer"; put '{"statistics": true}' >/dev/null; get statistics | grep -q '"error"\|orbidden\|settings' || fail "the app may allow what the settings forbid"
  mandeye-remote statistics on >/dev/null; gateway || fail "gateway does not answer"; get statistics | grep -q '"services"' || fail "not on again"
  ok "logs, statistics and their switches with the rights of the service";;
replug)
  phone_stop; ip netns delete phone 2>/dev/null || true; sleep 1
  modprobe -r mac80211_hwsim; sleep 2; ! systemctl is-active --quiet mandeye-ap || fail "access point runs without adapter"
  sleep 35; modprobe mac80211_hwsim; ok "adapter pulled out for 37 s and plugged in again";;
again)
  a=$(code); sh $setup --interface wlan0 --country RO --stop-recording > /tmp/out 2>&1 || { tail /tmp/out; fail "second installation"; }
  [ "$a" = "$(code)" ] || fail "second installation changed the code"; ok "installed again, same code";;
no_5ghz) mkdir -p /etc/systemd/system/mandeye-ap.service.d; printf '[Service]\nExecStartPre=/bin/grep -q channel=6 /etc/mandeye-remote/hostapd.conf\n' > /etc/systemd/system/mandeye-ap.service.d/trial.conf;;
broken) mkdir -p /etc/systemd/system/mandeye-ap.service.d; printf '[Service]\nExecStart=\nExecStart=/bin/false\n' > /etc/systemd/system/mandeye-ap.service.d/trial.conf; sums > /root/before;;
replace_fails)
  ! sh $setup --interface wlan0 --country RO --replace-wifi --stop-recording > /tmp/out 2>&1 || fail "reported success"
  tail -1 /tmp/out | grep -q 'ssid=TEST-AP' || { tail -3 /tmp/out; fail "no code for the old access point"; }; ok "gives up and brings the old one back";;
keep)
  i=0; until ip -4 address show dev wlan0 | grep -q inet || [ $i -ge 30 ]; do sleep 1; i=$((i + 1)); done  # dhcpcd sets it some seconds after the start
  sh $setup --interface wlan0 --keep-wifi --stop-recording > /tmp/out 2>&1 || { tail /tmp/out; fail install; }; ok installed;;
kept_works)
  printf '%s' "$(code)" | grep -q 'url=http://192.168.4.1:8080&.*ssid=TEST-AP&password=old%20pass%26word%3D1&' || fail "wrong code"
  phone_joins TEST-AP 'old pass&word=1' || fail "phone cannot join"
  gateway || fail "gateway does not answer"; reach 192.168.4.1 22 || fail "SSH closed"
  ok "gateway and SSH answer over the old access point";;
extras)  # a camera service without a camera, as the controller's packages leave it
  mkdir -p /opt/mandeye/extras
  printf '#!/bin/sh\necho "password: hunter2"; echo "[0:1] ERROR: No cameras were identified on the system." >&2; exit 1\n' > /opt/mandeye/extras/mandeye_libcamera; chmod +x /opt/mandeye/extras/mandeye_libcamera
  for n in mandeye_libcamera_cam0 mandeye_oled_status; do
    [ $n = mandeye_oled_status ] && run="/bin/sleep 9999" || run=/opt/mandeye/extras/mandeye_libcamera
    printf '[Service]\nExecStartPre=/bin/sleep 2\nExecStart=%s\nRestart=always\n[Install]\nWantedBy=multi-user.target\n' "$run" > /etc/systemd/system/$n.service
  done
  systemctl daemon-reload; systemctl enable --now mandeye_oled_status 2>/dev/null; mandeye-remote extras camera0 on 2>/dev/null; sleep 31  # the service asks every 30 s
  mandeye-remote extras | sed 's/^/    /'
  mandeye-remote extras | grep -Eq '^camera0 +on .*started again [0-9]+ times' && mandeye-remote extras | grep -Eq '^display +on .*runs$' && [ "$(mandeye-remote extras | wc -l)" = 2 ] || fail "wrong list"
  ask() { phone curl -s -m 20 -H "X-Mandeye-Token: $(part token)" "$(part url)/v1/statistics" | python3 -c 'import json, sys; t = sys.stdin.read(); assert "hunter2" not in t; print([(e["name"], e["reason"]) for e in json.loads(t)["extras"]])'; }
  [ "$(ask)" = "[('camera0', 'no_camera')]" ] || fail "the app is told: $(ask)"
  for wrong in "ssh off" "mandeye_controller off" "camera1 off" "camera0" "camera0 maybe" "camera0;reboot off"; do
    # shellcheck disable=SC2086
    ! mandeye-remote extras $wrong > /dev/null 2>&1 || fail "accepted: $wrong"
  done
  mandeye-remote extras camera0 off 2>/dev/null; ! systemctl is-enabled --quiet mandeye_libcamera_cam0 || fail "still enabled"
  [ "$(systemctl show -p ActiveState --value mandeye_libcamera_cam0)" = inactive ] || fail "still runs"
  sleep 31; [ "$(ask)" = "[]" ] || fail "still told: $(ask)"
  systemctl disable --now mandeye_oled_status 2>/dev/null; rm -r /opt/mandeye/extras /etc/systemd/system/mandeye_libcamera_cam0.service /etc/systemd/system/mandeye_oled_status.service; systemctl daemon-reload
  ok "named with the reason, listed, switched off";;
app_switches_off)
  ask() { phone curl -s -m 20 -X POST -H "X-Mandeye-Token: $(part token)" -d "$1" "$(part url)/v1/power/off"; }
  until_state recording; ask '{"anyway": true}' | grep -q '"reason": "not_idle"' || fail "switched off during a recording"
  systemctl stop mandeye_controller; sleep 6  # now nobody knows whether something is being recorded
  ask '{}' | grep -q '"reason": "offline"' || fail "switched off without knowing the state"
  mandeye-remote poweroff off; ask '{"anyway": true}' | grep -q '"reason": "no_reaction"' || fail "not refused after poweroff off"
  sh $setup --interface wlan0 --country RO --stop-recording > /tmp/out 2>&1 || { tail /tmp/out; fail "another installation"; }
  ! systemctl is-active --quiet mandeye-poweroff.path || fail "another installation allowed it again"
  mandeye-remote poweroff on; systemctl restart mandeye-gateway; gateway || fail "gateway does not answer" # its folder in /run is made anew
  ask '{"anyway": true}' | grep -q '"result": "accepted"' || fail "not switched off"
  ok "refused during a recording and while the state is not known, then accepted";;
kept_replug)  # Debian's hostapd keeps the interface that is gone
  phone_stop; ip netns delete phone 2>/dev/null || true; sleep 1
  modprobe -r mac80211_hwsim; sleep 12; modprobe mac80211_hwsim; sleep 8
  journalctl -b -u mandeye-wifi-again --no-pager -o cat | grep -E 'hostapd' | sed 's/^/    /' || true
  ok "adapter pulled out for 12 s and plugged in again";;
usb2_choice)
  systemctl is-enabled --quiet mandeye-usb-stick || fail "stick service not enabled"
  mandeye-remote usb2 off >/dev/null 2>&1; sh $setup --interface wlan0 --keep-wifi --stop-recording > /tmp/out 2>&1 || { tail /tmp/out; fail "another installation"; }
  ! systemctl is-enabled --quiet mandeye-usb-stick || fail "another installation switched it on again"
  ok "usb2 off stays off";;
recording)
  until_state recording; mine > /root/old-files; version > /root/old-version; code > /root/old-code
  ! sh $setup > /tmp/out 2>&1 || fail "updated during a recording"; grep -q 'is recording' /tmp/out || { tail -5 /tmp/out; fail "another reason"; }
  mine | cmp - /root/old-files || fail "changed something during a recording"; [ "$(state)" = recording ] || fail "the recording was disturbed"
  ok "refused during a recording, which goes on";;
old_install|old_install_keep)
  until_state recording; old=/root/old
  stop= ; ! grep -q -- --stop-recording "$old/setup.sh" || stop=--stop-recording  # since 0.4.10 it does not install during a recording
  if [ $1 = old_install ]; then sh "$old/setup.sh" --interface wlan0 --country RO --replace-wifi $stop > /tmp/out 2>&1 || { tail /tmp/out; fail "old installation"; }
  else i=0; until ip -4 address show dev wlan0 | grep -q inet || [ $i -ge 30 ]; do sleep 1; i=$((i + 1)); done; sh "$old/setup.sh" --interface wlan0 --keep-wifi $stop > /tmp/out 2>&1 || { tail /tmp/out; fail "old installation"; }; fi
  # what the owner chose afterwards must stay
  mandeye-remote live off 2>/dev/null
  ! grep -q "poweroff on" /usr/local/sbin/mandeye-remote || { mandeye-remote poweroff off 2>/dev/null; touch /root/no-poweroff; }  # not in 0.3.0
  sed -i 's/^scanner_name = .*/scanner_name = "cave"/' /etc/mandeye-gateway.toml
  ! grep -q '|rest\|rest MINUTES' /usr/local/sbin/mandeye-remote || mandeye-remote rest off > /dev/null
  ok "version $(version) installed";;
update_new)  # without any choice, from the one file
  until_state recording; was=$(systemctl show -p MainPID --value mandeye_controller); cp /etc/mandeye-gateway.toml /root/settings; c=$(code); v=$(version); cs=$(sha256sum < /opt/mandeye/control_program)
  files=$(ls -R /media/usb | wc -l); sh $setup --stop-recording > /tmp/out 2>&1 || { tail -15 /tmp/out; fail "update"; }
  grep -E 'Recorder:|Updated|Note:  .*(tried|answer)' /tmp/out | sed 's/^/    /'
  [ ! -e /root/no-poweroff ] || ! systemctl is-enabled --quiet mandeye-poweroff.path || fail "the app may switch the scanner off again"
  [ "$(version)" = "$(sed -n s/^version=//p /root/bundle/RELEASE)" ] && [ "$c" = "$(code)" ] && cmp /root/settings /etc/mandeye-gateway.toml || fail "code or settings changed"
  ! systemctl is-enabled --quiet mandeye-live && ! systemctl is-active --quiet mandeye-live || fail "switched on again what the owner switched off"
  if grep -q 'up to date' /tmp/out; then [ "$was" = "$(systemctl show -p MainPID --value mandeye_controller)" ] || fail "restarted a recorder that stays the same"
  else [ "$cs" != "$(sha256sum < /opt/mandeye/control_program)" ] || fail "recorder not replaced"; until_state recording; fi
  curl -s 127.0.0.1:8003/json/capabilities | grep -q "$(sed -n s/^recorder=//p /root/bundle/RELEASE)" || fail "another recorder runs"
  [ "$(ls -R /media/usb | wc -l)" -gt "$files" ] || [ "$files" -gt 5 ] || fail "no recording saved"
  [ ! -e $state/update/pending ] || fail "still pending"; ok "updated from $v to $(version), settings and code as before";;
back)
  [ "$(state)" != recording ] || { ! mandeye-remote back >/dev/null 2>&1 || fail "went back during a recording"; curl -s 127.0.0.1:8003/trig/stop_bag >/dev/null; until_state idle; }
  mandeye-remote back > /tmp/out 2>&1 || { cat /tmp/out; fail "back"; }
  mine | diff /root/old-files - > /tmp/diff || { head /tmp/diff; fail "not as before"; }; [ "$(code)" = "$(cat /root/old-code)" ] || fail "another code"
  ok "$(tail -1 /tmp/out)";;
broken_service) packed; echo 'raise SystemExit("broken")' > /root/bad/gateway/mandeye_gateway/__main__.py; sealed; goes_back; ok "a service that does not begin: went back by itself";;
broken_recorder)
  packed; for d in /root/bad/controller/bookworm/*; do h=$(sed -n s/^recorder=//p /root/bad/RELEASE); cp $d/liblivox2_lib.so $d/control_program; printf '\n%s\n' "$h" >> $d/control_program; done
  sed -i 's/time.monotonic() + 150/time.monotonic() + 25/' /root/bad/files/updater.py; sealed; goes_back; ok "a recorder that does not begin: went back by itself";;
broken_access_point) packed; echo 'no_such_setting=1' >> /root/bad/files/hostapd.conf; sealed; goes_back; ok "an access point that does not begin: went back by itself";;
replace_unseen)  # the terminal is gone from the beginning
  ! sh $setup --interface wlan0 --country RO --replace-wifi --stop-recording > /dev/full 2>&1 < /dev/null || [ -z "$(cat $state/ssid)" ] || true
  systemctl is-enabled --quiet mandeye-ap || fail "the access point was not switched on"; ok "installed without a terminal";;
ctrl_c_back)  # in the moment when the files of the new version are gone and the old ones not yet there
  curl -s 127.0.0.1:8003/trig/stop_bag >/dev/null; until_state idle
  python3 -c '
import os, signal, subprocess, time
p = subprocess.Popen(["mandeye-remote", "back"], start_new_session=True, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
while os.path.exists("/opt/mandeye-gateway/qr.py") and p.poll() is None: pass
os.killpg(p.pid, signal.SIGINT); print("    Ctrl-C in the middle, still running:", p.poll() is None); p.wait()' || fail "back"
  mine | diff /root/old-files - > /tmp/diff || { head /tmp/diff; fail "not as before"; }; [ ! -e $state/update/pending ] || fail "still pending"; ok "went back all the same";;
found_pending)  # an update that was killed is found later, while the scanner records
  [ "$(state)" = recording ] || curl -s 127.0.0.1:8003/trig/start_bag > /dev/null; until_state recording; touch $state/update/pending; mine > /root/now-files
  ! sh $setup > /tmp/out 2>&1 || fail "went on during a recording"; grep -q 'is recording' /tmp/out || { tail -5 /tmp/out; fail "another reason"; }
  mine | cmp - /root/now-files || fail "changed something"; [ "$(state)" = recording ] || fail "the recording was ended"
  sh $setup --stop-recording > /tmp/out 2>&1 || { tail -15 /tmp/out; fail "update"; }
  grep -q 'Went back to' /tmp/out && grep -q 'Updated from' /tmp/out || { cat /tmp/out; fail "did not go back first"; }; ok "asks first, then goes back and updates";;
cut_back)  # the links that switch the services on are gone, and that is on the disk
  curl -s 127.0.0.1:8003/trig/stop_bag >/dev/null; until_state idle
  ( while [ -e /etc/systemd/system/multi-user.target.wants/mandeye-gateway.service ]; do :; done; echo s > /proc/sysrq-trigger; sync -f /etc; echo b > /proc/sysrq-trigger ) &
  mandeye-remote back > /tmp/out 2>&1; sleep 5; echo "  the power did not go off";;
cut_begin) touch /root/perhaps-nothing; sync; power_off_when '[ -e $state/update/pending ]';;
cut_files) power_off_when '[ -e $state/update/pending ] && [ "$(version 2>/dev/null)" = "$(cat $state/update/to)" ] && [ -e /opt/mandeye-gateway/track-lib/numpy ]';;
cut_recorder) h=$(sha256sum < /opt/mandeye/control_program); export h; power_off_when '[ "$(sha256sum < /opt/mandeye/control_program)" != "$h" ]';;
cut_waiting) power_off_when 'grep -q "Waiting for the recorder" /root/cut-out';;
cut_twice)  # and once more while the next start goes back
  mkdir -p /etc/systemd/system/mandeye-update-recover.service.d
  printf '[Service]\nExecStartPre=/bin/sh -c "[ -e /root/second ] || { touch /root/second; sync; (while [ -e /opt/mandeye-gateway ]; do :; done; while [ ! -e /opt/mandeye-gateway/gateway ] \&\& [ ! -e /opt/mandeye-gateway/mandeye_gateway ]; do :; done; echo b > /proc/sysrq-trigger) \& }"\n' | sed 's/\\&/\&/g' > /etc/systemd/system/mandeye-update-recover.service.d/trial.conf
  systemctl daemon-reload; sync; power_off_when '[ -e $state/update/pending ] && [ "$(version 2>/dev/null)" = "$(cat $state/update/to)" ] && [ -e /opt/mandeye-gateway/track-lib/numpy ]';;
cut_first) until_state recording; echo none > /root/old-version; : > /root/old-files; power_off_when '[ -e $state/update/pending ] && [ "$(version 2>/dev/null)" = "$(cat $state/update/to)" ] && [ -e /opt/mandeye-gateway/track-lib/numpy ]' "--interface wlan0 --country RO --replace-wifi";;
came_back)
  rm -rf /etc/systemd/system/mandeye-update-recover.service.d; journalctl -b -u mandeye-update-recover -o cat --no-pager | grep -i 'went' | sed 's/^/    /' || true
  [ ! -e $state/update/pending ] || fail "still pending"; tail -1 $state/update/history 2>/dev/null | grep -q 'after an interrupted update' || [ -e /root/perhaps-nothing ] || fail "did not go back at the start"
  if [ "$(cat /root/old-version)" = none ]; then [ ! -e /opt/mandeye-gateway ] || fail "something is left"
  else mine | diff /root/old-files - > /tmp/diff || { head /tmp/diff; fail "not as before"; }; fi
  [ -z "$(systemctl list-units --failed --no-legend 'mandeye*')" ] || { systemctl list-units --failed --no-legend; fail "a service failed"; }
  until_state recording; rm -f /root/perhaps-nothing; ok "the version from before is back after a power cut, and records";;
uninstall) mandeye-remote uninstall > /tmp/un 2>&1 || { cat /tmp/un; fail uninstall; }; sed 's/^/    /' /tmp/un;;
same)
  sums > /root/after; ! diff /root/before /root/after | grep '^<' || fail "changed or removed something that was there before"
  # packages stay installed, with their files
  ! diff /root/before /root/after | sed -n "s/^> [0-9a-f]*  //p" | grep -iE 'mandeye|dhcpcd|hostapd|dnsmasq|livox|lidar' | while read -r f; do dpkg -S "/$f" >/dev/null 2>&1 || echo "$f"; done | grep . || fail "left files behind"
  ok "every file as before";;
esac
