#!/usr/bin/env bash
# ==============================================================================
# LPS / UFRJ - test_in_docker.sh
# Automated Validation Runner for OpenVPN Server Scripts on Debian 13 (Trixie)
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
DOCKER_IMAGE="${DOCKER_IMAGE:-debian:trixie-slim}"

C_RESET="\033[0m"
C_BOLD="\033[1m"
C_GREEN="\033[32m"
C_RED="\033[31m"
C_CYAN="\033[36m"
C_BLUE="\033[34m"

if [ ! -f /.dockerenv ] && [ "${1:-}" != "--inside" ]; then
    TARGET_CMD="${1:-all}"
    shift || true
    echo -e "${C_CYAN}${C_BOLD}🐳 Launching OpenVPN Debian 13 Test in Docker ($DOCKER_IMAGE)${C_RESET}"
    if [ "$TARGET_CMD" = "shell" ]; then
        exec docker run --rm -it --platform linux/amd64 --privileged \
            -v "$WORK_DIR:/workspace" -w /workspace "$DOCKER_IMAGE" bash
    fi
    exec docker run --rm --platform linux/amd64 --privileged \
        -v "$WORK_DIR:/workspace" -w /workspace "$DOCKER_IMAGE" \
        bash -c "./tests/test_in_docker.sh --inside $TARGET_CMD $*"
fi

[ "${1:-}" = "--inside" ] && shift
STEP="${1:-all}"

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq >/dev/null
apt-get install -qq -y sudo iproute2 procps ca-certificates curl make >/dev/null

TEST_RESULTS=()

run_step_01() {
    if AUTO_REBOOT=false ./scripts/01_setup_network.sh 146.164.147.6 vpn-server; then
        if [ -f /etc/network/interfaces ] && grep -q "146.164.147.6" /etc/network/interfaces && grep -q "146.164.147.2" /etc/resolv.conf; then
            TEST_RESULTS+=("${C_GREEN}[✓] Step 01: Static Network & Persistent DNS ........... PASSED${C_RESET}")
            return 0
        fi
    fi
    TEST_RESULTS+=("${C_RED}[✗] Step 01: Static Network & Persistent DNS ........... FAILED${C_RESET}")
    return 1
}

run_step_02() {
    if AUTO_REBOOT=false ./scripts/02_install_base.sh; then
        if grep -q "/mnt/market_place" /etc/fstab && [ -x /etc/update-motd.d/00-main-message ]; then
            TEST_RESULTS+=("${C_GREEN}[✓] Step 02: Base Packages, NFS & MOTD ................. PASSED${C_RESET}")
            return 0
        fi
    fi
    TEST_RESULTS+=("${C_RED}[✗] Step 02: Base Packages, NFS & MOTD ................. FAILED${C_RESET}")
    return 1
}

run_step_03() {
    if AUTO_REBOOT=false ./scripts/03_install_docker.sh; then
        if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 && [ -f /etc/docker/daemon.json ]; then
            TEST_RESULTS+=("${C_GREEN}[✓] Step 03: Docker CE & Compose v2 .................... PASSED${C_RESET}")
            return 0
        fi
    fi
    TEST_RESULTS+=("${C_RED}[✗] Step 03: Docker CE & Compose v2 .................... FAILED${C_RESET}")
    return 1
}

run_step_05() {
    if ./scripts/05_setup_tools.sh; then
        if [ -x /usr/local/sbin/vpn-user ] && [ -x /usr/local/sbin/vpn-backup ] && [ -f /etc/lps-openvpn/.env ]; then
            TEST_RESULTS+=("${C_GREEN}[✓] Step 05: REST CLI Tools & Python APT Deps .......... PASSED${C_RESET}")
            return 0
        fi
    fi
    TEST_RESULTS+=("${C_RED}[✗] Step 05: REST CLI Tools & Python APT Deps .......... FAILED${C_RESET}")
    return 1
}

case "$STEP" in
    01|network) run_step_01 || true ;;
    02|base) run_step_01 || true; run_step_02 || true ;;
    03|docker) run_step_03 || true ;;
    05|tools) run_step_05 || true ;;
    all)
        run_step_01 || true
        run_step_02 || true
        run_step_03 || true
        run_step_05 || true
        ;;
    *)
        echo "Unknown step: $STEP (use: 01, 02, 03, 05, all, shell)"
        exit 1
        ;;
esac

FAIL_COUNT=0
for res in "${TEST_RESULTS[@]}"; do
    echo -e "$res"
    [[ "$res" == *"FAILED"* ]] && FAIL_COUNT=$((FAIL_COUNT + 1))
done
[ "$FAIL_COUNT" -eq 0 ]
