# ==============================================================================
# LPS / UFRJ - Makefile for OpenVPN Server & REST API (Debian 13 Trixie)
# ==============================================================================
.DEFAULT_GOAL := help

SHELL := /bin/bash
CONFIG_ENV := config.env
SCRIPTS_DIR := scripts
COMPOSE_FILE ?= server/docker-compose.yaml
COMPOSE_CMD := $(shell docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")

# ANSI Color Codes
C_RESET  := \033[0m
C_RED    := \033[31m
C_BLUE   := \033[34m
C_PURPLE := \033[35m
C_CYAN   := \033[36m

# Export config.env safely before running Docker Compose
LOAD_ENV = set -a; [ -f $(CONFIG_ENV) ] && source $(CONFIG_ENV); set +a

.PHONY: help check-root install config tools up down restart status logs test

help: ## Display this help menu
	@echo "=============================================================================="
	@echo "🔐 LPS OpenVPN Server & REST API (Debian 13 Trixie)"
	@echo "=============================================================================="
	@echo "🚀 Setup:"
	@printf "  $(C_CYAN)%-14s$(C_RESET) %s\n" "install" "Full interactive setup (config, token.key, steps 1-5 & docker up)"
	@printf "  $(C_CYAN)%-14s$(C_RESET) %s\n" "config" "Configure/rotate config.env & ./token.key"
	@printf "  $(C_CYAN)%-14s$(C_RESET) %s\n" "tools" "Install/update vpn-user, vpn-backup & /etc/lps-openvpn/.env"
	@echo ""
	@echo "🐳 Docker Stack (server/):"
	@printf "  $(C_BLUE)%-14s$(C_RESET) %s\n" "up" "Build and start openvpn + openvpn-api containers"
	@printf "  $(C_BLUE)%-14s$(C_RESET) %s\n" "down" "Stop and remove containers"
	@printf "  $(C_BLUE)%-14s$(C_RESET) %s\n" "restart" "Restart containers"
	@printf "  $(C_BLUE)%-14s$(C_RESET) %s\n" "status" "Show container status"
	@printf "  $(C_BLUE)%-14s$(C_RESET) %s\n" "logs" "Follow container logs"
	@echo ""
	@echo "🧪 Tests:"
	@printf "  $(C_PURPLE)%-14s$(C_RESET) %s\n" "test" "Run pytest suite for server/ and api/"
	@echo "=============================================================================="

check-root:
	@if [ "$$(id -u)" -ne 0 ]; then \
		echo -e "$(C_RED)❌ Error: This target must be executed as root (or via sudo).$(C_RESET)"; \
		exit 1; \
	fi

install: check-root ## Full interactive installation (config + token.key + steps 1-5 + Docker up + health check)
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
			echo "⏭️  Skipping PKI init (ensure NFS volume is mounted or run 'sudo bash scripts/04_install_openvpn.sh' later)."; \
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
		echo "⚠️  openvpn-api did not answer /health within 15s (check: make logs)."; \
	fi; \
	echo "=============================================================================="; \
	echo "🎉 End-to-End OpenVPN + REST API Installation Complete!"; \
	echo "   • Swagger Docs : http://$${OPENVPN_API_BIND:-127.0.0.1}:$${OPENVPN_API_PORT:-8080}/docs"; \
	echo "   • API Key File : $$(pwd)/token.key (chmod 0600 — copy & remove after saving)"; \
	echo "   • Local CLI    : vpn-user health | vpn-user list | vpn-user create first.last"; \
	echo "=============================================================================="

config: ## Configure or rotate config.env & ./token.key
	@bash $(SCRIPTS_DIR)/00_configure_env.sh

tools: check-root ## Install/update vpn-user, vpn-backup & /etc/lps-openvpn/.env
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

test: ## Run pytest suite for server/ and api/
	@PYTHONPATH=server:api pytest -v server/tests api/tests
