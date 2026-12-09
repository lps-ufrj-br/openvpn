# LPS / UFRJ — OpenVPN Server & REST API

Dockerized OpenVPN gateway (`kylemanna/openvpn`) paired with a **FastAPI + Pydantic v2 REST management server** ([`server/`](server/README.md)) and a **Python SDK + Typer/Rich CLI** ([`api/`](api/README.md)), targeting **Debian GNU/Linux 13 (Trixie)**.

## Architecture Overview

| Component | Location | Details |
| :--- | :--- | :--- |
| **Target OS** | `scripts/` | Debian GNU/Linux 13 (Trixie) on `146.164.147.6` (`vpn-server.lps.ufrj.br`) |
| **Docker Server Stack** | [`server/`](server/README.md) | `openvpn` (`3000/udp` → `1194/udp`) + `openvpn-api` (FastAPI + Pydantic v2, default `127.0.0.1:8080`) |
| **Python SDK & CLIs** | [`api/`](api/README.md) | Installable `openvpn_api` package (`OpenVPNClient`) + `vpn-user` & `vpn-backup` CLIs |
| **OpenAPI Docs** | `/docs`, `/redoc` | Interactive Swagger UI & ReDoc served by `openvpn-api` |
| **Persistent Storage (NFS)** | `/mnt/market_place/...` | Volume `/mnt/market_place/volumes/openvpn`, Backups `/mnt/market_place/backups/openvpn` |

### Two Operating Modes (Both Through REST)
1. **Mode 1 — Local CLI on `vpn-server`**: `/usr/local/sbin/vpn-user` and `/usr/local/sbin/vpn-backup` read `/etc/lps-openvpn/.env` (`http://127.0.0.1:8080` + `OPENVPN_API_KEY`) and talk to `server/` over REST.
2. **Mode 2 — External Python SDK / CLI / REST**: `datacenter` (`from openvpn_api import OpenVPNClient`), remote CLIs (`pip install ./api`), or `curl` call the server over the internal LAN (`http://146.164.147.6:8080`) or HTTPS reverse proxy using `X-API-Key`.

---

## Repository Structure

```text
openvpn/
├── config.env                    # Centralized network, NFS, OpenVPN, REST API & LDAP settings
├── Makefile                      # Debian 13 setup, Docker stack (server/), tools (api/) & tests
├── server/                       # Docker stack: OpenVPN + FastAPI REST management server
│   ├── README.md                 # Full server, Docker & endpoint documentation
│   ├── docker-compose.yaml       # Compose v2 stack (`openvpn` + `openvpn-api`)
│   ├── Dockerfile                # Multi-stage (`kylemanna/openvpn` + `python:3.12-slim`)
│   ├── requirements.txt          # Pinned FastAPI / Uvicorn / Pydantic dependencies
│   ├── app/                      # config.py, schemas.py, security.py, service.py, main.py
│   └── tests/test_server.py      # FastAPI & service unit tests
├── api/                          # Python SDK (`openvpn_api`) + CLIs (`vpn-user`, `vpn-backup`)
│   ├── README.md                 # Full Python SDK & CLI reference
│   ├── pyproject.toml            # Installable via `pip install ./api`
│   ├── openvpn_api/              # __init__.py, client.py, models.py, cli.py, backup_cli.py
│   ├── bin/                      # Executable wrappers deployed to /usr/local/sbin
│   └── tests/test_api_client.py  # SDK & CLI unit tests
├── scripts/                      # Debian 13 host provisioning scripts (Steps 00..05)
│   ├── 00_configure_env.sh       # Interactive config.env & ./token.key (chmod 0600) assistant
│   ├── 01_setup_network.sh       # Static IP (iproute2), hostname & persistent DNS (chattr +i)
│   ├── 02_install_base.sh        # UTF-8 locales, SSH AcceptEnv fix, NTP, resilient NFS, UFW & MOTD
│   ├── 03_install_docker.sh      # Docker CE + Docker Compose v2 plugin + log rotation
│   ├── 04_install_openvpn.sh     # First-time PKI init ONLY (guards against overwriting existing PKI)
│   └── 05_setup_tools.sh         # Installs Debian APT deps + deploys api/openvpn_api & api/bin/*
├── files/
│   └── 00-main-message           # MOTD login banner
└── tests/
    └── test_in_docker.sh         # Debian 13 (Trixie) Docker validation runner
```

---

## Quick Start (Debian 13 Trixie)

Run the end-to-end interactive installer on `vpn-server` (configures `config.env`, generates `./token.key` with `chmod 0600`, provisions Steps 1–5, preserves existing PKI, starts `server/docker-compose.yaml`, and verifies `/health`):

```bash
sudo make install
```

Update configuration, tools, or containers later:

```bash
make config
sudo make tools && make up
```

---

## Common Commands

```bash
# Docker stack (server/)
make up               # Build & start openvpn + openvpn-api
make down             # Stop & remove containers
make restart          # Restart containers
make status           # Show container status
make logs             # Follow container logs

# Local CLI (api/)
vpn-user health
vpn-user list
vpn-user create maria.silva -d ./ovpn-out
vpn-user recreate maria.silva -d ./ovpn-out
vpn-user revoke maria.silva --remove
vpn-backup dump
```

For full endpoint, Swagger UI (`/docs`), and Docker documentation, see [**`server/README.md`**](server/README.md).
For full Python SDK (`from openvpn_api import OpenVPNClient`) and CLI documentation, see [**`api/README.md`**](api/README.md).

---

## Running Tests

```bash
# FastAPI server + Python SDK + Typer CLI unit tests
make test

# Debian 13 provisioning script validation in Docker
bash tests/test_in_docker.sh all
```
