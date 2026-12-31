#!/bin/sh
# Switch a fault of a running simulated scanner on or off. usage: fault.sh FAULT [on|off]   (NAME=container)
#   silent | no_points | no_imu | garbage     first lidar (second: silent2, no_points2, ...)
#   full_disk      fills the recording disk; use with DISK_MB so that only the memory disk fills up
#   slow_disk      every file takes 6 more seconds
#   crash          kills the controller once; it is restarted after 2 seconds
#   hang           freezes the controller
#   no_link        no signal on the lidar's cable: alone it counts while the controller waits for its lidar (LIDAR_LINK=0 for run.sh), later with silent
#   no_power       the lidar goes off, as with a weak battery: silent and no_link together
#   no_wake        a resting lidar does not wake up
#   dirty | dirty_little | lidar_hot | lidar_voltage | lidar_damaged     what the lidar reports itself; dirty_little: as rarely as with a clean window
#   extras         the camera service has no camera and starts again and again
#   under_voltage | throttled | hot           what the gateway reads from the Pi
set -e
name=${NAME:-mandeye-scanner}; on=${2:-on}
run() { docker exec "$name" sh -c "$1"; }
case $1 in
  silent|no_points|no_imu|garbage|no_wake) if [ "$on" = on ]; then run "echo $1 > /tmp/fault-lidar"; else run "rm -f /tmp/fault-lidar"; fi;;
  silent2|no_points2|no_imu2|garbage2) if [ "$on" = on ]; then run "echo ${1%2} > /tmp/fault-lidar2"; else run "rm -f /tmp/fault-lidar2"; fi;;
  dirty|dirty_little|lidar_hot|lidar_voltage|lidar_damaged)
    case $1 in dirty) code="01040002 0.6";; dirty_little) code="01040002 0.25";; lidar_hot) code=01140003;; lidar_voltage) code=01160004;; *) code=01180003;; esac
    if [ "$on" = on ]; then run "echo $code > /tmp/fault-codes"; else run "rm -f /tmp/fault-codes"; fi;;
  extras) if [ "$on" = on ]; then run "echo '[0:1] ERROR: No cameras were identified on the system.' | journalctl --write mandeye_libcamera_cam0.service mandeye_libcamera > /dev/null; touch /tmp/fault-extras"; else run "rm -f /tmp/fault-extras"; fi;;
  full_disk) if [ "$on" = on ]; then run "cat /dev/zero > /data/filler 2>/dev/null || true"; else run "rm -f /data/filler"; fi;;
  slow_disk) if [ "$on" = on ]; then run "echo 6 > /tmp/fault-sync"; else run "rm -f /tmp/fault-sync"; fi;;
  crash) run "pkill -KILL -x control_program";;
  hang) if [ "$on" = on ]; then run "pkill -STOP -x control_program"; else run "pkill -CONT -x control_program"; fi;;
  under_voltage) if [ "$on" = on ]; then run "echo 'throttled=0x1' > /tmp/fault-throttled"; else run "rm -f /tmp/fault-throttled"; fi;;
  throttled) if [ "$on" = on ]; then run "echo 'throttled=0x4' > /tmp/fault-throttled"; else run "rm -f /tmp/fault-throttled"; fi;;
  no_link) if [ "$on" = on ]; then run "echo 0 > /tmp/fault-link"; else run "echo 1 > /tmp/fault-link"; fi;;
  no_power) "$0" silent "$on" >/dev/null; "$0" no_link "$on" >/dev/null;;
  hot) if [ "$on" = on ]; then run "echo 84000 > /tmp/fault-temp"; else run "rm -f /tmp/fault-temp"; fi;;
  *) sed -n 2,14p "$0"; exit 2;;
esac
echo "$1 $on"
