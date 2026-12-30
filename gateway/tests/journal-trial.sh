#!/bin/sh
# The scanner's log with the real journalctl of both Raspberry Pi OS releases: an invented journal with three starts, read by
# a user without rights and by the same user in the group that the installer gives to the service. Needs docker; the first time also internet.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
one() {
  docker build -q -t "mandeye-journal:$1" - >/dev/null <<D
FROM debian:$1-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends systemd systemd-journal-remote python3 python3-aiohttp python3-zmq >/dev/null && useradd -m pi && rm -rf /var/lib/apt/lists/*
D
  docker run --rm --network none --cpus 2 -v "$here/..:/gateway:ro" -e PYTHONPATH=/gateway -e PYTHONDONTWRITEBYTECODE=1 "mandeye-journal:$1" sh -ec '
    python3 /gateway/tests/journal_trial.py make > /tmp/log.export
    id=0123456789abcdef0123456789abcdef; echo $id > /etc/machine-id; mkdir -p /var/log/journal/$id
    /lib/systemd/systemd-journal-remote -o /var/log/journal/$id/system.journal /tmp/log.export >/dev/null 2>&1
    chown -R root:systemd-journal /var/log/journal; chmod -R u=rwX,g=rX,o= /var/log/journal
    setpriv --reuid pi --regid pi --clear-groups --no-new-privs python3 /gateway/tests/journal_trial.py refused
    setpriv --reuid pi --regid pi --groups systemd-journal --no-new-privs python3 /gateway/tests/journal_trial.py read' && echo "PASS $1" || { echo "FAIL $1"; return 1; }
}
one bookworm & a=$!
one trixie & b=$!
code=0; wait $a || code=1; wait $b || code=1
exit $code
