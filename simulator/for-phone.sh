#!/bin/sh
# Part C: a simulated scanner for a real phone, with an invented cave to walk through.
# usage: for-phone.sh start CTL_DIR CAVE.replay | stop
# start prints the two commands that let the phone in over Tailscale (they are NOT run here: that is for the owner to
# decide), and writes the QR code for the app to simulator/data/phone.png. The access code is new every time,
# unless TOKEN is given.
set -eu
here=$(cd "$(dirname "$0")" && pwd); name=mandeye-phone; port=18180; export PATH="$PATH:$HOME/.local/bin"
case ${1:-} in
  start)
    token=${TOKEN:-$(python3 -c 'import secrets; print(secrets.token_hex(16))')}
    host=$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')
    NAME=$name CTL=$2 REPLAY=$3 TOKEN=$token PORT=18183 GATEWAY_PORT=$port LIVE_PORT=$((port + 1)) DISK_MB=2800 "$here/run.sh" >/dev/null
    mkdir -p "$here/data"
    uvx -q segno --scale 10 --output "$here/data/phone.png" "mandeye://connect?url=http://$host:$port&token=$token&name=Simulator"
    echo "The simulated scanner runs. QR code: $here/data/phone.png"
    echo "In a browser instead of the app: http://$host:$port/#token=$token"
    echo "To let the phone in:  sudo tailscale serve --bg --tcp=$port tcp://127.0.0.1:$port && sudo tailscale serve --bg --tcp=$((port + 1)) tcp://127.0.0.1:$((port + 1))"
    echo "Afterwards:           sudo tailscale serve --tcp=$port off; sudo tailscale serve --tcp=$((port + 1)) off; $0 stop"
    echo "Faults for the trial: NAME=$name $here/fault.sh full_disk | silent | no_imu | slow_disk | crash | hang | under_voltage | hot  [off]";;
  stop) docker rm -f $name >/dev/null; echo "stopped";;
  *) sed -n 2,8p "$0"; exit 2;;
esac
