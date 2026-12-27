#!/bin/sh
# Start a simulated scanner on http://127.0.0.1:${PORT:-8003} and print how to stop it.
# LIDAR=livox|butter  DEVICE_TYPE=41 (Mid-360L) | 9 (Mid-360)  POINTS_PER_SECOND  IMAGE  DATA (recording folder)
set -e
here=$(cd "$(dirname "$0")" && pwd)
port=${PORT:-8003}; name=${NAME:-mandeye-scanner}; data=${DATA:-$here/data}
mkdir -p "$data"
docker run -d --rm --init -i --name "$name" --cpus 4 --memory 3g --user "$(id -u):$(id -g)" \
  -p "127.0.0.1:$port:8003" -v "$here:/sim:ro" -v "$here/sync:/usr/local/bin/sync:ro" -v "$data:/data" \
  -e LIDAR="${LIDAR:-livox}" -e DEVICE_TYPE="${DEVICE_TYPE:-41}" -e POINTS_PER_SECOND="${POINTS_PER_SECOND:-100000}" \
  --entrypoint /sim/start.sh "${IMAGE:-mandeye-sim:upstream}" >/dev/null
echo "Scanner: http://127.0.0.1:$port   recordings: $data   stop: docker rm -f $name"
