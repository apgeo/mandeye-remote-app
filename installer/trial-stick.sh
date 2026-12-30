#!/bin/sh
# Tries files/mandeye-usb-wifi with a pretended /sys: stick at 4-1 (USB 3), WiFi adapter at 1-1, port usb4-port1. usage: trial-stick.sh
set -u; here=$(cd "$(dirname "$0")" && pwd); ok=0
make() { rm -rf $T; mkdir -p $T/sys $T/port4 $T/dev; for x in "4-1 5000 08 sda" "1-1 480 ff -"; do set -- $x; mkdir -p $T/dev/$1/$1:1.0; echo $2 > $T/dev/$1/speed; echo $3 > $T/dev/$1/$1:1.0/bInterfaceClass; [ $4 = - ] || mkdir -p $T/dev/$1/$1:1.0/host0/block/$4; ln -s $T/dev/$1 $T/sys/$1; done; ln -s $T/port4 $T/dev/4-1/port; echo 0 > $T/port4/disable; : > $T/mounts; }
bus() { # what the hardware does. $1: does the stick come as USB 2?
  while sleep 0.1; do s=$(cat $T/port4/disable)
    if [ "$s" = 1 ] && [ -e $T/sys/4-1 ]; then rm $T/sys/4-1; sleep 0.5; [ $1 = no ] || { cp -r $T/dev/4-1 $T/dev/3-1; mv $T/dev/3-1/4-1:1.0 $T/dev/3-1/3-1:1.0; echo 480 > $T/dev/3-1/speed; ln -s $T/dev/3-1 $T/sys/3-1; }
    elif [ "$s" = 0 ] && [ ! -e $T/sys/4-1 ]; then sleep 0.3; ln -s $T/dev/4-1 $T/sys/4-1; fi; done; }
try() { # name, comes as USB 2?, expected text, expected port state, [mounted]
  T=$(mktemp -d); make; [ $# -lt 5 ] || echo "/dev/sda1 /media/usb0 vfat rw 0 0" > $T/mounts
  bus $2 & b=$!; out=$(SYS=$T/sys MOUNTS=$T/mounts WAIT=2 sh $here/files/mandeye-usb-wifi stick); kill $b
  if echo "$out" | grep -q "$3" && [ "$(cat $T/port4/disable)" = "$4" ]; then echo "PASS $1: $out"; else echo "FAIL $1: $out, port $(cat $T/port4/disable)"; ok=1; fi; rm -rf $T; }
try "comes as USB 2" yes "now runs as USB 2" 1
try "does not come as USB 2" no "runs as USB 3 again" 0
try "already mounted" yes "left as it is" 0 mounted
T=$(mktemp -d); make; rm $T/sys/4-1; out=$(SYS=$T/sys MOUNTS=$T/mounts WAIT=1 sh $here/files/mandeye-usb-wifi stick); [ -z "$out" ] && echo "PASS no stick: nothing done" || { echo "FAIL no stick: $out"; ok=1; }; rm -rf $T
exit $ok
