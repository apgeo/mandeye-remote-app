#!/bin/sh
# Start a simulated scanner in the background and print its addresses.
#   CTL=dir          controller from build-controller.sh (run-gcc-...); without it, IMAGE must contain one
#   PORT=8003        controller on 127.0.0.1:PORT       GATEWAY_PORT=8080   also run the gateway, on 127.0.0.1:GATEWAY_PORT
#   LIDAR=livox|butter   DEVICE_TYPE=41 (Mid-360L) | 9 (Mid-360)   LIDARS=1|2   POINTS_PER_SECOND=100000
#   DATA=dir         recording folder                   DISK_MB=n   memory disk of n MB instead, for full-disk trials
#   NAME, TOKEN, TSAN=1 (for a tsan build)
set -e
here=$(cd "$(dirname "$0")" && pwd)
port=${PORT:-8003}; name=${NAME:-mandeye-scanner}; data=${DATA:-$here/data}
set -- run -d --rm --init --name "$name" --cpus "${CPUS:-4}" --memory 3g --user "$(id -u):$(id -g)" -p "127.0.0.1:$port:8003" \
  -v "$here:/sim:ro" -v "$here/sync:/usr/local/bin/sync:ro" --entrypoint /sim/start.sh \
  -e "LIDAR=${LIDAR:-livox}" -e "LIDARS=${LIDARS:-1}" -e "DEVICE_TYPE=${DEVICE_TYPE:-41}" -e "POINTS_PER_SECOND=${POINTS_PER_SECOND:-100000}"
if [ -n "$DISK_MB" ]; then set -- "$@" --tmpfs "/data:rw,size=${DISK_MB}m,uid=$(id -u),gid=$(id -g)"; data="memory disk, $DISK_MB MB"
else mkdir -p "$data"; set -- "$@" -v "$data:/data"; fi
if [ -n "$CTL" ]; then set -- "$@" -v "$(cd "$CTL" && pwd):/ctl:ro"; fi
if [ -n "$TSAN" ]; then set -- "$@" --security-opt seccomp=unconfined -e "CONTROLLER_PREFIX=setarch -R" -e TSAN_OPTIONS=halt_on_error=0; fi
if [ -n "$GATEWAY_PORT" ]; then set -- "$@" -p "127.0.0.1:$GATEWAY_PORT:8080" -v "$here/../gateway:/gateway:ro" -e GATEWAY=1 -e "TOKEN=${TOKEN:-simulated-scanner}"; fi
docker "$@" "${IMAGE:-mandeye-scanner:bookworm}" >/dev/null
echo "controller http://127.0.0.1:$port${GATEWAY_PORT:+   gateway http://127.0.0.1:$GATEWAY_PORT}   recordings: $data   stop: docker rm -f $name"
