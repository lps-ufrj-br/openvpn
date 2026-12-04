#!/usr/bin/env bash
# ==============================================================================
# LPS / UFRJ - 01_setup_network.sh
# Debian 13 (Trixie) - Static Networking, Hostname, Persistent DNS & Sudoers
# Target Host: vpn-server.lps.ufrj.br (146.164.147.6)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"

if [ -f "${REPO_DIR}/config.env" ]; then
    # shellcheck disable=SC1091
    source "${REPO_DIR}/config.env"
fi

NODE_IP="${1:-${NODE_IP:-146.164.147.6}}"
NODE_HOSTNAME="${2:-${NODE_HOSTNAME:-vpn-server}}"
NETMASK="${NETMASK:-24}"
GATEWAY="${GATEWAY:-146.164.147.1}"
DNS_SERVERS="${DNS_SERVERS:-146.164.147.2 8.8.8.8 1.1.1.1}"
DOMAIN="${DOMAIN:-lps.ufrj.br}"
ADMIN_USER="${ADMIN_USER:-cluster}"
AUTO_REBOOT="${AUTO_REBOOT:-false}"

echo "=============================================================================="
echo "🌐 [Step 1/5] Configuring Static Network, Hostname & Persistent DNS (Debian 13)"
echo "   Hostname : ${NODE_HOSTNAME}.${DOMAIN}"
echo "   IP/Mask  : ${NODE_IP}/${NETMASK} | Gateway: ${GATEWAY}"
echo "   DNS      : ${DNS_SERVERS}"
echo "=============================================================================="

if [ "$(id -u)" -ne 0 ]; then
    echo "❌ Error: This script must be run as root (or via sudo)." >&2
    exit 1
fi

export DEBIAN_FRONTEND=noninteractive

# 1. Hostname & /etc/hosts
echo "🏷️  Setting hostname..."
echo "${NODE_HOSTNAME}" > /etc/hostname
if [ ! -f /.dockerenv ] && command -v hostnamectl >/dev/null 2>&1; then
    hostnamectl set-hostname "${NODE_HOSTNAME}" || true
fi

if ! grep -qE "[[:space:]]${NODE_HOSTNAME}(\.${DOMAIN})?([[:space:]]|\$)" /etc/hosts; then
    echo "${NODE_IP} ${NODE_HOSTNAME}.${DOMAIN} ${NODE_HOSTNAME}" >> /etc/hosts
fi

# 2. Passwordless sudo for local admin user
if id "${ADMIN_USER}" >/dev/null 2>&1; then
    usermod -aG sudo "${ADMIN_USER}" || true
    echo "${ADMIN_USER} ALL=(ALL:ALL) NOPASSWD: ALL" > "/etc/sudoers.d/${ADMIN_USER}"
    chmod 0440 "/etc/sudoers.d/${ADMIN_USER}"
    echo "🔑 Configured NOPASSWD sudo for '${ADMIN_USER}'."
fi

# 3. Kernel panic recovery parameters
if ! grep -q "vm.panic_on_oom" /etc/sysctl.conf 2>/dev/null; then
    cat << 'EOF' >> /etc/sysctl.conf
vm.panic_on_oom=1
kernel.panic=10
EOF
fi
sysctl -p 2>/dev/null || true

# 4. Detect primary physical Ethernet interface
if [ -n "${NET_INTERFACE:-}" ]; then
    NET_IFACE="${NET_INTERFACE}"
else
    NET_IFACE="$(ip -o link show | awk -F': ' '$2 !~ /^(lo|docker|br-|veth|virbr|tun|tap|wl)/ {print $2; exit}')"
fi

if [ -z "${NET_IFACE:-}" ]; then
    echo "⚠️  Could not auto-detect Ethernet interface; defaulting to eth0."
    NET_IFACE="eth0"
fi
echo "🔌 Using network interface: ${NET_IFACE}"

# 5. Clean conflicting interface snippets & write static /etc/network/interfaces
mkdir -p /etc/network/interfaces.d
rm -f /etc/network/interfaces.d/* 2>/dev/null || true

cat <<EOF > /etc/network/interfaces
# Managed by LPS / UFRJ OpenVPN setup (Debian 13)
source /etc/network/interfaces.d/*

auto lo
iface lo inet loopback

auto ${NET_IFACE}
iface ${NET_IFACE} inet static
    address ${NODE_IP}/${NETMASK}
    gateway ${GATEWAY}
    dns-nameservers ${DNS_SERVERS}
    dns-search ${DOMAIN}
EOF

# 6. Persistent /etc/resolv.conf (immune to Debian 13 dhcpcd / NetworkManager overrides)
echo "🧭 Configuring persistent static /etc/resolv.conf..."
if [ ! -f /.dockerenv ]; then
    systemctl stop systemd-resolved systemd-networkd NetworkManager dhcpcd 2>/dev/null || true
    systemctl disable systemd-resolved systemd-networkd NetworkManager dhcpcd 2>/dev/null || true
fi

if [ -f /etc/dhcpcd.conf ] && ! grep -q "^nohook resolv.conf" /etc/dhcpcd.conf; then
    echo "nohook resolv.conf" >> /etc/dhcpcd.conf
fi

chattr -i /etc/resolv.conf 2>/dev/null || true
if [ -L /etc/resolv.conf ]; then
    rm -f /etc/resolv.conf
fi

{
    echo "search ${DOMAIN}"
    for ns in ${DNS_SERVERS}; do
        echo "nameserver ${ns}"
    done
} > /etc/resolv.conf
chmod 0644 /etc/resolv.conf

if [ ! -f /.dockerenv ]; then
    chattr +i /etc/resolv.conf 2>/dev/null || true
    systemctl restart networking 2>/dev/null || true
    ip -brief addr show "${NET_IFACE}" || true
fi

echo "✅ Network and persistent DNS configured successfully!"

if [ "${AUTO_REBOOT}" = "true" ] && [ ! -f /.dockerenv ]; then
    echo "🔄 Rebooting server..."
    reboot now
fi
