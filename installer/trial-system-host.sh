#!/bin/bash
# Runs in the container with qemu, see trial-system.sh: starts the virtual scanner and gives it one step after the other.
set -eu
image=debian-12-generic-amd64.qcow2; url=https://cloud.debian.org/images/cloud/bookworm/latest
say() { echo "$(date +%T) $*"; }
dir=/run/t; mkdir -p $dir; cd $dir
[ -f /cache/key ] || ssh-keygen -q -t ed25519 -N '' -f /cache/key
port=2222
ssh_() { ssh -q -p $port -i /cache/key -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=3 root@127.0.0.1 "$@"; }
boot() {
  qemu-system-x86_64 -enable-kvm -cpu host -smp 2 -m 1536 -display none -serial file:$dir/console -daemonize -pidfile $dir/pid \
    -drive file="$1",if=virtio,cache=unsafe -drive file=/run/t/seed.iso,if=virtio,format=raw,readonly=on -nic user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:$port-:22 \
    $([ "$1" = /cache/new.qcow2 ] || for d in bundle ${old:+old-$old}; do echo "-drive file=/run/t/$d.iso,if=virtio,format=raw,readonly=on"; done)
  answer
}
answer() { for _ in $(seq 120); do if ssh_ true 2>/dev/null; then return 0; fi; sleep 1; done; tail -5 $dir/console; say "FAIL: no answer from the virtual scanner"; exit 1; }
off() { ssh_ 'sync; systemctl poweroff' || true; for _ in $(seq 60); do [ -f $dir/pid ] || return 0; sleep 1; done; kill "$(cat $dir/pid)"; }
printf '#cloud-config\ndisable_root: false\nssh_authorized_keys: ["%s"]\nusers:\n  - name: root\n    ssh_authorized_keys: ["%s"]\n' "$(cat /cache/key.pub)" "$(cat /cache/key.pub)" > user
printf 'instance-id: trial\nlocal-hostname: scanner\n' > meta
cloud-localds seed.iso user meta
if [ ! -f /cache/base-3.qcow2 ]; then
  say "preparing the virtual scanner"
  curl -fsSL $url/SHA512SUMS | grep " $image\$" > sum
  (cd /cache && sha512sum --quiet --status -c /run/t/sum) || curl -fsSL -o /cache/$image $url/$image
  (cd /cache && sha512sum --quiet -c /run/t/sum)
  qemu-img create -q -f qcow2 -F qcow2 -b /cache/$image /cache/new.qcow2 6G
  boot /cache/new.qcow2
  ssh_ 'cat > /root/inside.sh' < /inside.sh
  ssh_ 'sh /root/inside.sh prepare' || { say "FAIL: prepare"; exit 1; }
  off; mv /cache/new.qcow2 /cache/base-3.qcow2
fi
scenario() {  # NAME STEP... ; "reboot" is a step
  name=$1; shift; code=0; say "== $name"
  qemu-img create -q -f qcow2 -F qcow2 -b /cache/base-3.qcow2 $dir/run.qcow2
  boot $dir/run.qcow2
  ssh_ 'cat > /root/inside.sh' < /inside.sh
  tar c -C / ctl livox_sim.py | ssh_ 'tar x -C /root'
  { echo "/dev/vdc /root/bundle iso9660 ro,nofail 0 0"; [ -z "${old:-}" ] || echo "/dev/vdd /root/old iso9660 ro,nofail 0 0"; } | ssh_ 'cat >> /etc/fstab; mkdir -p /root/bundle /root/old; mount /root/bundle; ! grep -q " /root/old " /etc/fstab || mount /root/old'
  ssh_ 'sh /root/inside.sh place'
  for step in "$@"; do
    if [ "$step" = gone ]; then
      for _ in $(seq 60); do [ -f $dir/pid ] || break; sleep 1; done
      [ ! -f $dir/pid ] || { say "FAIL: still running a minute after it was switched off"; code=1; break; }
      echo "  ok: the scanner is off"
    elif [ "$step" = reboot ] || [ "${step#cut_}" != "$step" ]; then
      before=$(ssh_ cat /proc/sys/kernel/random/boot_id)
      if [ "$step" = reboot ]; then ssh_ reboot || true; else timeout 200 ssh -q -p $port -i /cache/key -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ServerAliveInterval=2 -o ServerAliveCountMax=2 root@127.0.0.1 "sh /root/inside.sh $step" || true; fi
      sleep 3; answer
      ssh_ "timeout 90 systemctl is-system-running --wait" >/dev/null || true; answer  # the network may still change while it starts
      [ "$before" != "$(ssh_ cat /proc/sys/kernel/random/boot_id)" ] || { say "FAIL: no reboot"; code=1; break; }
    else r=0; ssh_ "sh /root/inside.sh $step" || r=$?; [ $r = 0 ] || { say "FAIL: $name, $step ($r; 255: connection lost)"; code=1; break; }; fi
  done
  [ ! -f $dir/pid ] || off
  rm -f $dir/run.qcow2; return $code
}
genisoimage -quiet -R -D -o bundle.iso /bundle 2>/dev/null
for v in ${OLDS:-}; do genisoimage -quiet -R -D -o "old-$v.iso" "/old/$v" 2>/dev/null; done
n=0; jobs=
start() {  # [OLD=version] ONLY=text in a name: only these
  case $1 in *"${ONLY:-}"*) ;; *) return 0;; esac
  # every scenario on its own virtual scanner, AT_ONCE at the same time
  while [ "$(jobs -r | wc -l)" -ge "${AT_ONCE:-5}" ]; do sleep 1; done
  n=$((n + 1)); (dir=/run/t/$n; port=$((2222 + n)); mkdir -p $dir; scenario "$@") > $n.log 2>&1 & jobs="$jobs $!"
}
if [ -z "${OLDS:-}" ]; then
  start "new access point" reboot old_works refuses replace own_works logs_and_statistics extras reboot own_works replug own_works again own_works uninstall old_works reboot old_works same
  start "5 GHz does not work, switched off from the app" reboot no_5ghz replace own_works app_switches_off gone
  start "new access point does not work" reboot broken replace_fails kept_works uninstall old_works same
  start "keep the old access point" reboot keep kept_works kept_replug kept_works usb2_choice uninstall old_works same
  start "terminal gone" reboot replace_unseen own_works reboot own_works uninstall old_works same
  start "power cut in the first installation" reboot cut_first came_back same old_works
else
  last=${OLDS##* }; other=$(echo $OLDS | cut -d' ' -f1)
  for v in $OLDS; do old=$v start "update from $v" reboot old_install recording own_works update_new own_works back own_works; done
  middle=$(echo $OLDS | cut -d' ' -f2)  # with another recorder, when there are several
  old=${middle:-$last} start "interrupted later" reboot old_install recording update_new found_pending own_works ctrl_c_back own_works update_new cut_back came_back own_works
  old=$last start "update from $last, old access point kept" reboot old_install_keep recording kept_works update_new kept_works reboot kept_works uninstall old_works same
  old=$other start "broken versions" reboot old_install recording broken_service broken_recorder broken_access_point own_works update_new own_works
  for at in begin files recorder waiting; do old=$other start "power cut: $at" reboot old_install recording "cut_$at" came_back own_works update_new own_works; done
  old=$other start "power cut: while going back" reboot old_install recording cut_twice came_back own_works
fi
code=0; for j in $jobs; do wait $j || code=1; done
cat [0-9]*.log
[ $code = 0 ] && say "PASS whole system" || say "FAIL whole system"
exit $code
