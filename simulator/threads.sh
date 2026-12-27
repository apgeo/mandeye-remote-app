#!/bin/sh
# Ask for the status 20 times per second while a thread-sanitizer build records, and count the data races reported in
# code of the controller itself. usage: threads.sh RUN_DIR
set -e
here=$(cd "$(dirname "$0")" && pwd); name=mandeye-threads-$$; port=$((20000 + $$ % 20000))
trap 'docker rm -f $name >/dev/null 2>&1' EXIT
IMAGE=mandeye-builder CTL=$1 NAME=$name PORT=$port TSAN=1 DISK_MB=900 POINTS_PER_SECOND=20000 "$here/run.sh" >/dev/null
ask() { curl -s -m 2 "http://127.0.0.1:$port$1"; }
i=0; until ask /json/status | grep -q '"IDLE"'; do i=$((i + 1)); [ $i -lt 100 ] || { echo "FAIL: not ready"; docker logs $name 2>&1 | tail -20; exit 1; }; sleep .3; done
for round in 1 2; do
  ask /trig/start_bag >/dev/null; i=0; while [ $i -lt 240 ]; do ask /json/status >/dev/null || true; i=$((i + 1)); sleep .04; done
  ask /trig/stop_bag >/dev/null; sleep 4
done
docker logs $name > "/tmp/$name.log" 2>&1; python3 - "/tmp/$name.log" "$(basename "$1")" <<'EOF'
import collections, re, sys
text = open(sys.argv[1], errors="replace").read()
races = collections.Counter()
for report in text.split("WARNING: ThreadSanitizer: data race")[1:]:
    report = report.split("==================")[0]
    if "SUMMARY" in report:
        races[re.sub(r".*data race ", "", re.search(r"SUMMARY: .*", report)[0])[:150]] += 1
print(f"{sys.argv[2]}: {sum(races.values())} race reports, {text.count('State transtion')} state changes")
for where, n in races.most_common(25):
    print(f"   {n}x {where}")
EOF
rm -f "/tmp/$name.log"
