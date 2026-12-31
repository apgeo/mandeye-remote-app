#!/bin/bash
# Updates from older amd64 bundles, each on Bookworm and Trixie, in containers WITHOUT internet and without systemd. The whole scanner: trial-system.sh.
# usage: trial-update.sh NEW.run CONTROLLER_RUN_DIR OLD_BUNDLE_DIR...
set -eu
here=$(cd "$(dirname "$0")" && pwd); new=$(realpath "$1"); ctl=$(cd "$2" && pwd); shift 2
logs=$(mktemp -d); jobs=
one() {
  id=mandeye-update-$1-$2-$$
  docker run --rm --name "$id" --network none --cap-add NET_ADMIN --cpus 1.5 -v "$new:/new.run:ro" -v "$ctl:/ctl:ro" -v "$3:/old:ro" -v "$here/trial-inside.sh:/trial.sh:ro" \
    "mandeye-installed:$1" sh /trial.sh update && echo "PASS from $2 on $1" || { echo "FAIL from $2 on $1"; return 1; }
}
for old in "$@"; do
  old=$(cd "$old" && pwd); v=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$old/gateway/mandeye_gateway/__init__.py")
  for suite in bookworm trixie; do
    while [ "$(jobs -r | wc -l)" -ge "${AT_ONCE:-5}" ]; do sleep 1; done
    one $suite "$v" "$old" > "$logs/$v-$suite" 2>&1 & jobs="$jobs $!"
  done
done
code=0; for j in $jobs; do wait "$j" || code=1; done
cat "$logs"/*; rm -r "$logs"; exit $code
