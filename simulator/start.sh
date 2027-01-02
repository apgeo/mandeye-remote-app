#!/bin/sh
# Inside the simulated scanner. LIDAR=butter: the controller's own dummy lidar. LIDAR=livox: simulated Mid-360(L)
# through the real Livox driver; LIDARS=2 adds a second one. GATEWAY=1 also starts the gateway on port 8080.
# Controller and gateway are restarted when they end, as systemd does on the scanner.
set -e
cd /tmp
if [ -d /ctl ]; then export LD_LIBRARY_PATH=/ctl; CONTROLLER=/ctl/control_program; fi
export MANDEYE_GPIO_SIM=1 MANDEYE_DISABLE_BUZZER=1 MANDEYE_REPO=/data
if [ "${LIDAR:-livox}" = butter ]; then
  export MANDEYE_LIDAR_SDK=BUTTER_LIDAR
else
  export MANDEYE_LIDAR_SDK=LIVOX_SDK2 MANDEYE_LIVOX_LISTEN_IP=127.0.0.1 MANDEYE_LIDAR_REST_AFTER_S="${REST_AFTER_S:-0}"
  i=0
  while [ $i -lt "${LIDARS:-1}" ]; do
    python3 -I /sim/livox_sim.py --points-per-second "${POINTS_PER_SECOND:-100000}" --device-type "${DEVICE_TYPE:-41}" --index $i ${REPLAY:+--replay /replay} &
    i=$((i + 1))
  done
fi
if [ -n "$GATEWAY" ]; then
  cat > gateway.toml <<EOF
token = "${TOKEN:-simulated-scanner}"
listen_address = "0.0.0.0"
recordings = "/data"
recordings_must_be_mounted = true
throttled_file = "/tmp/fault-throttled"
temperature_file = "/tmp/fault-temp"
lidar_link_file = "/tmp/fault-link"
power_off_file = "/tmp/power/power-off"
switches = "/tmp/switches"
[map]
program = "/gateway/lib/mandeye-odometry"
[limits]
lidar_dirty_window_s = ${DIRTY_WINDOW_S:-120.0}
[copies]
most_mb_per_s = ${COPY_MB_PER_S:-0.0}
EOF
  mkdir -p power switches
  printf '{"__REALTIME_TIMESTAMP": "%s000000", "MESSAGE": "macb 1f00100000.ethernet eth0: Link is Up - 100Mbps/Full - flow control off", "SYSLOG_IDENTIFIER": "kernel", "_TRANSPORT": "kernel"}\n' "$(date +%s)" > journal
  # what the unit mandeye-poweroff does on a scanner; here the whole container ends
  while :; do if [ -e power/power-off ]; then rm power/power-off; sleep 2; kill 1; fi; sleep 0.2; done &
  echo 41000 > fault-temp; echo "${LIDAR_LINK:-1}" > fault-link
  while :; do PYTHONPATH=/gateway PYTHONDONTWRITEBYTECODE=1 python3 -m mandeye_gateway --config gateway.toml 2>&1 || true; sleep 1; done | journalctl --write mandeye-gateway.service python3 &
fi
# what it says goes to the stand-in for the journal, which passes it on
while :; do
  tail -f /dev/null | $CONTROLLER_PREFIX "${CONTROLLER:-/build/control_program}" 2>&1 || echo "controller ended"
  sleep "${RESTART_DELAY:-2}"
done | journalctl --write mandeye_controller.service control_program
