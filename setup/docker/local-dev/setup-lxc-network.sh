#!/bin/sh
#
# setup-lxc-network.sh — set up the network the LXC guest needs during the
# saphir-container-eset build, INSIDE the privileged local-dev Docker
# container (started with docker-shell-privileged.sh).
#
# The APKBUILD boots a real LXC container during build() (lxc-start +
# lxc-attach + dhclient + apt over HTTP). That guest lives in the Docker
# container's network namespace, so the build environment must provide:
#
#   1. a bridge lxcbr0 (the safecor-container-debian template expects
#      lxc.net.0.link = lxcbr0),
#   2. a DHCP + DNS server for the guest (dnsmasq; dhclient runs inside the
#      guest),
#   3. NAT out through the container's egress interface (eth0).
#
# Nothing needs to be configured on the Docker host itself.
#
# Usage (builder has NOPASSWD sudo):
#
#     sudo sh setup/docker/local-dev/setup-lxc-network.sh
#
# The script is idempotent: it is safe to re-run (e.g. after a container
# restart or an aborted build).
set -eu

BRIDGE=lxcbr0
BRIDGE_ADDR=10.0.3.1/24
BRIDGE_NET=10.0.3.0/24
DHCP_RANGE="10.0.3.10,10.0.3.20,255.255.255.0,12h"
DNS_UPSTREAM=8.8.8.8

echo "[lxc-net] setting up the LXC build network"

# ---------------------------------------------------------------------------
# 1. Bridge lxcbr0
# ---------------------------------------------------------------------------
if ip link show "$BRIDGE" >/dev/null 2>&1; then
    echo "[lxc-net] bridge $BRIDGE already exists"
else
    echo "[lxc-net] creating bridge $BRIDGE ($BRIDGE_ADDR)"
    ip link add "$BRIDGE" type bridge
    ip addr add "$BRIDGE_ADDR" dev "$BRIDGE"
fi
# Make sure the bridge carries its address and is up (safe on re-runs).
if ! ip -4 -o addr show dev "$BRIDGE" | grep -qF "${BRIDGE_ADDR%%/*}"; then
    echo "[lxc-net] adding address $BRIDGE_ADDR to $BRIDGE"
    ip addr add "$BRIDGE_ADDR" dev "$BRIDGE"
fi
ip link set "$BRIDGE" up
echo "[lxc-net] bridge $BRIDGE is up"

# ---------------------------------------------------------------------------
# 2. DNS trap (must be fixed BEFORE building)
#
#    Docker rewrites /etc/resolv.conf at container start and points it at
#    127.0.0.11 (Docker's embedded DNS). That address is only reachable from
#    the Docker container's own network namespace, which breaks two things:
#
#      - the APKBUILD copies the build host's /etc/resolv.conf into the guest
#        rootfs, so the guest would end up with an unreachable resolver and
#        apt-get update would fail on name resolution;
#      - dnsmasq reads /etc/resolv.conf to pick its upstream servers.
#
#    Writing a public resolver here fixes both at once: the copied
#    resolv.conf gives the guest a reachable server, and dnsmasq upstreams
#    to the same server (the container itself reaches the Internet directly
#    through its eth0, so this works for dnsmasq too).
#
#    This has to happen at run time: Docker overwrites /etc/resolv.conf on
#    every `docker run`, so setting it in the Dockerfile is not reliable.
# ---------------------------------------------------------------------------
if ! grep -qF "nameserver $DNS_UPSTREAM" /etc/resolv.conf 2>/dev/null; then
    echo "[lxc-net] writing 'nameserver $DNS_UPSTREAM' into /etc/resolv.conf (Docker DNS trap)"
    echo "nameserver $DNS_UPSTREAM" > /etc/resolv.conf
fi

# ---------------------------------------------------------------------------
# 3. DHCP + DNS for the guest (dnsmasq)
# ---------------------------------------------------------------------------
cat > /etc/dnsmasq.conf <<EOF
interface=$BRIDGE
dhcp-range=$DHCP_RANGE
domain-needed
EOF

if pidof dnsmasq >/dev/null 2>&1; then
    echo "[lxc-net] dnsmasq already running, keeping it as is"
else
    echo "[lxc-net] starting dnsmasq (DHCP/DNS on $BRIDGE)"
    # dnsmasq daemonizes by default and will upstream to the resolver written
    # above (dnsmasq reads /etc/resolv.conf by default).
    dnsmasq --conf-file=/etc/dnsmasq.conf
    sleep 1
    if ! pidof dnsmasq >/dev/null 2>&1; then
        echo "[lxc-net] ERROR: dnsmasq failed to start" >&2
        exit 1
    fi
fi

# ---------------------------------------------------------------------------
# 4. NAT out through the container's egress interface
# ---------------------------------------------------------------------------
# The egress interface of the privileged container is eth0 (default Docker
# bridge network); detect it from the default route when possible, falling
# back to eth0.
EGRESS_IF="$(ip -4 route show default 2>/dev/null | awk '{print $5; exit}')"
if [ -z "$EGRESS_IF" ]; then
    EGRESS_IF=eth0
fi
echo "[lxc-net] egress interface: $EGRESS_IF"

# Enable IPv4 forwarding (idempotent).
sysctl -w net.ipv4.ip_forward=1 >/dev/null

# Add each rule only if it is missing (-C checks, -A appends).
if ! iptables -t nat -C POSTROUTING -s "$BRIDGE_NET" ! -o "$BRIDGE" -j MASQUERADE 2>/dev/null; then
    echo "[lxc-net] adding NAT (MASQUERADE) rule"
    iptables -t nat -A POSTROUTING -s "$BRIDGE_NET" ! -o "$BRIDGE" -j MASQUERADE
fi
if ! iptables -C FORWARD -i "$BRIDGE" -o "$EGRESS_IF" -j ACCEPT 2>/dev/null; then
    echo "[lxc-net] adding FORWARD rule $BRIDGE -> $EGRESS_IF"
    iptables -A FORWARD -i "$BRIDGE" -o "$EGRESS_IF" -j ACCEPT
fi
if ! iptables -C FORWARD -i "$EGRESS_IF" -o "$BRIDGE" -m state --state RELATED,ESTABLISHED -j ACCEPT 2>/dev/null; then
    echo "[lxc-net] adding FORWARD rule $EGRESS_IF -> $BRIDGE (established)"
    iptables -A FORWARD -i "$EGRESS_IF" -o "$BRIDGE" -m state --state RELATED,ESTABLISHED -j ACCEPT
fi

echo "[lxc-net] LXC build network ready: bridge $BRIDGE ($BRIDGE_ADDR), DHCP 10.0.3.10-10.0.3.20, NAT via $EGRESS_IF"
