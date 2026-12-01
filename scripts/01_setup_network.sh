#!/bin/bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"

if [ -f "${REPO_DIR}/config.env" ]; then
    # shellcheck disable=SC1091
    source "${REPO_DIR}/config.env"
fi

NODE_HOSTNAME="${NODE_HOSTNAME:-vpn-server}"
NODE_IP="${NODE_IP:-146.164.147.6}"
NETMASK="${NETMASK:-255.255.255.0}"
GATEWAY="${GATEWAY:-146.164.147.1}"
DNS_SERVERS="${DNS_SERVERS:-146.164.147.2 8.8.8.8 8.8.8.4}"
DOMAIN="${DOMAIN:-lps.ufrj.br}"
ADMIN_USER="${ADMIN_USER:-cluster}"
AUTO_REBOOT="${AUTO_REBOOT:-true}"

#
# Hostname & /etc/hosts
#
if command -v hostnamectl >/dev/null 2>&1; then
    hostnamectl set-hostname "${NODE_HOSTNAME}" || true
else
    echo "${NODE_HOSTNAME}" > /etc/hostname
fi

if ! grep -qE "[[:space:]]${NODE_HOSTNAME}(\.${DOMAIN})?([[:space:]]|\$)" /etc/hosts; then
    echo "${NODE_IP} ${NODE_HOSTNAME}.${DOMAIN} ${NODE_HOSTNAME}" >> /etc/hosts
fi

#
# Add admin user to sudoers
#
if id "${ADMIN_USER}" >/dev/null 2>&1; then
    usermod -aG sudo "${ADMIN_USER}"
    echo "${ADMIN_USER} ALL=(ALL:ALL) NOPASSWD: ALL" > "/etc/sudoers.d/${ADMIN_USER}"
    chmod 0440 "/etc/sudoers.d/${ADMIN_USER}"
fi

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y net-tools

if [ -n "${NET_INTERFACE:-}" ]; then
    network_interface="${NET_INTERFACE}"
else
    network_interface=$(ip link | awk -F: '$0 !~ "lo|vir|wl|^[^0-9]"{print $2;getline}' | xargs)
fi

cat <<EOF > /etc/network/interfaces
# and how to activate them. For more information, see interfaces(5).

source /etc/network/interfaces.d/*

# The loopback network interface
auto lo
iface lo inet loopback

auto ${network_interface}
iface ${network_interface} inet static
  address ${NODE_IP}
  netmask ${NETMASK}
  gateway ${GATEWAY}
  dns-nameservers ${DNS_SERVERS}
EOF

systemctl restart networking
ifconfig

#
# resolv
#
DEBIAN_FRONTEND=noninteractive apt-get install -y vim resolvconf
mkdir -p /etc/resolvconf/resolv.conf.d
{
    for ns in ${DNS_SERVERS}; do
        echo "nameserver ${ns}"
    done
    echo "search ${DOMAIN}"
} > /etc/resolvconf/resolv.conf.d/head
service resolvconf restart

#
# Others
#
DEBIAN_FRONTEND=noninteractive apt-get install -y htop sshpass

if [ "${AUTO_REBOOT}" = "true" ]; then
    reboot now
fi
