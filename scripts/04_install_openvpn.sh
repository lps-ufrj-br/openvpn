#!/usr/bin/env bash
# ==============================================================================
# LPS / UFRJ - 04_install_openvpn.sh
# First-Time OpenVPN Config & PKI Initialization (Safe Guard Against Overwrite)
# ==============================================================================
set -euo pipefail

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
COMPOSE_FILE="${COMPOSE_FILE:-server/docker-compose.yaml}"
FORCE_INIT="${FORCE_INIT:-false}"

if [ "${1:-}" = "--force" ]; then
    FORCE_INIT="true"
fi

if [[ "${COMPOSE_FILE}" = /* ]]; then
    COMPOSE_PATH="${COMPOSE_FILE}"
else
    COMPOSE_PATH="${REPO_DIR}/${COMPOSE_FILE}"
fi

if docker compose version >/dev/null 2>&1; then
    COMPOSE_CMD=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE_CMD=(docker-compose)
else
    echo "❌ Error: Neither 'docker compose' nor 'docker-compose' is installed." >&2
    exit 1
fi

echo "=============================================================================="
echo "🔐 [Step 4/5] OpenVPN First-Time PKI Initialization"
echo "   Public Endpoint : ${OPENVPN_PROTO}://${OPENVPN_PUBLIC_HOST}:${OPENVPN_PORT}"
echo "   PKI Volume Dir  : ${OPENVPN_VOLUME_DIR}"
echo "=============================================================================="

if [ -f "${OPENVPN_VOLUME_DIR}/pki/ca.crt" ] && [ "${FORCE_INIT}" != "true" ]; then
    echo "⚠️  Existing OpenVPN PKI detected at ${OPENVPN_VOLUME_DIR}/pki/ca.crt!"
    echo "    Aborting to prevent overwriting production CA and client certificates."
    echo "    To start the existing server, run: make up"
    echo "    To force re-initialization (DESTRUCTIVE), run: bash scripts/04_install_openvpn.sh --force"
    exit 1
fi

export OPENVPN_IMAGE OPENVPN_CONTAINER_NAME OPENVPN_PORT OPENVPN_VOLUME_DIR

mkdir -p "${OPENVPN_VOLUME_DIR}"

"${COMPOSE_CMD[@]}" -f "${COMPOSE_PATH}" run --rm openvpn ovpn_genconfig -u "${OPENVPN_PROTO}://${OPENVPN_PUBLIC_HOST}:${OPENVPN_PORT}"
"${COMPOSE_CMD[@]}" -f "${COMPOSE_PATH}" run --rm openvpn ovpn_initpki
chown -R "$(whoami):" "${OPENVPN_VOLUME_DIR}" 2>/dev/null || true
"${COMPOSE_CMD[@]}" -f "${COMPOSE_PATH}" up -d openvpn

echo "✅ OpenVPN PKI initialized and container started!"
