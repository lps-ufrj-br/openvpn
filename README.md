# LPS / UFRJ — OpenVPN Server & FastAPI Management Sidecar

Dockerized OpenVPN gateway (`kylemanna/openvpn`) paired with a **FastAPI + Pydantic v2 REST API sidecar** (`openvpn-api`) and **Typer + Rich REST CLI tools**, targeting **Debian GNU/Linux 13 (Trixie)**.

## Architecture Overview

| Component | Details |
| :--- | :--- |
| **Target OS** | Debian GNU/Linux 13 (Trixie) |
| **Server IP** | `146.164.147.6` (`vpn-server.lps.ufrj.br`) |
| **OpenVPN Endpoint** | `3000/udp` → container `1194/udp` (`kylemanna/openvpn`) |
| **REST API Sidecar** | `openvpn-api` (`FROM kylemanna/openvpn` + FastAPI + Pydantic v2 + Uvicorn, default `127.0.0.1:8080`) |
| **OpenAPI Docs** | Swagger UI at `/docs`, ReDoc at `/redoc`, OpenAPI schema at `/openapi.json` |
| **Persistent Volume (NFS)** | `/mnt/market_place/volumes/openvpn` → `/etc/openvpn` |
| **Backup Directory (NFS)** | `/mnt/market_place/backups/openvpn` → `/backups` |
| **CLI Tools (Mode 1 — Local)** | `/usr/local/sbin/vpn-user`, `/usr/local/sbin/vpn-backup` (CLI → REST → OpenVPN) |
| **Portable SDK (Mode 2 — External)** | `client/` (`openvpn_client` + `ovpn-cli`, installable in `datacenter` or external apps) |

### Two Operating Modes (Both Through REST)
1. **Mode 1 — Local CLI on `vpn-server`**: `/usr/local/sbin/vpn-user` automatically reads `/etc/lps-openvpn/.env` (`http://127.0.0.1:8080` + `OPENVPN_API_KEY`) and talks to `openvpn-api` via REST.
2. **Mode 2 — External REST Access**: `datacenter` (`OpenVPNClient`), web portals, Python scripts, or `curl` call `https://vpn-api.lps.ufrj.br` (via Nginx Proxy Manager) or `http://146.164.147.6:8080` on the internal LAN with `X-API-Key`.

---

## Repository Structure

```text
openvpn/
├── config.env                    # Centralized network, NFS, OpenVPN, REST API & LDAP settings
├── Makefile                      # Debian 13 setup, Docker Compose v2 stack, API & test targets
├── scripts/
│   ├── 01_setup_network.sh       # Static IP (iproute2), hostname & persistent DNS (chattr +i)
│   ├── 02_install_base.sh        # UTF-8 locales, SSH AcceptEnv fix, NTP, resilient NFS, UFW & MOTD
│   ├── 03_install_docker.sh      # Docker CE + Docker Compose v2 plugin + log rotation
│   ├── 04_install_openvpn.sh     # First-time PKI init ONLY (guards against overwriting existing PKI)
│   └── 05_setup_tools.sh         # Installs Debian python3-* packages + deploys REST tools & .env
├── files/
│   ├── 00-main-message           # MOTD login banner
│   ├── docker-compose.yaml       # Compose v2 stack: `openvpn` + `openvpn-api`
│   └── tools/
│       ├── vpn-user              # Local/Remote REST CLI (Typer + Rich + Pydantic)
│       └── vpn-backup            # Backup via REST (or --local) + local disaster-recovery restore
├── api/                          # FastAPI + Pydantic v2 REST sidecar (`FROM kylemanna/openvpn`)
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app/                      # config.py, schemas.py, security.py, service.py, main.py
│   └── tests/test_api.py
├── client/                       # Portable Python SDK (`openvpn_client`) + `ovpn-cli`
│   ├── pyproject.toml
│   ├── openvpn_client/           # models.py, client.py, cli.py
│   └── tests/test_client.py
└── tests/
    └── test_in_docker.sh         # Debian 13 (Trixie) Docker validation runner
```

---

## Installation (Debian 13 Trixie)

Run the interactive end-to-end installer (prompts for hostname/IP, NFS volume path, REST API port, auto-generates `OPENVPN_API_KEY` if missing, saves `./token.key` with `chmod 0600`, provisions Steps 1–5, checks existing PKI, builds and starts both containers, and runs `/health`):

```bash
sudo make install
```

Or configure / rotate `config.env` + `./token.key` at any time without reinstalling packages:

```bash
make configure-env
sudo make setup-tools && make api-up
```

---

## REST API Usage (`openvpn-api`)

Interactive Swagger UI is available at `http://127.0.0.1:8080/docs` (use the **Authorize** button with `X-API-Key`).

### Password Policy (Random-Password Only)
`POST /clients`, `POST /clients/{username}/recreate`, and `POST /clients/batch` enforce lowercase **`first.lastname`** usernames and **always generate a cryptographically secure random password** (no manual passwords, no `nopass`), returning both `password` and `ovpn_content` in the same response.

### Core Endpoints

| Method | Route | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Public readiness check (PKI, CRL, client counts) |
| `GET` | `/clients` | List certificates (`?status=VALID\|REVOKED\|EXPIRED&search=...`) |
| `GET` | `/clients/{username}` | Effective status and certificate history for one client |
| `POST` | `/clients` | Create `first.lastname` client with random password; returns `password` + `ovpn_content` |
| `GET` | `/clients/{username}/ovpn` | Download `<username>.ovpn` directly (`application/x-openvpn-profile`) |
| `POST` | `/clients/{username}/recreate` | Revoke old `VALID` cert and generate a fresh `.ovpn` + new random password |
| `POST` | `/clients/batch` | Provision up to 200 users under one exclusive PKI lock |
| `DELETE` | `/clients/{username}` | Revoke certificate and update `crl.pem` (`?remove=true`) |
| `POST` / `GET` | `/backups` | Trigger or list `.tar.gz` PKI backups with SHA256 |

### Example: Create VPN by `first.lastname` via `curl`
```bash
RESP=$(curl -fsS -X POST "http://127.0.0.1:8080/clients" \
  -H "X-API-Key: ${OPENVPN_API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{"username": "maria.silva"}')

echo "$RESP" | jq -r '.ovpn_content' > maria.silva.ovpn
chmod 600 maria.silva.ovpn
echo "Random VPN Password: $(echo "$RESP" | jq -r '.password')"
```

---

## Mode 1: Local CLI (`vpn-user` & `vpn-backup`)

After `sudo make setup-tools`, `vpn-user` automatically connects to `http://127.0.0.1:8080` using `/etc/lps-openvpn/.env`:

```bash
# Check API & PKI health
vpn-user health

# List clients (Rich table, JSON, or CSV)
vpn-user list
vpn-user list --status VALID --csv -o valid_clients.csv
vpn-user show maria.silva

# Create a client (first.lastname) -> saves ./ovpn-out/maria.silva.ovpn (chmod 600) + prints random password
vpn-user create maria.silva -d ./ovpn-out

# Recreate VPN when a user forgets their password (revokes old cert + new random password + new .ovpn)
vpn-user recreate maria.silva -d ./ovpn-out

# Download existing .ovpn
vpn-user get maria.silva -o /tmp/maria.silva.ovpn

# Batch creation & LDAP sync
vpn-user create-batch maria.silva carlos.souza -d ./ovpn-batch
vpn-user sync-ldap --dry-run
vpn-user sync-ldap --group lps -d ./ovpn-sync

# Revoke certificate
vpn-user revoke maria.silva --remove

# Backup via REST (and local disaster-recovery restore)
vpn-backup dump
vpn-backup list
sudo vpn-backup restore /mnt/market_place/backups/openvpn/openvpn-backup-20261204_150000.tar.gz
```

---

## Mode 2: Portable Python SDK (`openvpn_client`) for `datacenter`

Install into `datacenter` (or any Python environment):

```bash
pip install -e ../openvpn/client
# or directly from GitHub:
pip install "openvpn-client @ git+https://github.com/lps-ufrj-br/openvpn.git#subdirectory=client"
```

```python
from pathlib import Path
from openvpn_client import OpenVPNClient

with OpenVPNClient(
    base_url="https://vpn-api.lps.ufrj.br",
    api_key="your-api-key",
) as vpn:
    created = vpn.create_client("maria.silva", save_to=Path("./maria.silva.ovpn"))
    print("Password:", created.password)

    # Rotate when user forgets password
    rotated = vpn.recreate_client("maria.silva", save_to=Path("./maria.silva.ovpn"))
    print("New password:", rotated.password, "| Old revoked:", rotated.previous_revoked)
```

---

## Running Tests

```bash
# FastAPI + Pydantic + SDK + CLI unit tests
make test-api

# Debian 13 script validation in Docker
make test-all
```
