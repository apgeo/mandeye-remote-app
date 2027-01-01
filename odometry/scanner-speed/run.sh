#!/bin/sh
# How fast the scanner calculates the way with HDMapping's step 1, and how warm it gets. Uses an invented cave, not the lidar.
# usage: sh run.sh [minutes]      minutes at the pace of a real recording, 30 if not given; 0: only the speed
# Installs and changes nothing. Ends by itself when a recording begins or the processor gets hotter than MOST degrees.
set -u
export LC_ALL=C
minutes=${1:-30} most=${MOST:-80} state_url=${STATE_URL:-http://127.0.0.1:8003/json/status} every=${EVERY:-5}
case $minutes in ''|*[!0-9]*) echo "usage: sh run.sh [minutes]"; exit 2;; esac
cd "$(dirname "$0")" || exit 1
report=$PWD/report-$(date +%Y%m%d-%H%M%S).txt; log=${report%.txt}.csv

recording() { # true only when the recorder says so
  state=$(curl -s -m 3 "$state_url" 2>/dev/null | python3 -c 'import json, sys; print(json.load(sys.stdin)["state"])' 2>/dev/null)
  case $state in STARTING_*|SCANNING|STOPPING*|STOP_SCAN_*|STOPING_*) return 0;; esac
  return 1
}
degrees() { t=$(cat "${THERMAL:-/sys/class/thermal/thermal_zone0/temp}" 2>/dev/null) && echo $((t / 1000)) || echo 0; }
megahertz() { f=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null) && echo $((f / 1000)) || echo 0; }
throttled() { x=$(vcgencmd get_throttled 2>/dev/null) && echo "${x#*=}" || echo unknown; }
say() { echo "$*" | tee -a "$report"; }

for p in curl python3 stdbuf; do command -v $p > /dev/null || { echo "$p is missing; nothing was started."; exit 1; }; done
recording && { echo "A recording is running ($state). Stop it first; nothing was started."; exit 1; }
free=$(awk '/^MemAvailable/ {print int($2 / 1024)}' /proc/meminfo)
[ "$free" -ge 1000 ] || { echo "Only $free MB of memory are free, 1000 are needed; nothing was started."; exit 1; }

say "Speed test of $(date '+%Y-%m-%d %H:%M'), $(tr '\n' ' ' < VERSION)"
say "$(cat /proc/device-tree/model 2>/dev/null | tr -d '\0' | grep . || uname -m), $(. /etc/os-release; echo "$PRETTY_NAME"), $(nproc) cores, $free MB free"
say "Before: $(degrees) degrees, $(megahertz) MHz, throttled $(throttled), load $(cut -d' ' -f1-3 /proc/loadavg), recorder: ${state:-no answer}"
[ "$minutes" = 0 ] && length="" || length=", then $minutes minutes at real pace"
echo "Invented cave, about 5 to 10 minutes$length. The lines come one by one. Ctrl+C ends it."

# last in line for the processor, as the live view's service
nice -n 15 stdbuf -oL ./mandeye-odometry speed --jobs 3 --minutes "$minutes" --set quality=balanced > "$report.part" 2>&1 &
work=$! why=
trap 'why="ended by hand"' INT TERM HUP
echo "seconds,degrees,megahertz,throttled,load" > "$log"
begin=$(date +%s) hottest=0 slowest=999999 shown=0
while kill -0 $work 2>/dev/null; do
  t=$(degrees) f=$(megahertz)
  [ "$t" -le "$hottest" ] || hottest=$t
  [ "$f" -ge "$slowest" ] || slowest=$f
  echo "$(($(date +%s) - begin)),$t,$f,$(throttled),$(cut -d' ' -f1 /proc/loadavg)" >> "$log"
  lines=$(wc -l < "$report.part")
  [ "$lines" -le "$shown" ] || { sed -n "$((shown + 1)),${lines}p" "$report.part"; shown=$lines; }
  [ "$t" -lt "$most" ] || why="stopped at $t degrees (limit $most)"
  recording && why="stopped, because a recording began"
  [ -z "$why" ] || { kill $work 2>/dev/null; break; }
  sleep "$every"
done
wait $work 2>/dev/null; result=$?
trap - INT TERM HUP
sed -n "$((shown + 1)),\$p" "$report.part"
grep -v threshold "$report.part" >> "$report"; rm -f "$report.part"
say "After $(($(date +%s) - begin)) s: $(degrees) degrees, hottest $hottest, slowest clock $slowest MHz, throttled $(throttled)"
if [ -n "$why" ]; then say "NOT FINISHED: $why"; result=1
elif [ $result != 0 ]; then say "NOT FINISHED: the program failed ($result)"
else say "Finished."; fi
echo "Report: $report"; echo "Temperatures: $log"
exit $result
