#!/bin/sh
# Runs in the virtual scanner, see trial-system.sh. wlan0 is the scanner's adapter, wlan1 the phone, in its own network world.
set -eu
fail() { echo "  FAIL: $*"; journalctl -b --no-pager -n 25 -u hostapd -u dnsmasq -u 'mandeye-*' | cut -c1-160; ip -br address; cat /var/lib/mandeye-remote/wifi-switch.log 2>/dev/null || true; exit 1; }
ok() { echo "  ok: $*"; }
state=/var/lib/mandeye-remote
setup=/root/bundle/setup.sh
sums() { (cd / && find etc opt/mandeye usr/local -type f | grep -vE '^etc/(ld.so.cache|resolv.conf|group|passwd|shadow|gshadow|hosts|hostname|\.pwd.lock|.*-$)|^etc/(netplan|cloud|systemd/network|ssh)/' | sort | xargs -d '\n' sha256sum); }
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
place)  # the controller as `make install` leaves it: no Debian package
  mkdir -p /opt/mandeye; cp /root/ctl/control_program /root/ctl/liblivox2_lib.so /opt/mandeye/
  for f in /root/ctl/*.so*; do case $f in */liblivox2_lib.so) ;; *) cp -a "$f" /usr/lib/;; esac; done; ldconfig
  printf '[Unit]\nDescription=stand-in\n[Service]\nUser=pi\nExecStart=/usr/bin/python3 -m http.server 8003 -d /var/empty\n[Install]\nWantedBy=multi-user.target\n' > /etc/systemd/system/mandeye_controller.service
  mkdir -p /var/empty; systemctl enable --now mandeye_controller >/dev/null 2>&1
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
  phone timeout 100 ssh -tt -i /root/.ssh/phone -o StrictHostKeyChecking=no -o ServerAliveInterval=3 -o ServerAliveCountMax=3 root@192.168.4.1 \
    "sh $setup --interface wlan0 --country RO --replace-wifi" > /tmp/out 2>&1 </dev/null || true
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
  a=$(code); sh $setup --interface wlan0 --country RO > /tmp/out 2>&1 || { tail /tmp/out; fail "second installation"; }
  [ "$a" = "$(code)" ] || fail "second installation changed the code"; ok "installed again, same code";;
no_5ghz) mkdir -p /etc/systemd/system/mandeye-ap.service.d; printf '[Service]\nExecStartPre=/bin/grep -q channel=6 /etc/mandeye-remote/hostapd.conf\n' > /etc/systemd/system/mandeye-ap.service.d/trial.conf;;
broken) mkdir -p /etc/systemd/system/mandeye-ap.service.d; printf '[Service]\nExecStart=\nExecStart=/bin/false\n' > /etc/systemd/system/mandeye-ap.service.d/trial.conf; sums > /root/before;;
replace_fails)
  ! sh $setup --interface wlan0 --country RO --replace-wifi > /tmp/out 2>&1 || fail "reported success"
  tail -1 /tmp/out | grep -q 'ssid=TEST-AP' || { tail -3 /tmp/out; fail "no code for the old access point"; }; ok "gives up and brings the old one back";;
keep)
  i=0; until ip -4 address show dev wlan0 | grep -q inet || [ $i -ge 30 ]; do sleep 1; i=$((i + 1)); done  # dhcpcd sets it some seconds after the start
  sh $setup --interface wlan0 --keep-wifi > /tmp/out 2>&1 || { tail /tmp/out; fail install; }; ok installed;;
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
  # the stand-in is no controller, so nobody knows whether something is being recorded
  ask '{}' | grep -q '"reason": "offline"' || fail "switched off without knowing the state"
  mandeye-remote poweroff off; ask '{"anyway": true}' | grep -q '"reason": "no_reaction"' || fail "not refused after poweroff off"
  sh $setup --interface wlan0 --country RO > /tmp/out 2>&1 || { tail /tmp/out; fail "another installation"; }
  ! systemctl is-active --quiet mandeye-poweroff.path || fail "another installation allowed it again"
  mandeye-remote poweroff on; systemctl restart mandeye-gateway; gateway || fail "gateway does not answer" # its folder in /run is made anew
  ask '{"anyway": true}' | grep -q '"result": "accepted"' || fail "not switched off"
  ok "refused while the state is not known, then accepted";;
kept_replug)  # Debian's hostapd keeps the interface that is gone
  phone_stop; ip netns delete phone 2>/dev/null || true; sleep 1
  modprobe -r mac80211_hwsim; sleep 12; modprobe mac80211_hwsim; sleep 8
  journalctl -b -u mandeye-wifi-again --no-pager -o cat | grep -E 'hostapd' | sed 's/^/    /' || true
  ok "adapter pulled out for 12 s and plugged in again";;
usb2_choice)
  systemctl is-enabled --quiet mandeye-usb-stick || fail "stick service not enabled"
  mandeye-remote usb2 off >/dev/null 2>&1; sh $setup --interface wlan0 --keep-wifi > /tmp/out 2>&1 || { tail /tmp/out; fail "another installation"; }
  ! systemctl is-enabled --quiet mandeye-usb-stick || fail "another installation switched it on again"
  ok "usb2 off stays off";;
uninstall) mandeye-remote uninstall > /tmp/un 2>&1 || { cat /tmp/un; fail uninstall; }; sed 's/^/    /' /tmp/un;;
same)
  sums > /root/after; ! diff /root/before /root/after | grep '^<' || fail "changed or removed something that was there before"
  ! diff /root/before /root/after | grep '^>' | grep -iE 'mandeye|dhcpcd|hostapd|dnsmasq' || fail "left files behind"
  ok "every file as before";;
esac
