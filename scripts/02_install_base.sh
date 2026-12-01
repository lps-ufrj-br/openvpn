#!/bin/bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"

if [ -f "${REPO_DIR}/config.env" ]; then
    # shellcheck disable=SC1091
    source "${REPO_DIR}/config.env"
fi

ADMIN_USER="${ADMIN_USER:-cluster}"
NFS_MARKETPLACE="${NFS_MARKETPLACE:-10.1.1.202:/volume1/market_place}"
NFS_MOUNT_POINT="${NFS_MOUNT_POINT:-/mnt/market_place}"
NFS_MOUNT_OPTS="${NFS_MOUNT_OPTS:-rsize=32768,wsize=32768,bg,sync,nolock}"
AUTO_REBOOT="${AUTO_REBOOT:-true}"

#
# Install dependencies
#
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y htop vim git sshpass curl wget

#
# Setup NFS
#
DEBIAN_FRONTEND=noninteractive apt-get install -y nfs-common
mkdir -p "${NFS_MOUNT_POINT}"

FSTAB_ENTRY="${NFS_MARKETPLACE} ${NFS_MOUNT_POINT} nfs ${NFS_MOUNT_OPTS} 0 0"
if ! grep -Fq "${NFS_MOUNT_POINT}" /etc/fstab; then
    echo "${FSTAB_ENTRY}" >> /etc/fstab
fi
mount -a || true

#
# Install Docker (Debian 11)
#
DEBIAN_FRONTEND=noninteractive apt-get install -y \
    ca-certificates \
    curl \
    gnupg \
    lsb-release

mkdir -p /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg | gpg --dearmor --yes -o /etc/apt/keyrings/docker.gpg

echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/debian \
  $(lsb_release -cs) stable" > /etc/apt/sources.list.d/docker.list

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose

groupadd -f docker
gpasswd -a root docker
if id "${ADMIN_USER}" >/dev/null 2>&1; then
    gpasswd -a "${ADMIN_USER}" docker
fi

if [ "${AUTO_REBOOT}" = "true" ]; then
    reboot now
fi
