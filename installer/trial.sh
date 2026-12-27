#!/bin/sh
# Installs and uninstalls the amd64 bundle in containers WITHOUT internet, for Bookworm and Trixie, checks the settings
# files, and tests the firewall from a second container that plays the phone.
# usage: trial.sh BUNDLE_DIR CONTROLLER_RUN_DIR      (run-gcc-main-... as the installed original)
set -eu
here=$(cd "$(dirname "$0")" && pwd); bundle=$(cd "$1" && pwd); ctl=$(cd "$2" && pwd)
one() {
  suite=$1; id=mandeye-install-$suite-$$
  docker network create --internal "$id" >/dev/null
  docker run -d --name "$id" --network "$id" --cap-add NET_ADMIN -v "$bundle:/media/usb/bundle:ro" -v "$ctl:/ctl:ro" -v "$here/trial-inside.sh:/trial.sh:ro" \
    "$2" sleep 600 >/dev/null
  code=0
  docker exec "$id" sh /trial.sh install || code=1
  address=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$id")
  # the phone: same network, no access to the scanner except the gateway
  if [ $code = 0 ]; then
    docker run --rm --network "$id" --cap-add NET_ADMIN -v "$here/trial-phone.py:/phone.py:ro" "$2" sh -c "ip address add 10.55.0.20/24 dev eth0; python3 /phone.py $address" || code=1
    docker exec "$id" sh /trial.sh uninstall || code=1
  fi
  docker rm -f "$id" >/dev/null; docker network rm "$id" >/dev/null
  [ $code = 0 ] && echo "PASS $suite" || echo "FAIL $suite"
  return $code
}
one bookworm mandeye-installed:bookworm > /tmp/mandeye-trial-b.$$ 2>&1 & a=$!
one trixie mandeye-installed:trixie > /tmp/mandeye-trial-t.$$ 2>&1 & b=$!
code=0; wait $a || code=1; wait $b || code=1
cat /tmp/mandeye-trial-b.$$ /tmp/mandeye-trial-t.$$; rm -f /tmp/mandeye-trial-b.$$ /tmp/mandeye-trial-t.$$
exit $code
