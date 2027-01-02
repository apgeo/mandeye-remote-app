#!/bin/bash
# Runs in the container with qemu, see trial-pc.sh. The container is the PC.
set -eu
say() { echo "$(date +%T) $*"; }
fail() { say "FAIL: $*"; tail -n 30 /run/out 2>/dev/null | cut -c1-180 || true; ssh_ "ip -br address; nmcli device; journalctl -b -u NetworkManager --no-pager -n 15" 2>/dev/null | cut -c1-180; exit 1; }
mkdir -p /run/t "/run/my downloads"; cd /run/t
ssh_() { ssh -q -p 2222 -i /cache/key -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=3 root@127.0.0.1 "$@"; }
answer() { for _ in $(seq 120); do ssh_ true 2>/dev/null && return 0; sleep 1; done; fail "no answer"; }
restart() { ssh_ "sync; reboot" || true; sleep 4; answer; }
ip tuntap add cable0 mode tap; ip link set cable0 up
printf "#cloud-config\ndisable_root: false\nssh_authorized_keys: [\"%s\"]\nusers:\n  - name: root\n    ssh_authorized_keys: [\"%s\"]\n" "$(cat /cache/key.pub)" "$(cat /cache/key.pub)" > user
printf "instance-id: trial\nlocal-hostname: scanner\n" > meta; cloud-localds seed.iso user meta
qemu-img create -q -f qcow2 -F qcow2 -b /cache/bare-$1.qcow2 run.qcow2; truncate -s 400M stick.img; mkfs.vfat -n STICK stick.img > /dev/null
qemu-system-x86_64 -enable-kvm -cpu host -smp 2 -m 1536 -display none -serial file:console -daemonize -pidfile pid \
  -drive file=run.qcow2,if=virtio,cache=unsafe -drive file=seed.iso,if=virtio,format=raw,readonly=on -device qemu-xhci -drive if=none,id=stick,format=raw,file=stick.img -device usb-storage,drive=stick \
  -nic user,model=virtio-net-pci,restrict=on,hostfwd=tcp:127.0.0.1:2222-:22 -monitor tcp:127.0.0.1:4444,server,nowait -nic tap,id=cable,ifname=cable0,script=no,downscript=no,model=virtio-net-pci,mac=52:54:00:00:00:99
say "== from a PC, bare Debian $1"; answer
ssh_ "cat > /root/inside.sh" < /inside.sh; tar c -C / ctl livox_sim.py | ssh_ "tar x -C /root"; tar c -C / bundle/gateway bundle/files bundle/RELEASE | ssh_ "tar x -C /root"
ssh_ "printf \"[Match]\nMACAddress=52:54:00:00:00:99\n[Link]\nName=eth0\n\" > /etc/systemd/network/10-cable.link; echo caver:secret | chpasswd; echo \"caver ALL=(ALL) NOPASSWD: ALL\" > /etc/sudoers.d/caver
  printf \"PasswordAuthentication yes\n\" > /etc/ssh/sshd_config.d/00-trial.conf; update-initramfs -u >/dev/null 2>&1; sh /root/inside.sh bare_place"
restart
# the PC: the files in a folder with a space; the password comes from a program instead of a person
cp /pc/* "/run/my downloads/"; cp /bundle.run "/run/my downloads/mandeye-remote-$(date +%y.%m.%d)-arm64.run"
printf "#!/bin/sh\necho secret\n" > /run/ask; chmod +x /run/ask; export SSH_ASKPASS=/run/ask SSH_ASKPASS_REQUIRE=force HOME=/root
pc() { echo "${say_:-y}" | sh "/run/my downloads/install-on-scanner.sh" "$@" > /run/out 2>&1; }
sleep 20
pc caver@find --check || fail "look"; grep -q "Found: fe80" /run/out || fail "not found"; grep -E "Found|Plan|Version|Recorder" /run/out | cut -c1-150
ssh_ "[ ! -e /opt/mandeye ] && ls /tmp/mandeye-remote-* 2>/dev/null | grep ." && fail "looking left something"; echo "  ok: found over the cable, looked at, nothing left there"
if [ -n "${WAIT:-}" ]; then  # so long that it has given up on the cable. Then the user pulls it and plugs it in again
  sleep "$WAIT"; ssh_ "ip -br address show eth0; nmcli -t device | grep eth0"
  (sleep 15; exec 3<>/dev/tcp/127.0.0.1/4444; echo "set_link cable off" >&3; sleep 3; echo "set_link cable on" >&3; sleep 1) &
  pc caver@find --check || fail "not found after the cable was plugged in again"; echo "  ok: found after the cable was pulled and plugged in again"
fi
! say_=n pc caver@find --country RO --device mandeye-direct-cm5 || fail "installed without a yes"; grep "This is" /run/out || fail "no question"; ssh_ "[ ! -e /opt/mandeye ]" || fail "something was installed"; echo "  ok: nothing installed when the answer is no"
before=$(date +%s); pc caver@find --country RO --device mandeye-direct-cm5 || fail "installation ($?)"
grep -q "^mandeye://" /run/out || fail "no code"; grep -q "connection broke" /run/out && fail "the connection broke"; echo "  ok: installed from the PC in $(($(date +%s) - before)) s"
ssh_ "ip -br address show eth0; nmcli -t device | grep eth0"
restart; sleep 20
pc caver@find --check || fail "not found after the restart"; grep -E "Version|Recorder" /run/out | cut -c1-150; echo "  ok: found again after the restart, with the lidar network in use"
sleep 240; pc caver@find --check || fail "not found after four minutes"; echo "  ok: still found after four more minutes"
ssh_ "sh /root/inside.sh bare_records" || fail "does not record"
pc caver@find --stop-recording || fail "second installation"; echo "  ok: installed again from the PC, without options"
kill "$(cat pid)"; say "PASS from a PC, Debian $1"
