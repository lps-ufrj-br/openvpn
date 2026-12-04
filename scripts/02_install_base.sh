#!/usr/bin/env bash
# ==============================================================================
# LPS / UFRJ - 02_install_base.sh
# Debian 13 (Trixie) - Base Utilities, Locales, NTP, Resilient NFS, UFW & MOTD
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"

if [ -f "${REPO_DIR}/config.env" ]; then
    # shellcheck disable=SC1091
    source "${REPO_DIR}/config.env"
fi

NFS_MARKETPLACE="${NFS_MARKETPLACE:-10.1.1.202:/volume1/market_place}"
NFS_MOUNT_POINT="${NFS_MOUNT_POINT:-/mnt/market_place}"
NFS_MOUNT_OPTS="${NFS_MOUNT_OPTS:-_netdev,nofail,nolock,timeo=14,retrans=2,rsize=32768,wsize=32768,bg,intr,sync}"
OPENVPN_PORT="${OPENVPN_PORT:-3000}"
OPENVPN_PROTO="${OPENVPN_PROTO:-udp}"
OPENVPN_API_PORT="${OPENVPN_API_PORT:-8080}"
UFW_API_ALLOW_CIDR="${UFW_API_ALLOW_CIDR:-146.164.147.0/24}"
AUTO_REBOOT="${AUTO_REBOOT:-false}"

echo "=============================================================================="
echo "📦 [Step 2/5] Installing Base Packages, Locales, NTP, NFS & UFW (Debian 13)"
echo "=============================================================================="

if [ "$(id -u)" -ne 0 ]; then
    echo "❌ Error: This script must be run as root (or via sudo)." >&2
    exit 1
fi

export DEBIAN_FRONTEND=noninteractive

# 1. Base system packages
apt-get update -y
apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    wget \
    git \
    vim \
    htop \
    jq \
    gnupg \
    locales \
    systemd-timesyncd \
    nfs-common \
    iproute2 \
    dnsutils \
    ufw \
    sudo \
    make

# 2. UTF-8 locales & macOS SSH setlocale fix
echo "🌐 Configuring UTF-8 locales and SSH AcceptEnv..."
sed -i 's/^# *\(en_US.UTF-8 UTF-8\)/\1/' /etc/locale.gen 2>/dev/null || true
sed -i 's/^# *\(pt_BR.UTF-8 UTF-8\)/\1/' /etc/locale.gen 2>/dev/null || true
locale-gen 2>/dev/null || true
update-locale LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 2>/dev/null || true

if [ -f /etc/ssh/sshd_config ]; then
    sed -i 's/^[[:space:]]*AcceptEnv/#AcceptEnv/' /etc/ssh/sshd_config
    if [ ! -f /.dockerenv ]; then
        systemctl reload ssh 2>/dev/null || systemctl reload sshd 2>/dev/null || true
    fi
fi

# 3. Resilient NFS mount (/mnt/market_place)
echo "💾 Configuring resilient NFS mount (${NFS_MARKETPLACE} -> ${NFS_MOUNT_POINT})..."
mkdir -p "${NFS_MOUNT_POINT}"

if ! grep -qs "[[:space:]]${NFS_MOUNT_POINT}[[:space:]]" /etc/fstab; then
    echo "${NFS_MARKETPLACE} ${NFS_MOUNT_POINT} nfs ${NFS_MOUNT_OPTS} 0 0" >> /etc/fstab
    echo "   + Added ${NFS_MOUNT_POINT} to /etc/fstab"
fi

mkdir -p /etc/systemd/system.conf.d
cat << 'EOF' > /etc/systemd/system.conf.d/50-nfs-shutdown.conf
[Manager]
DefaultTimeoutStopSec=10s
EOF

if [ ! -f /.dockerenv ]; then
    systemctl daemon-reload 2>/dev/null || true
    mount -a 2>/dev/null || true
    systemctl enable systemd-timesyncd 2>/dev/null || true
    systemctl restart systemd-timesyncd 2>/dev/null || true
    timedatectl set-ntp true 2>/dev/null || true
fi

# 4. Firewall rules (UFW) — allow SSH, OpenVPN UDP port, and REST API from internal LAN
if command -v ufw >/dev/null 2>&1 && [ ! -f /.dockerenv ]; then
    echo "🔥 Configuring UFW firewall rules..."
    ufw default deny incoming || true
    ufw default allow outgoing || true
    ufw allow 22/tcp comment 'SSH' || true
    ufw allow "${OPENVPN_PORT}/${OPENVPN_PROTO}" comment 'OpenVPN' || true
    ufw allow from "${UFW_API_ALLOW_CIDR}" to any port "${OPENVPN_API_PORT}" proto tcp comment 'OpenVPN REST API (LAN)' || true
    ufw --force enable || true
fi

# 5. Deploy MOTD welcome banner
if [ -f "${REPO_DIR}/files/00-main-message" ]; then
    mkdir -p /etc/update-motd.d
    cp "${REPO_DIR}/files/00-main-message" /etc/update-motd.d/00-main-message
    chmod 0755 /etc/update-motd.d/00-main-message
    echo "📣 Installed MOTD banner (/etc/update-motd.d/00-main-message)."
fi

echo "✅ Base system, locales, NTP, NFS, UFW, and MOTD configured successfully!"

if [ "${AUTO_REBOOT}" = "true" ] && [ ! -f /.dockerenv ]; then
    echo "🔄 Rebooting server..."
    reboot now
fi
