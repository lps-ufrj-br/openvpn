#!/usr/bin/env bash
# ==============================================================================
# LPS / UFRJ - 00_configure_env.sh
# Interactive Environment, Storage & API Key Assistant for OpenVPN Server
# Updates config.env and writes ./token.key (chmod 0600) at repository root.
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(dirname "$SCRIPT_DIR")"
CONFIG_FILE="${REPO_DIR}/config.env"
TOKEN_FILE="${REPO_DIR}/token.key"
NONINTERACTIVE="${NONINTERACTIVE:-false}"

if [ -f "${CONFIG_FILE}" ]; then
    # shellcheck disable=SC1090
    source "${CONFIG_FILE}"
fi

# Current defaults
CUR_HOSTNAME="${NODE_HOSTNAME:-vpn-server}"
CUR_IP="${NODE_IP:-146.164.147.6}"
CUR_NETMASK="${NETMASK:-24}"
CUR_GATEWAY="${GATEWAY:-146.164.147.1}"
CUR_DNS_SERVER_IP="${DNS_SERVER_IP:-146.164.147.2}"
CUR_DNS_SERVERS="${DNS_SERVERS:-146.164.147.2 8.8.8.8 1.1.1.1}"
CUR_DOMAIN="${DOMAIN:-lps.ufrj.br}"
CUR_NET_IFACE="${NET_INTERFACE:-}"
CUR_ADMIN="${ADMIN_USER:-cluster}"
CUR_NFS_SHARE="${NFS_MARKETPLACE:-10.1.1.202:/volume1/market_place}"
CUR_NFS_MOUNT="${NFS_MOUNT_POINT:-/mnt/market_place}"
CUR_NFS_OPTS="${NFS_MOUNT_OPTS:-_netdev,nofail,nolock,timeo=14,retrans=2,rsize=32768,wsize=32768,bg,intr,sync}"
CUR_OVPN_IMAGE="${OPENVPN_IMAGE:-kylemanna/openvpn}"
CUR_OVPN_CONTAINER="${OPENVPN_CONTAINER_NAME:-openvpn}"
CUR_OVPN_PROTO="${OPENVPN_PROTO:-udp}"
CUR_OVPN_PORT="${OPENVPN_PORT:-3000}"
CUR_OVPN_VOL="${OPENVPN_VOLUME_DIR:-${CUR_NFS_MOUNT}/volumes/openvpn}"
CUR_OVPN_BKP="${OPENVPN_BACKUP_DIR:-${CUR_NFS_MOUNT}/backups/openvpn}"
CUR_COMPOSE_FILE="${COMPOSE_FILE:-server/docker-compose.yaml}"
CUR_API_IMAGE="${OPENVPN_API_IMAGE:-lps-openvpn-api:latest}"
CUR_API_CONTAINER="${OPENVPN_API_CONTAINER_NAME:-openvpn-api}"
CUR_API_BIND="${OPENVPN_API_BIND:-127.0.0.1}"
CUR_API_PORT="${OPENVPN_API_PORT:-8080}"
CUR_API_KEY="${OPENVPN_API_KEY:-}"
CUR_CA_PASS="${OPENVPN_CA_PASS:-}"
CUR_API_DOCS="${OPENVPN_API_DOCS:-true}"
CUR_UFW_CIDR="${UFW_API_ALLOW_CIDR:-146.164.147.0/24}"
CUR_LDAP_URI="${LDAP_URI:-ldap://auth-server.lps.ufrj.br}"
CUR_LDAP_BASE="${LDAP_BASE_DN:-ou=People,dc=lps,dc=ufrj,dc=br}"
CUR_LDAP_GROUP_BASE="${LDAP_GROUP_BASE_DN:-ou=group,dc=lps,dc=ufrj,dc=br}"
CUR_LDAP_FILTER="${LDAP_USER_FILTER:-(objectClass=posixAccount)}"

generate_api_key() {
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex 32
    else
        python3 -c "import secrets; print(secrets.token_hex(32))"
    fi
}

mask_secret() {
    local val="$1"
    local len="${#val}"
    if [ "$len" -le 10 ]; then
        echo "******"
    else
        echo "${val:0:6}...${val: -4}"
    fi
}

escape_dq() {
    local s="$1"
    s="${s//\\/\\\\}"
    s="${s//\"/\\\"}"
    s="${s//\$/\\\$}"
    s="${s//\`/\\\`}"
    printf '%s' "$s"
}

echo "=============================================================================="
echo "⚙️  LPS / UFRJ - OpenVPN & REST API Interactive Configuration"
echo "=============================================================================="

if [ "${NONINTERACTIVE}" = "true" ]; then
    IN_HOSTNAME="${CUR_HOSTNAME}"
    IN_IP="${CUR_IP}"
    IN_NETMASK="${CUR_NETMASK}"
    IN_GATEWAY="${CUR_GATEWAY}"
    IN_NFS_SHARE="${CUR_NFS_SHARE}"
    IN_OVPN_VOL="${CUR_OVPN_VOL}"
    IN_OVPN_BKP="${CUR_OVPN_BKP}"
    IN_OVPN_PORT="${CUR_OVPN_PORT}"
    IN_API_BIND="${CUR_API_BIND}"
    IN_API_PORT="${CUR_API_PORT}"
    IN_API_KEY="${CUR_API_KEY:-$(generate_api_key)}"
    IN_CA_PASS="${CUR_CA_PASS}"
else
    echo ""
    echo "🌐 1. Network Identity:"
    read -r -p "   [?] Hostname [${CUR_HOSTNAME}]: " IN_HOSTNAME
    IN_HOSTNAME="${IN_HOSTNAME:-${CUR_HOSTNAME}}"
    read -r -p "   [?] Static IP Address [${CUR_IP}]: " IN_IP
    IN_IP="${IN_IP:-${CUR_IP}}"
    read -r -p "   [?] Netmask CIDR [${CUR_NETMASK}]: " IN_NETMASK
    IN_NETMASK="${IN_NETMASK:-${CUR_NETMASK}}"
    read -r -p "   [?] Default Gateway [${CUR_GATEWAY}]: " IN_GATEWAY
    IN_GATEWAY="${IN_GATEWAY:-${CUR_GATEWAY}}"

    echo ""
    echo "💾 2. Storage (NFS) & OpenVPN:"
    read -r -p "   [?] NFS Marketplace Share [${CUR_NFS_SHARE}]: " IN_NFS_SHARE
    IN_NFS_SHARE="${IN_NFS_SHARE:-${CUR_NFS_SHARE}}"
    read -r -p "   [?] OpenVPN PKI Volume Dir [${CUR_OVPN_VOL}]: " IN_OVPN_VOL
    IN_OVPN_VOL="${IN_OVPN_VOL:-${CUR_OVPN_VOL}}"
    read -r -p "   [?] OpenVPN Backup Dir [${CUR_OVPN_BKP}]: " IN_OVPN_BKP
    IN_OVPN_BKP="${IN_OVPN_BKP:-${CUR_OVPN_BKP}}"
    read -r -p "   [?] OpenVPN Public UDP Port [${CUR_OVPN_PORT}]: " IN_OVPN_PORT
    IN_OVPN_PORT="${IN_OVPN_PORT:-${CUR_OVPN_PORT}}"

    echo ""
    echo "🔌 3. FastAPI REST Sidecar (openvpn-api):"
    read -r -p "   [?] API Bind Address (127.0.0.1=local only, 0.0.0.0=LAN) [${CUR_API_BIND}]: " IN_API_BIND
    IN_API_BIND="${IN_API_BIND:-${CUR_API_BIND}}"
    read -r -p "   [?] API Port [${CUR_API_PORT}]: " IN_API_PORT
    IN_API_PORT="${IN_API_PORT:-${CUR_API_PORT}}"

    echo ""
    echo "🔑 4. REST API Authentication Key (OPENVPN_API_KEY):"
    if [ -n "${CUR_API_KEY}" ]; then
        echo "   ℹ️  Existing OPENVPN_API_KEY detected ($(mask_secret "${CUR_API_KEY}"))."
        read -r -p "   [?] Keep existing API key? [Y/n]: " keep_key
        if [[ "${keep_key:-Y}" =~ ^[nN]([oO])?$ ]]; then
            CUR_API_KEY=""
        else
            IN_API_KEY="${CUR_API_KEY}"
        fi
    fi

    if [ -z "${CUR_API_KEY}" ]; then
        echo "   ⚠️  OPENVPN_API_KEY not configured in config.env."
        echo "       1) Auto-generate a secure random key (64 hex chars) [Recommended]"
        echo "       2) Enter / paste an existing key manually"
        read -r -p "   [?] Select option [1]: " key_opt
        key_opt="${key_opt:-1}"
        if [ "${key_opt}" = "2" ]; then
            while true; do
                read -r -p "   [?] Paste OPENVPN_API_KEY: " IN_API_KEY
                IN_API_KEY="$(echo "${IN_API_KEY}" | xargs)"
                if [ -n "${IN_API_KEY}" ]; then
                    break
                fi
                echo "   ❌ API key cannot be empty."
            done
        else
            IN_API_KEY="$(generate_api_key)"
            echo "   ✅ Generated new OPENVPN_API_KEY: $(mask_secret "${IN_API_KEY}")"
        fi
    fi

    echo ""
    echo "🔐 5. EasyRSA CA Passphrase (optional):"
    if [ -n "${CUR_CA_PASS}" ]; then
        echo "   ℹ️  Existing OPENVPN_CA_PASS is already set in config.env."
        read -r -p "   [?] Keep existing CA passphrase? [Y/n]: " keep_ca
        if [[ "${keep_ca:-Y}" =~ ^[nN]([oO])?$ ]]; then
            read -r -s -p "   [?] Enter new OPENVPN_CA_PASS (leave empty to unset): " IN_CA_PASS
            echo ""
        else
            IN_CA_PASS="${CUR_CA_PASS}"
        fi
    else
        read -r -s -p "   [?] Enter OPENVPN_CA_PASS (leave empty if CA has no passphrase or to send per-request): " IN_CA_PASS
        echo ""
    fi
fi

# Persist config.env (preserving ${VAR:-default} override pattern)
ESC_API_KEY="$(escape_dq "${IN_API_KEY}")"
ESC_CA_PASS="$(escape_dq "${IN_CA_PASS}")"

cat <<EOF > "${CONFIG_FILE}"
# ==============================================================================
# LPS / UFRJ - Environment Configuration for OpenVPN Server (Debian 13 Trixie)
# ==============================================================================

# Server Identity & Network
NODE_HOSTNAME="\${NODE_HOSTNAME:-${IN_HOSTNAME}}"
NODE_IP="\${NODE_IP:-${IN_IP}}"
NETMASK="\${NETMASK:-${IN_NETMASK}}"
GATEWAY="\${GATEWAY:-${IN_GATEWAY}}"
DNS_SERVER_IP="\${DNS_SERVER_IP:-${CUR_DNS_SERVER_IP}}"
DNS_SERVERS="\${DNS_SERVERS:-${CUR_DNS_SERVERS}}"
DOMAIN="\${DOMAIN:-${CUR_DOMAIN}}"

# Network Interface (leave empty to auto-detect primary physical interface)
NET_INTERFACE="\${NET_INTERFACE:-${CUR_NET_IFACE}}"

# Local Admin User
ADMIN_USER="\${ADMIN_USER:-${CUR_ADMIN}}"

# Network Storage (NFS)
NFS_MARKETPLACE="\${NFS_MARKETPLACE:-${IN_NFS_SHARE}}"
NFS_MOUNT_POINT="\${NFS_MOUNT_POINT:-${CUR_NFS_MOUNT}}"
NFS_MOUNT_OPTS="\${NFS_MOUNT_OPTS:-${CUR_NFS_OPTS}}"

# OpenVPN Docker Service
OPENVPN_IMAGE="\${OPENVPN_IMAGE:-${CUR_OVPN_IMAGE}}"
OPENVPN_CONTAINER_NAME="\${OPENVPN_CONTAINER_NAME:-${CUR_OVPN_CONTAINER}}"
OPENVPN_PUBLIC_HOST="\${OPENVPN_PUBLIC_HOST:-\${NODE_IP}}"
OPENVPN_PROTO="\${OPENVPN_PROTO:-${CUR_OVPN_PROTO}}"
OPENVPN_PORT="\${OPENVPN_PORT:-${IN_OVPN_PORT}}"
OPENVPN_VOLUME_DIR="\${OPENVPN_VOLUME_DIR:-${IN_OVPN_VOL}}"
OPENVPN_BACKUP_DIR="\${OPENVPN_BACKUP_DIR:-${IN_OVPN_BKP}}"
COMPOSE_FILE="\${COMPOSE_FILE:-${CUR_COMPOSE_FILE}}"

# OpenVPN REST API Sidecar (FastAPI + Pydantic v2)
OPENVPN_API_IMAGE="\${OPENVPN_API_IMAGE:-${CUR_API_IMAGE}}"
OPENVPN_API_CONTAINER_NAME="\${OPENVPN_API_CONTAINER_NAME:-${CUR_API_CONTAINER}}"
OPENVPN_API_BIND="\${OPENVPN_API_BIND:-${IN_API_BIND}}"
OPENVPN_API_PORT="\${OPENVPN_API_PORT:-${IN_API_PORT}}"
OPENVPN_API_URL="\${OPENVPN_API_URL:-http://127.0.0.1:\${OPENVPN_API_PORT}}"
OPENVPN_API_KEY="\${OPENVPN_API_KEY:-${ESC_API_KEY}}"
OPENVPN_CA_PASS="\${OPENVPN_CA_PASS:-${ESC_CA_PASS}}"
OPENVPN_API_DOCS="\${OPENVPN_API_DOCS:-${CUR_API_DOCS}}"
UFW_API_ALLOW_CIDR="\${UFW_API_ALLOW_CIDR:-${CUR_UFW_CIDR}}"

# Central Auth Server (OpenLDAP on auth-server — used by \`vpn-user sync-ldap\`)
LDAP_URI="\${LDAP_URI:-${CUR_LDAP_URI}}"
LDAP_BASE_DN="\${LDAP_BASE_DN:-${CUR_LDAP_BASE}}"
LDAP_GROUP_BASE_DN="\${LDAP_GROUP_BASE_DN:-${CUR_LDAP_GROUP_BASE}}"
LDAP_USER_FILTER="\${LDAP_USER_FILTER:-${CUR_LDAP_FILTER}}"

# Automatic reboot at the end of scripts (set to "false" during chained installs)
AUTO_REBOOT="\${AUTO_REBOOT:-false}"
EOF
chmod 0600 "${CONFIG_FILE}"

# Write token.key at repository root (chmod 0600, gitignored) for easy copy
printf '%s\n' "${IN_API_KEY}" > "${TOKEN_FILE}"
chmod 0600 "${TOKEN_FILE}"

echo ""
echo "------------------------------------------------------------------------------"
echo "📋 Configuration Summary (saved to config.env & token.key — chmod 0600):"
echo "   Hostname / IP  : ${IN_HOSTNAME}.${CUR_DOMAIN} (${IN_IP}/${IN_NETMASK}, GW ${IN_GATEWAY})"
echo "   NFS Share      : ${IN_NFS_SHARE} -> ${CUR_NFS_MOUNT}"
echo "   PKI Volume     : ${IN_OVPN_VOL}"
echo "   Backup Dir     : ${IN_OVPN_BKP}"
echo "   OpenVPN Port   : ${IN_OVPN_PORT}/${CUR_OVPN_PROTO}"
echo "   REST API       : http://${IN_API_BIND}:${IN_API_PORT} (Swagger: /docs)"
echo "   API Key File   : ${TOKEN_FILE} ($(mask_secret "${IN_API_KEY}"))"
echo "   CA Passphrase  : $([ -n "${IN_CA_PASS}" ] && echo 'configured' || echo 'not set (optional / per-request)')"
echo "------------------------------------------------------------------------------"
