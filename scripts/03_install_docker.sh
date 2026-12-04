#!/usr/bin/env bash
# ==============================================================================
# LPS / UFRJ - 03_install_docker.sh
# Debian 13 (Trixie) - Docker CE, Compose v2 Plugin & Log Rotation
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"

if [ -f "${REPO_DIR}/config.env" ]; then
    # shellcheck disable=SC1091
    source "${REPO_DIR}/config.env"
fi

ADMIN_USER="${ADMIN_USER:-cluster}"
AUTO_REBOOT="${AUTO_REBOOT:-false}"

echo "=============================================================================="
echo "🐳 [Step 3/5] Installing Docker CE & Docker Compose v2 Plugin (Debian 13)"
echo "=============================================================================="

if [ "$(id -u)" -ne 0 ]; then
    echo "❌ Error: This script must be run as root (or via sudo)." >&2
    exit 1
fi

export DEBIAN_FRONTEND=noninteractive

apt-get update -y
apt-get install -y --no-install-recommends ca-certificates curl gnupg

install -m 0755 -d /etc/apt/keyrings
if [ ! -f /etc/apt/keyrings/docker.asc ]; then
    curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
fi

# Detect Debian codename (use bookworm suite when trixie upstream repo is unavailable)
DEBIAN_CODENAME="$(grep -oP 'VERSION_CODENAME=\K\w+' /etc/os-release 2>/dev/null || echo "trixie")"
if [ "${DEBIAN_CODENAME}" = "trixie" ]; then
    REPO_SUITE="bookworm"
else
    REPO_SUITE="${DEBIAN_CODENAME}"
fi

# Remove legacy .list file if upgrading from older setup
rm -f /etc/apt/sources.list.d/docker.list /etc/apt/keyrings/docker.gpg

cat <<EOF > /etc/apt/sources.list.d/docker.sources
Types: deb
URIs: https://download.docker.com/linux/debian
Suites: ${REPO_SUITE}
Components: stable
Signed-By: /etc/apt/keyrings/docker.asc
EOF

apt-get update -y
apt-get install -y \
    docker-ce \
    docker-ce-cli \
    containerd.io \
    docker-buildx-plugin \
    docker-compose-plugin

# Configure daemon log rotation to prevent disk exhaustion
mkdir -p /etc/docker
cat << 'EOF' > /etc/docker/daemon.json
{
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "50m",
    "max-file": "3"
  }
}
EOF

groupadd -f docker
gpasswd -a root docker >/dev/null 2>&1 || true
if id "${ADMIN_USER}" >/dev/null 2>&1; then
    gpasswd -a "${ADMIN_USER}" docker >/dev/null 2>&1 || true
    echo "   + Added '${ADMIN_USER}' to docker group."
fi

if [ ! -f /.dockerenv ]; then
    systemctl enable docker containerd 2>/dev/null || true
    systemctl restart docker 2>/dev/null || true
fi

echo "✅ Docker CE & Docker Compose v2 installed successfully!"

if [ "${AUTO_REBOOT}" = "true" ] && [ ! -f /.dockerenv ]; then
    echo "🔄 Rebooting server..."
    reboot now
fi
