# ==============================================================================
# LPS / UFRJ - Makefile for OpenVPN Server (Debian 11)
# ==============================================================================
.DEFAULT_GOAL := help

SHELL := /bin/bash
CONFIG_ENV := config.env
SCRIPTS_DIR := scripts
COMPOSE_FILE ?= files/docker-compose.yaml
COMPOSE_CMD := $(shell command -v docker-compose >/dev/null 2>&1 && echo "docker-compose" || echo "docker compose")
TOOLS_SRC_DIR := files/tools
TOOLS_DST_DIR := /usr/local/sbin
COMPOSE_DST_DIR := /etc/lps-openvpn

# ANSI Color Codes
C_RESET  := \033[0m
C_RED    := \033[31m
C_GREEN  := \033[32m
C_YELLOW := \033[33m
C_BLUE   := \033[34m
C_CYAN   := \033[36m

# Helper to export config.env before running commands
LOAD_ENV = set -a; [ -f $(CONFIG_ENV) ] && source $(CONFIG_ENV); set +a

.PHONY: help check-root install network base init-openvpn up down restart logs status setup-tools resolv list dump-json ldap-users sync-ldap backup

help: ## Display this help menu
	@echo "=============================================================================="
	@echo "🔐 LPS OpenVPN Server (Debian 11) - Setup & Management"
	@echo "=============================================================================="
	@echo "🚀 Installation (Debian 11 — configured via $(CONFIG_ENV)):"
	@printf "  $(C_CYAN)%-20s$(C_RESET) %s\n" "install" "Run scripts/01 + 02 (AUTO_REBOOT=false) + setup-tools"
	@printf "  $(C_GREEN)%-20s$(C_RESET) %s\n" "network" "Run scripts/01_setup_network.sh"
	@printf "  $(C_GREEN)%-20s$(C_RESET) %s\n" "base" "Run scripts/02_install_base.sh (NFS + Docker)"
	@printf "  $(C_GREEN)%-20s$(C_RESET) %s\n" "init-openvpn" "Run scripts/03_install_openvpn.sh (first-time PKI init ONLY)"
	@printf "  $(C_CYAN)%-20s$(C_RESET) %s\n" "setup-tools" "Install/update all CLI tools from files/tools/ to /usr/local/sbin"
	@echo ""
	@echo "🐳 Docker Service Control:"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "up" "Start OpenVPN Docker container in detached mode"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "down" "Stop and remove OpenVPN Docker container"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "restart" "Restart OpenVPN Docker container"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "status" "Show OpenVPN container status"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "logs" "Follow OpenVPN container logs"
	@echo ""
	@echo "🛠️  VPN Management Utilities:"
	@printf "  $(C_YELLOW)%-20s$(C_RESET) %s\n" "list" "List OpenVPN clients via vpn-user"
	@printf "  $(C_YELLOW)%-20s$(C_RESET) %s\n" "dump-json" "Dump OpenVPN client inventory as JSON"
	@printf "  $(C_YELLOW)%-20s$(C_RESET) %s\n" "ldap-users" "List auth-server LDAP users & their OpenVPN status"
	@printf "  $(C_YELLOW)%-20s$(C_RESET) %s\n" "sync-ldap" "Create VPNs with random passwords for LDAP users (ARGS=...)"
	@printf "  $(C_YELLOW)%-20s$(C_RESET) %s\n" "backup" "Backup OpenVPN volume via vpn-backup"
	@printf "  $(C_YELLOW)%-20s$(C_RESET) %s\n" "resolv" "Write persistent static /etc/resolv.conf from $(CONFIG_ENV)"
	@echo "=============================================================================="

check-root:
	@if [ "$$(id -u)" -ne 0 ]; then \
		echo -e "$(C_RED)❌ Error: This target must be executed as root (or via sudo).$(C_RESET)"; \
		exit 1; \
	fi

install: check-root ## Run steps 1 & 2 (network + base) without intermediate reboot, then install CLI tools
	@echo "🚀 Running $(SCRIPTS_DIR)/01_setup_network.sh and $(SCRIPTS_DIR)/02_install_base.sh..."
	@AUTO_REBOOT=false bash $(SCRIPTS_DIR)/01_setup_network.sh
	@AUTO_REBOOT=false bash $(SCRIPTS_DIR)/02_install_base.sh
	@$(MAKE) setup-tools
	@echo "✅ Installation complete! Please reboot the server to finalize network/NFS/Docker changes."

network: check-root ## [Step 1] Run scripts/01_setup_network.sh
	@bash $(SCRIPTS_DIR)/01_setup_network.sh

base: check-root ## [Step 2] Run scripts/02_install_base.sh
	@bash $(SCRIPTS_DIR)/02_install_base.sh

init-openvpn: check-root ## [Step 3] Initialize OpenVPN config & PKI (first-time setup only)
	@bash $(SCRIPTS_DIR)/03_install_openvpn.sh

up: ## Start OpenVPN Docker container
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" up -d openvpn

down: ## Stop OpenVPN Docker container
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" down

restart: ## Restart OpenVPN Docker container
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" restart openvpn

status: ## Show OpenVPN container status
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" ps

logs: ## Follow OpenVPN container logs
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" logs -f openvpn

setup-tools: check-root ## Deploy/update all tools from files/tools/ to /usr/local/sbin
	@echo "🐍 Checking Python CLI dependencies (typer, rich, pydantic, ldap3)..."
	@if ! python3 -c "import typer, rich, pydantic, ldap3" >/dev/null 2>&1; then \
		if ! command -v pip3 >/dev/null 2>&1; then \
			apt-get update -y && DEBIAN_FRONTEND=noninteractive apt-get install -y python3-pip; \
		fi; \
		pip3 install --quiet typer rich pydantic ldap3 2>/dev/null || pip3 install --quiet --break-system-packages typer rich pydantic ldap3; \
	fi
	@echo "🛠️  Installing OpenVPN CLI tools from $(TOOLS_SRC_DIR) -> $(TOOLS_DST_DIR)..."
	@mkdir -p $(TOOLS_DST_DIR) $(COMPOSE_DST_DIR)
	@$(LOAD_ENV); \
		cp -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" "$(COMPOSE_DST_DIR)/docker-compose.yaml"; \
		chmod 0644 "$(COMPOSE_DST_DIR)/docker-compose.yaml"; \
		printf "OPENVPN_IMAGE=%s\nOPENVPN_CONTAINER_NAME=%s\nOPENVPN_PORT=%s\nOPENVPN_VOLUME_DIR=%s\nOPENVPN_BACKUP_DIR=%s\nLDAP_URI=%s\nLDAP_BASE_DN=%s\nLDAP_GROUP_BASE_DN=%s\nLDAP_USER_FILTER=%s\n" \
			"$${OPENVPN_IMAGE:-kylemanna/openvpn}" \
			"$${OPENVPN_CONTAINER_NAME:-openvpn}" \
			"$${OPENVPN_PORT:-3000}" \
			"$${OPENVPN_VOLUME_DIR:-/mnt/market_place/volumes/openvpn}" \
			"$${OPENVPN_BACKUP_DIR:-/mnt/market_place/backups/openvpn}" \
			"$${LDAP_URI:-ldap://auth-server.lps.ufrj.br}" \
			"$${LDAP_BASE_DN:-ou=People,dc=lps,dc=ufrj,dc=br}" \
			"$${LDAP_GROUP_BASE_DN:-ou=group,dc=lps,dc=ufrj,dc=br}" \
			"$${LDAP_USER_FILTER:-(objectClass=posixAccount)}" \
			> "$(COMPOSE_DST_DIR)/.env"; \
		chmod 0644 "$(COMPOSE_DST_DIR)/.env"
	@count=0; \
	for tool in $(TOOLS_SRC_DIR)/*; do \
		[ -f "$$tool" ] || continue; \
		name="$$(basename "$$tool")"; \
		case "$$name" in .*|README*|*.md|*.sh) continue ;; esac; \
		install -o root -g root -m 0755 "$$tool" "$(TOOLS_DST_DIR)/$$name"; \
		echo "   + Installed: $(TOOLS_DST_DIR)/$$name (root:root 0755)"; \
		count=$$((count + 1)); \
	done; \
	echo "✅ Deployed $$count tool(s) to $(TOOLS_DST_DIR)!"

resolv: check-root ## Write persistent static /etc/resolv.conf from config.env
	@$(LOAD_ENV); \
	systemctl stop systemd-resolved systemd-networkd NetworkManager dhcpcd 2>/dev/null || true; \
	systemctl disable systemd-resolved systemd-networkd NetworkManager dhcpcd 2>/dev/null || true; \
	if [ -f /etc/dhcpcd.conf ] && ! grep -q "^nohook resolv.conf" /etc/dhcpcd.conf; then echo "nohook resolv.conf" >> /etc/dhcpcd.conf; fi; \
	chattr -i /etc/resolv.conf 2>/dev/null || true; \
	[ -L /etc/resolv.conf ] && rm -f /etc/resolv.conf || true; \
	{ \
		echo "search $${DOMAIN:-lps.ufrj.br}"; \
		for ns in $${DNS_SERVERS:-146.164.147.2 8.8.8.8 8.8.8.4}; do \
			echo "nameserver $$ns"; \
		done; \
	} > /etc/resolv.conf; \
	chmod 0644 /etc/resolv.conf; \
	chattr +i /etc/resolv.conf 2>/dev/null || true; \
	echo "✅ Persistent /etc/resolv.conf configured and locked (chattr +i)."

list: ## List OpenVPN clients via vpn-user
	@$(LOAD_ENV); python3 $(TOOLS_SRC_DIR)/vpn-user list -c "$${COMPOSE_FILE:-$(COMPOSE_FILE)}"

dump-json: ## Dump OpenVPN client inventory as JSON
	@$(LOAD_ENV); python3 $(TOOLS_SRC_DIR)/vpn-user dump-json -c "$${COMPOSE_FILE:-$(COMPOSE_FILE)}"

ldap-users: ## List auth-server LDAP users and their OpenVPN certificate status
	@$(LOAD_ENV); python3 $(TOOLS_SRC_DIR)/vpn-user ldap-users -c "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" $(ARGS)

sync-ldap: check-root ## Sync auth-server LDAP users and create VPNs with random passwords (pass ARGS="--dry-run")
	@$(LOAD_ENV); python3 $(TOOLS_SRC_DIR)/vpn-user sync-ldap -c "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" $(ARGS)

backup: check-root ## Backup OpenVPN PKI/config volume via vpn-backup
	@$(LOAD_ENV); python3 $(TOOLS_SRC_DIR)/vpn-backup dump
