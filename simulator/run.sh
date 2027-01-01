#!/bin/sh
# Start a simulated scanner in the background and print its addresses.
#   CTL=dir          controller from build-controller.sh (run-gcc-...); without it, IMAGE must contain one
#   PORT=8003        controller on 127.0.0.1:PORT       GATEWAY_PORT=8080   also run the gateway, on 127.0.0.1:GATEWAY_PORT
#   LIDARS=0 LIDAR_LINK=0   a lidar without power
#   LIDAR=livox|butter   DEVICE_TYPE=41 (Mid-360L) | 9 (Mid-360)   LIDARS=1|2   POINTS_PER_SECOND=100000
#   REST_AFTER_S=300 the lidar rests after so long without a recording          DIRTY_WINDOW_S=120.0   how long the gateway watches for a dirty window
#   DATA=dir         recording folder                   DISK_MB=n   memory disk of n MB instead, for full-disk trials
#   REPLAY=file      play a file from make_replay.py instead of random points
#   LIVE_PORT=8081   with GATEWAY_PORT: also run the live view process, on 127.0.0.1:LIVE_PORT
#                    Its map is calculated with HDMapping if gateway/lib/mandeye-odometry is there (odometry/build-tool.sh amd64 gateway/lib), else with RKO-LIO
#   COPY_MB_PER_S=1.0   slow copying, to try what happens in between
#   NAME, TOKEN, TSAN=1 (for a tsan build)
set -e
here=$(cd "$(dirname "$0")" && pwd)
port=${PORT:-8003}; name=${NAME:-mandeye-scanner}; data=${DATA:-$here/data}
set -- run -d --rm --init --name "$name" --cpus "${CPUS:-4}" --memory 3g --user "$(id -u):$(id -g)" -p "127.0.0.1:$port:8003" \
  -v "$here:/sim:ro" -v "$here/sync:/usr/local/bin/sync:ro" -v "$here/journalctl:/usr/local/bin/journalctl:ro" -v "$here/systemctl:/usr/local/bin/systemctl:ro" --entrypoint /sim/start.sh \
  -e "LIDAR=${LIDAR:-livox}" -e "LIDAR_LINK=${LIDAR_LINK:-1}" -e "LIDARS=${LIDARS:-1}" -e "REST_AFTER_S=${REST_AFTER_S:-0}" -e "DIRTY_WINDOW_S=${DIRTY_WINDOW_S:-120.0}" -e "DEVICE_TYPE=${DEVICE_TYPE:-41}" -e "POINTS_PER_SECOND=${POINTS_PER_SECOND:-100000}"
if [ -n "$DISK_MB" ]; then set -- "$@" --tmpfs "/data:rw,size=${DISK_MB}m,uid=$(id -u),gid=$(id -g)"; data="memory disk, $DISK_MB MB"
else mkdir -p "$data"; set -- "$@" -v "$data:/data"; fi
if [ -n "$CTL" ]; then set -- "$@" -v "$(cd "$CTL" && pwd):/ctl:ro"; fi
if [ -n "$TSAN" ]; then set -- "$@" --security-opt seccomp=unconfined -e "CONTROLLER_PREFIX=setarch -R" -e TSAN_OPTIONS=halt_on_error=0; fi
if [ -n "$GATEWAY_PORT" ]; then set -- "$@" -p "127.0.0.1:$GATEWAY_PORT:8080" -v "$here/../gateway:/gateway:ro" -e GATEWAY=1 -e "TOKEN=${TOKEN:-simulated-scanner}" -e "COPY_MB_PER_S=${COPY_MB_PER_S:-0.0}"; fi
if [ -n "$REPLAY" ]; then set -- "$@" -v "$(realpath "$REPLAY"):/replay:ro" -e REPLAY=1; fi
if [ -n "$LIVE_PORT" ]; then set -- "$@" -p "127.0.0.1:$LIVE_PORT:8081"; fi
docker "$@" "${IMAGE:-mandeye-scanner:bookworm}" >/dev/null
if [ -n "$LIVE_PORT" ]; then  # as root, because it needs the right CAP_NET_RAW
  sleep 1; docker exec -d -u 0 -w /tmp -e PYTHONPATH=/gateway:/gateway/lib/cp311-x86_64 -e PYTHONDONTWRITEBYTECODE=1 "$name" python3 -m mandeye_gateway.live --config gateway.toml
fi
echo "controller http://127.0.0.1:$port${GATEWAY_PORT:+   gateway http://127.0.0.1:$GATEWAY_PORT}   recordings: $data   stop: docker rm -f $name"
