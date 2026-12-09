# OpenVPN Python SDK & REST CLIs (`api/`)

Installable Python client library (`openvpn_api`) and Typer/Rich CLIs (`vpn-user` and `vpn-backup`) for interacting with the OpenVPN REST server ([`../server`](../server/README.md)) both **locally on `vpn-server`** and **remotely from external machines** (e.g., `datacenter`, scripts, or CI/CD).

---

## Directory Layout

```text
api/
├── pyproject.toml           # Installable Python package (`openvpn-api`)
├── openvpn_api/
│   ├── __init__.py          # Public exports: OpenVPNClient, OpenVPNAPIError, models
│   ├── client.py            # Typed httpx REST client + env file loader
│   ├── models.py            # Pydantic v2 response models
│   ├── cli.py               # `vpn-user` Typer/Rich CLI
│   └── backup_cli.py        # `vpn-backup` Typer/Rich CLI (REST + local restore)
├── bin/
│   ├── vpn-user             # Executable wrapper deployed to /usr/local/sbin/vpn-user
│   └── vpn-backup           # Executable wrapper deployed to /usr/local/sbin/vpn-backup
└── tests/
    └── test_api_client.py   # MockTransport unit tests for SDK + CLI
```

---

## Installation

### Mode 1 — On `vpn-server` (Debian 13 APT, no `pip` required)

From the repository root on `vpn-server`:

```bash
sudo make setup-tools
```

This installs Debian's `python3-{typer,rich,pydantic,httpx,ldap3}` packages, deploys `openvpn_api` to `/usr/local/lib/lps-openvpn/openvpn_api`, installs `/usr/local/sbin/vpn-user` and `/usr/local/sbin/vpn-backup`, and saves connection defaults to `/etc/lps-openvpn/.env` (`chmod 0600`).

### Mode 2 — External Workstation / `datacenter` (`pip`)

```bash
# Local editable install
pip install -e ./api

# Or directly from Git
pip install "openvpn-api @ git+https://github.com/lps-ufrj-br/openvpn.git#subdirectory=api"
```

Installing via `pip` provides both the `openvpn_api` Python module and the `vpn-user` / `vpn-backup` console commands.

---

## Configuration (Environment Variables)

Both the Python SDK (`OpenVPNClient.from_env()`) and CLIs automatically load defaults from `/etc/lps-openvpn/.env` or `./config.env`, overridable by environment variables or CLI flags:

| Variable | CLI Flag | Default | Description |
| :--- | :--- | :--- | :--- |
| `OPENVPN_API_URL` | `--url` | `http://127.0.0.1:8080` | Base URL of the `openvpn-api` server |
| `OPENVPN_API_KEY` | `--api-key` | `""` | API key sent in `X-API-Key` |
| `OPENVPN_CA_PASS` | `--ca-password` | *(optional)* | Optional CA passphrase sent in `X-CA-Passphrase` |

---

## CLI Usage

### `vpn-user` (Client Lifecycle)

```bash
# Health check
vpn-user health

# List clients (Rich table, JSON, or CSV)
vpn-user list
vpn-user list --status VALID --csv -o valid_clients.csv
vpn-user show maria.silva

# Create a new client (lowercase first.lastname, random password)
vpn-user create maria.silva -d ./ovpn-out

# Pass CA passphrase per command (if not saved on the server)
vpn-user create maria.silva -d ./ovpn-out --ca-password "YOUR_CA_PASS"

# Recreate / reset password (revokes old VALID cert + issues new .ovpn & random password)
vpn-user recreate maria.silva -d ./ovpn-out

# Download an existing .ovpn profile
vpn-user get maria.silva -o /tmp/maria.silva.ovpn

# Batch creation & LDAP synchronization
vpn-user create-batch maria.silva carlos.souza -d ./ovpn-batch
vpn-user sync-ldap --dry-run
vpn-user sync-ldap --group lps -d ./ovpn-sync

# Revoke a certificate
vpn-user revoke maria.silva --remove

# Target a remote server explicitly (Mode 2)
vpn-user --url http://146.164.147.6:8080 --api-key "$OPENVPN_API_KEY" list
```

### `vpn-backup` (Backup & Disaster-Recovery Restore)

```bash
# Trigger a PKI backup via REST API
vpn-backup dump

# List existing backups via REST API
vpn-backup list

# Local filesystem fallback (if REST API is down)
vpn-backup dump --local
vpn-backup list --local

# Local disaster-recovery restore (verifies SHA256, stops containers, restores, restarts)
sudo vpn-backup restore /mnt/market_place/backups/openvpn/openvpn-backup-20261204_150000.tar.gz
```

---

## Python SDK Usage (`openvpn_api`)

```python
from pathlib import Path
from openvpn_api import OpenVPNAPIError, OpenVPNClient

with OpenVPNClient(
    base_url="http://146.164.147.6:8080",
    api_key="your-api-key",
    # ca_passphrase="optional-ca-passphrase",
) as vpn:
    # Check server health
    health = vpn.health()
    print(health.status, health.clients_total)

    # Create a VPN profile for first.lastname (saves .ovpn with chmod 0600)
    created = vpn.create_client("maria.silva", save_to=Path("./maria.silva.ovpn"))
    print("Username:", created.username)
    print("Random Password:", created.password)

    # Rotate credentials if the user forgot their password
    rotated = vpn.recreate_client("maria.silva", save_to=Path("./maria.silva.ovpn"))
    print("New Password:", rotated.password, "| Previous revoked:", rotated.previous_revoked)

    # List valid clients
    clients = vpn.list_clients(status="VALID")
    for c in clients.clients:
        print(c.name, c.status, c.end)

    # Revoke access
    vpn.revoke_client("maria.silva", remove=True)
```

Or initialize directly from environment variables / `/etc/lps-openvpn/.env`:

```python
from openvpn_api import OpenVPNClient

with OpenVPNClient.from_env() as vpn:
    print(vpn.list_clients().total)
```

---

## Running SDK & CLI Tests

From the repository root:

```bash
PYTHONPATH=api pytest -v api/tests
```
