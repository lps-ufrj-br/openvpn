#!/bin/bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"

if [ -f "${REPO_DIR}/config.env" ]; then
    # shellcheck disable=SC1091
    source "${REPO_DIR}/config.env"
fi

NODE_IP="${NODE_IP:-146.164.147.6}"
OPENVPN_IMAGE="${OPENVPN_IMAGE:-kylemanna/openvpn}"
OPENVPN_CONTAINER_NAME="${OPENVPN_CONTAINER_NAME:-openvpn}"
OPENVPN_PUBLIC_HOST="${OPENVPN_PUBLIC_HOST:-${NODE_IP}}"
OPENVPN_PROTO="${OPENVPN_PROTO:-udp}"
OPENVPN_PORT="${OPENVPN_PORT:-3000}"
NFS_MOUNT_POINT="${NFS_MOUNT_POINT:-/mnt/market_place}"
OPENVPN_VOLUME_DIR="${OPENVPN_VOLUME_DIR:-${NFS_MOUNT_POINT}/volumes/openvpn}"
COMPOSE_FILE="${COMPOSE_FILE:-files/docker-compose.yaml}"

if [[ "${COMPOSE_FILE}" = /* ]]; then
    COMPOSE_PATH="${COMPOSE_FILE}"
else
    COMPOSE_PATH="${REPO_DIR}/${COMPOSE_FILE}"
fi

if command -v docker-compose >/dev/null 2>&1; then
    COMPOSE_CMD="docker-compose"
else
    COMPOSE_CMD="docker compose"
fi

export OPENVPN_IMAGE OPENVPN_CONTAINER_NAME OPENVPN_PORT OPENVPN_VOLUME_DIR

mkdir -p "${OPENVPN_VOLUME_DIR}"

${COMPOSE_CMD} -f "${COMPOSE_PATH}" run --rm openvpn ovpn_genconfig -u "${OPENVPN_PROTO}://${OPENVPN_PUBLIC_HOST}:${OPENVPN_PORT}"
${COMPOSE_CMD} -f "${COMPOSE_PATH}" run --rm openvpn ovpn_initpki
chown -R "$(whoami):" "${OPENVPN_VOLUME_DIR}" 2>/dev/null || true
${COMPOSE_CMD} -f "${COMPOSE_PATH}" up -d openvpn
