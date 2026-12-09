# ==============================================================================
# LPS / UFRJ - Makefile for OpenVPN Server & REST API (Debian 13 Trixie)
# ==============================================================================
.DEFAULT_GOAL := help

SHELL := /bin/bash
CONFIG_ENV := config.env
SCRIPTS_DIR := scripts
TESTS_DIR := tests
COMPOSE_FILE ?= server/docker-compose.yaml
COMPOSE_CMD := $(shell docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")
TOOLS_SRC_DIR := api/bin

# ANSI Color Codes
C_RESET  := \033[0m
C_RED    := \033[31m
C_GREEN  := \033[32m
C_YELLOW := \033[33m
C_BLUE   := \033[34m
C_PURPLE := \033[35m
C_CYAN   := \033[36m

# Export config.env safely before running Compose / REST commands
LOAD_ENV = set -a; [ -f $(CONFIG_ENV) ] && source $(CONFIG_ENV); set +a

.PHONY: help check-root configure-env install network base docker init-openvpn setup-tools resolv motd reboot \
        up down restart status logs api-keygen server-build server-up server-down server-logs api-build api-up api-down api-logs \
        health list dump-json backup test-api test-all test-step test-shell

help: ## Display this help menu
	@echo "=============================================================================="
	@echo "🔐 LPS OpenVPN Server & FastAPI REST Sidecar (Debian 13 Trixie)"
	@echo "=============================================================================="
	@echo "🚀 Installation (Debian 13 — configured via $(CONFIG_ENV)):"
	@printf "  $(C_CYAN)%-20s$(C_RESET) %s\n" "install" "Full end-to-end interactive setup (config, token.key, steps 1-5 & docker up)"
	@printf "  $(C_CYAN)%-20s$(C_RESET) %s\n" "configure-env" "Interactive assistant for config.env & API key (writes ./token.key)"
	@printf "  $(C_GREEN)%-20s$(C_RESET) %s\n" "network" "[Step 1] Static IP, hostname & persistent DNS (chattr +i)"
	@printf "  $(C_GREEN)%-20s$(C_RESET) %s\n" "base" "[Step 2] Locales, NTP, resilient NFS, UFW & MOTD"
	@printf "  $(C_GREEN)%-20s$(C_RESET) %s\n" "docker" "[Step 3] Docker CE + Docker Compose v2 plugin"
	@printf "  $(C_GREEN)%-20s$(C_RESET) %s\n" "init-openvpn" "[Step 4] First-time PKI init ONLY (aborts if PKI exists)"
	@printf "  $(C_CYAN)%-20s$(C_RESET) %s\n" "setup-tools" "[Step 5] Deploy REST CLI tools & /etc/lps-openvpn/.env"
	@printf "  $(C_CYAN)%-20s$(C_RESET) %s\n" "reboot" "Reboot machine to apply updates"
	@echo ""
	@echo "🐳 Docker Stack (OpenVPN + FastAPI REST Sidecar):"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "up" "Build/start openvpn + openvpn-api containers"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "down" "Stop and remove openvpn + openvpn-api containers"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "restart" "Restart openvpn + openvpn-api containers"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "status" "Show running OpenVPN & REST API containers"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "logs" "Follow logs for openvpn & openvpn-api"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "api-keygen" "Generate a cryptographically random OPENVPN_API_KEY"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "server-build" "Build server/ openvpn-api Docker image (alias: api-build)"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "server-up" "Build/start only the openvpn-api container (alias: api-up)"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "server-down" "Stop only the openvpn-api container (alias: api-down)"
	@printf "  $(C_BLUE)%-20s$(C_RESET) %s\n" "server-logs" "Follow logs of openvpn-api (alias: api-logs)"
	@echo ""
	@echo "🛠️  Management Shortcuts (CLI -> REST -> OpenVPN):"
	@printf "  $(C_YELLOW)%-20s$(C_RESET) %s\n" "health" "Check REST API & PKI health via vpn-user"
	@printf "  $(C_YELLOW)%-20s$(C_RESET) %s\n" "list" "List OpenVPN clients via REST API"
	@printf "  $(C_YELLOW)%-20s$(C_RESET) %s\n" "dump-json" "Export OpenVPN client inventory as JSON via REST"
	@printf "  $(C_YELLOW)%-20s$(C_RESET) %s\n" "backup" "Trigger PKI backup archive via REST API"
	@printf "  $(C_YELLOW)%-20s$(C_RESET) %s\n" "resolv" "Write persistent static /etc/resolv.conf from $(CONFIG_ENV)"
	@printf "  $(C_YELLOW)%-20s$(C_RESET) %s\n" "motd" "Update MOTD banner (/etc/update-motd.d/00-main-message)"
	@echo ""
	@echo "🧪 Validation & Tests:"
	@printf "  $(C_PURPLE)%-20s$(C_RESET) %s\n" "test-api" "Run pytest suite for server/ FastAPI & api/ SDK/CLI"
	@printf "  $(C_PURPLE)%-20s$(C_RESET) %s\n" "test-all" "Validate Debian 13 install scripts in Docker"
	@printf "  $(C_PURPLE)%-20s$(C_RESET) %s\n" "test-step" "Validate single Debian 13 step (e.g. make test-step STEP=02)"
	@printf "  $(C_PURPLE)%-20s$(C_RESET) %s\n" "test-shell" "Open interactive Debian 13 test shell in Docker"
	@echo "=============================================================================="

check-root:
	@if [ "$$(id -u)" -ne 0 ]; then \
		echo -e "$(C_RED)❌ Error: This target must be executed as root (or via sudo).$(C_RESET)"; \
		exit 1; \
	fi

configure-env: ## Interactive configuration assistant (updates config.env & writes ./token.key)
	@bash $(SCRIPTS_DIR)/00_configure_env.sh

install: check-root ## End-to-end interactive installation (config + token.key + steps 1-5 + Docker up + health check)
	@echo "🚀 Starting End-to-End OpenVPN Server & REST API Setup (Debian 13 Trixie)..."
	@bash $(SCRIPTS_DIR)/00_configure_env.sh
	@echo ""
	@read -r -p "[?] Proceed with full installation and start Docker containers? [Y/n]: " go; \
	if [[ "$${go:-Y}" =~ ^[nN]([oO])?$$ ]]; then \
		echo "Aborted by user. Your configuration remains saved in $(CONFIG_ENV) and token.key."; \
		exit 0; \
	fi
	@AUTO_REBOOT=false bash $(SCRIPTS_DIR)/01_setup_network.sh
	@AUTO_REBOOT=false bash $(SCRIPTS_DIR)/02_install_base.sh
	@AUTO_REBOOT=false bash $(SCRIPTS_DIR)/03_install_docker.sh
	@$(LOAD_ENV); \
	VOL_DIR="$${OPENVPN_VOLUME_DIR:-/mnt/market_place/volumes/openvpn}"; \
	if [ -f "$${VOL_DIR}/pki/ca.crt" ]; then \
		echo "✅ Existing OpenVPN PKI detected at $${VOL_DIR}/pki — preserved intact!"; \
	else \
		echo "⚠️  No existing OpenVPN PKI found at $${VOL_DIR}/pki/ca.crt."; \
		read -r -p "[?] Initialize a brand-new PKI now (scripts/04_install_openvpn.sh)? [y/N]: " init_pki; \
		if [[ "$${init_pki:-N}" =~ ^[yY]([eE][sS])?$$ ]]; then \
			bash $(SCRIPTS_DIR)/04_install_openvpn.sh; \
		else \
			echo "⏭️  Skipping PKI init (ensure NFS volume is mounted or run 'sudo make init-openvpn' later)."; \
		fi; \
	fi
	@bash $(SCRIPTS_DIR)/05_setup_tools.sh
	@$(LOAD_ENV); \
	COMPOSE_BIN=$$(docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose"); \
	CF="$${COMPOSE_FILE:-$(COMPOSE_FILE)}"; \
	echo "🐳 Building and starting OpenVPN + REST API containers..."; \
	$$COMPOSE_BIN -f "$$CF" up -d --build; \
	echo "🩺 Waiting for openvpn-api health check (http://127.0.0.1:$${OPENVPN_API_PORT:-8080}/health)..."; \
	READY=0; \
	for i in $$(seq 1 15); do \
		if curl -fsS "http://127.0.0.1:$${OPENVPN_API_PORT:-8080}/health" >/dev/null 2>&1; then \
			READY=1; break; \
		fi; \
		sleep 1; \
	done; \
	echo ""; \
	$$COMPOSE_BIN -f "$$CF" ps; \
	echo ""; \
	if [ "$$READY" -eq 1 ]; then \
		/usr/local/sbin/vpn-user health || true; \
	else \
		echo "⚠️  openvpn-api did not answer /health within 15s (check: make api-logs)."; \
	fi; \
	echo "=============================================================================="; \
	echo "🎉 End-to-End OpenVPN + REST API Installation Complete!"; \
	echo "   • Swagger Docs : http://$${OPENVPN_API_BIND:-127.0.0.1}:$${OPENVPN_API_PORT:-8080}/docs"; \
	echo "   • API Key File : $$(pwd)/token.key (chmod 0600 — copy & remove after saving)"; \
	echo "   • Local CLI    : vpn-user health | vpn-user list | vpn-user create first.last"; \
	echo "=============================================================================="

network: check-root ## [Step 1] Static network, hostname & persistent DNS
	@bash $(SCRIPTS_DIR)/01_setup_network.sh

base: check-root ## [Step 2] Base utilities, locales, NTP, NFS, UFW & MOTD
	@bash $(SCRIPTS_DIR)/02_install_base.sh

docker: check-root ## [Step 3] Install Docker CE & Docker Compose v2
	@bash $(SCRIPTS_DIR)/03_install_docker.sh

init-openvpn: check-root ## [Step 4] First-time OpenVPN PKI init ONLY
	@bash $(SCRIPTS_DIR)/04_install_openvpn.sh

setup-tools: check-root ## [Step 5] Deploy REST CLI tools & /etc/lps-openvpn/.env
	@bash $(SCRIPTS_DIR)/05_setup_tools.sh

up: ## Build & start openvpn + openvpn-api stack
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" up -d --build

down: ## Stop & remove openvpn + openvpn-api stack
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" down

restart: ## Restart openvpn + openvpn-api stack
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" restart

status: ## Show container status
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" ps

logs: ## Follow logs for openvpn & openvpn-api
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" logs -f

api-keygen: ## Generate a secure 64-char hex OPENVPN_API_KEY
	@KEY=$$(openssl rand -hex 32 2>/dev/null || python3 -c "import secrets; print(secrets.token_hex(32))"); \
	echo "Generated OPENVPN_API_KEY:"; \
	echo "  OPENVPN_API_KEY=\"$${KEY}\""; \
	echo "Add it to $(CONFIG_ENV) and run: sudo make setup-tools && make api-up"

server-build api-build: ## Build server/ openvpn-api Docker image
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" build openvpn-api

server-up api-up: ## Start openvpn-api container
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" up -d --build openvpn-api

server-down api-down: ## Stop openvpn-api container
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" stop openvpn-api

server-logs api-logs: ## Follow openvpn-api logs
	@$(LOAD_ENV); $(COMPOSE_CMD) -f "$${COMPOSE_FILE:-$(COMPOSE_FILE)}" logs -f openvpn-api

resolv: check-root ## Write persistent static /etc/resolv.conf from config.env
	@$(LOAD_ENV); \
	systemctl stop systemd-resolved systemd-networkd NetworkManager dhcpcd 2>/dev/null || true; \
	systemctl disable systemd-resolved systemd-networkd NetworkManager dhcpcd 2>/dev/null || true; \
	if [ -f /etc/dhcpcd.conf ] && ! grep -q "^nohook resolv.conf" /etc/dhcpcd.conf; then echo "nohook resolv.conf" >> /etc/dhcpcd.conf; fi; \
	chattr -i /etc/resolv.conf 2>/dev/null || true; \
	[ -L /etc/resolv.conf ] && rm -f /etc/resolv.conf || true; \
	{ \
		echo "search $${DOMAIN:-lps.ufrj.br}"; \
		for ns in $${DNS_SERVERS:-146.164.147.2 8.8.8.8 1.1.1.1}; do \
			echo "nameserver $$ns"; \
		done; \
	} > /etc/resolv.conf; \
	chmod 0644 /etc/resolv.conf; \
	chattr +i /etc/resolv.conf 2>/dev/null || true; \
	echo "✅ Persistent /etc/resolv.conf configured and locked (chattr +i)."

motd: check-root ## Update MOTD welcome banner
	@mkdir -p /etc/update-motd.d
	@cp files/00-main-message /etc/update-motd.d/00-main-message
	@chmod 0755 /etc/update-motd.d/00-main-message
	@echo "✅ MOTD updated."

reboot: check-root ## Reboot machine
	@echo "🔄 Rebooting server..."
	@reboot

health: ## Check REST API & PKI health
	@$(LOAD_ENV); python3 $(TOOLS_SRC_DIR)/vpn-user health

list: ## List OpenVPN clients via REST API
	@$(LOAD_ENV); python3 $(TOOLS_SRC_DIR)/vpn-user list

dump-json: ## Export OpenVPN clients as JSON via REST API
	@$(LOAD_ENV); python3 $(TOOLS_SRC_DIR)/vpn-user list --json

backup: ## Trigger PKI backup archive via REST API
	@$(LOAD_ENV); python3 $(TOOLS_SRC_DIR)/vpn-backup dump

test-api: ## Run pytest suite for server/ FastAPI and api/ SDK/CLI
	@PYTHONPATH=server:api pytest -v server/tests api/tests

test-all: ## Run Debian 13 Docker script validation
	@bash $(TESTS_DIR)/test_in_docker.sh all

test-step: ## Validate a single Debian 13 step in Docker
	@bash $(TESTS_DIR)/test_in_docker.sh $(or $(STEP),all)

test-shell: ## Launch interactive Debian 13 test shell
	@bash $(TESTS_DIR)/test_in_docker.sh shell
