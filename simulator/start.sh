#!/bin/sh
# LIDAR=butter: the controller's own dummy lidar. LIDAR=livox: simulated Mid-360(L) through the real Livox driver.
set -e
if [ "${LIDAR:-livox}" = butter ]; then
  export MANDEYE_LIDAR_SDK=BUTTER_LIDAR
else
  export MANDEYE_LIDAR_SDK=LIVOX_SDK2 MANDEYE_LIVOX_LISTEN_IP=127.0.0.1
  python3 -I /sim/livox_sim.py --points-per-second "${POINTS_PER_SECOND:-200000}" --device-type "${DEVICE_TYPE:-41}" &
fi
exec /build/control_program
