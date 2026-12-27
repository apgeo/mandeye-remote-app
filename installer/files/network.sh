#!/bin/sh
# Address and firewall of the access point. The firewall comes first and stays when something else fails.
set -e
case $1 in
  up)
    nft -f /etc/mandeye-remote/nftables.conf
    i=0; while [ ! -e /sys/class/net/@IFACE@ ] && [ $i -lt 30 ]; do sleep 1; i=$((i + 1)); done
    iw reg set @COUNTRY@ || true
    ip link set @IFACE@ up
    ip address replace 10.55.0.1/24 dev @IFACE@;;
  down)
    ip address del 10.55.0.1/24 dev @IFACE@ 2>/dev/null || true
    nft delete table inet mandeye_remote 2>/dev/null || true;;
esac
