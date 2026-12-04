#!/usr/bin/env bash
# ==============================================================================
# LPS / UFRJ - 05_setup_tools.sh
# Debian 13 (Trixie) - Deploy / Update OpenVPN REST CLI Tools to /usr/local/sbin
# Installs Debian-packaged Python deps (no pip3 needed) & writes /etc/lps-openvpn/.env
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"
TOOLS_SRC_DIR="${REPO_DIR}/files/tools"
TOOLS_DST_DIR="/usr/local/sbin"
ENV_DST_DIR="/etc/lps-openvpn"

if [ -f "${REPO_DIR}/config.env" ]; then
    # shellcheck disable=SC1091
    source "${REPO_DIR}/config.env"
fi

COMPOSE_FILE="${COMPOSE_FILE:-files/docker-compose.yaml}"
if [[ "${COMPOSE_FILE}" = /* ]]; then
    COMPOSE_SRC="${COMPOSE_FILE}"
else
    COMPOSE_SRC="${REPO_DIR}/${COMPOSE_FILE}"
fi

echo "=============================================================================="
echo "🛠️  [Step 5/5] Installing / Updating OpenVPN CLI Tools (Debian 13)"
echo "   Source : ${TOOLS_SRC_DIR}"
echo "   Target : ${TOOLS_DST_DIR}"
echo "=============================================================================="

if [ "$(id -u)" -ne 0 ]; then
    echo "❌ Error: This script must be run as root (or via sudo)." >&2
    exit 1
fi

export DEBIAN_FRONTEND=noninteractive

# 1. Install Debian 13 APT Python packages for CLI tools (typer, rich, pydantic, httpx, ldap3)
if ! python3 -c "import typer, rich, pydantic, httpx" >/dev/null 2>&1; then
    echo "🐍 Installing Debian Python packages (typer, rich, pydantic, httpx, ldap3)..."
    apt-get update -y
    apt-get install -y --no-install-recommends \
        python3-typer \
        python3-rich \
        python3-pydantic \
        python3-httpx \
        python3-ldap3 || \
    apt-get install -y --no-install-recommends \
        python3-typer \
        python3-rich \
        python3-pydantic \
        python3-httpx
fi

# 2. Persist resolved runtime config for local CLI (Modo 1: CLI -> http://127.0.0.1:8080 -> REST)
mkdir -p "${TOOLS_DST_DIR}" "${ENV_DST_DIR}"
if [ -f "${COMPOSE_SRC}" ]; then
    cp -f "${COMPOSE_SRC}" "${ENV_DST_DIR}/docker-compose.yaml"
    chmod 0644 "${ENV_DST_DIR}/docker-compose.yaml"
fi

OPENVPN_API_PORT="${OPENVPN_API_PORT:-8080}"
OPENVPN_API_URL="${OPENVPN_API_URL:-http://127.0.0.1:${OPENVPN_API_PORT}}"

cat <<EOF > "${ENV_DST_DIR}/.env"
OPENVPN_IMAGE=${OPENVPN_IMAGE:-kylemanna/openvpn}
OPENVPN_CONTAINER_NAME=${OPENVPN_CONTAINER_NAME:-openvpn}
OPENVPN_PORT=${OPENVPN_PORT:-3000}
OPENVPN_VOLUME_DIR=${OPENVPN_VOLUME_DIR:-/mnt/market_place/volumes/openvpn}
OPENVPN_BACKUP_DIR=${OPENVPN_BACKUP_DIR:-/mnt/market_place/backups/openvpn}
OPENVPN_API_IMAGE=${OPENVPN_API_IMAGE:-lps-openvpn-api:latest}
OPENVPN_API_CONTAINER_NAME=${OPENVPN_API_CONTAINER_NAME:-openvpn-api}
OPENVPN_API_BIND=${OPENVPN_API_BIND:-127.0.0.1}
OPENVPN_API_PORT=${OPENVPN_API_PORT}
OPENVPN_API_URL=${OPENVPN_API_URL}
OPENVPN_API_KEY=${OPENVPN_API_KEY:-}
OPENVPN_CA_PASS=${OPENVPN_CA_PASS:-}
OPENVPN_API_DOCS=${OPENVPN_API_DOCS:-true}
LDAP_URI=${LDAP_URI:-ldap://auth-server.lps.ufrj.br}
LDAP_BASE_DN=${LDAP_BASE_DN:-ou=People,dc=lps,dc=ufrj,dc=br}
LDAP_GROUP_BASE_DN=${LDAP_GROUP_BASE_DN:-ou=group,dc=lps,dc=ufrj,dc=br}
LDAP_USER_FILTER=${LDAP_USER_FILTER:-(objectClass=posixAccount)}
EOF
chmod 0600 "${ENV_DST_DIR}/.env"

# 3. Remove obsolete legacy .sh tools if previously deployed
for legacy in create_user.sh list_users.sh revoke_user.sh; do
    if [ -f "${TOOLS_DST_DIR}/${legacy}" ]; then
        rm -f "${TOOLS_DST_DIR}/${legacy}"
        echo "   - Removed legacy tool: ${TOOLS_DST_DIR}/${legacy}"
    fi
done

# 4. Install shared openvpn_client library to /usr/local/lib/lps-openvpn
LIB_DST_DIR="/usr/local/lib/lps-openvpn"
if [ -d "${REPO_DIR}/client/openvpn_client" ]; then
    mkdir -p "${LIB_DST_DIR}"
    rm -rf "${LIB_DST_DIR}/openvpn_client"
    cp -r "${REPO_DIR}/client/openvpn_client" "${LIB_DST_DIR}/openvpn_client"
    find "${LIB_DST_DIR}/openvpn_client" -type d -exec chmod 0755 {} +
    find "${LIB_DST_DIR}/openvpn_client" -type f -exec chmod 0644 {} +
    echo "   + Installed library: ${LIB_DST_DIR}/openvpn_client"
fi

# 5. Deploy executable CLI tools
INSTALLED_COUNT=0
for tool in "${TOOLS_SRC_DIR}"/*; do
    [ -f "${tool}" ] || continue
    name="$(basename "${tool}")"
    case "${name}" in
        .*|README*|*.md|*.sh) continue ;;
    esac
    install -o root -g root -m 0755 "${tool}" "${TOOLS_DST_DIR}/${name}"
    echo "   + Installed: ${TOOLS_DST_DIR}/${name} (root:root 0755)"
    INSTALLED_COUNT=$((INSTALLED_COUNT + 1))
done

echo "✅ Deployed ${INSTALLED_COUNT} tool(s) to ${TOOLS_DST_DIR} (env saved to ${ENV_DST_DIR}/.env, chmod 600)."
