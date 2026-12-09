# OpenVPN Docker Server & FastAPI Management Sidecar (`server/`)

Self-contained Docker stack running the **LPS / UFRJ OpenVPN server** (`kylemanna/openvpn`) together with its **FastAPI + Pydantic v2 REST management sidecar** (`openvpn-api`).

---

## Architecture

| Service | Image / Build | Ports | Mounted Volumes |
| :--- | :--- | :--- | :--- |
| **`openvpn`** | `kylemanna/openvpn` | `${OPENVPN_PORT:-3000}:1194/udp` | `${OPENVPN_VOLUME_DIR}:/etc/openvpn` |
| **`openvpn-api`** | Multi-stage (`kylemanna/openvpn` + `python:3.12-slim`) | `${OPENVPN_API_BIND:-127.0.0.1}:${OPENVPN_API_PORT:-8080}:8080` | `${OPENVPN_VOLUME_DIR}:/etc/openvpn`, `${OPENVPN_BACKUP_DIR}:/backups` |

### Key Design Choices
- **Fast binary-wheel Docker build (`Dockerfile`):** Copies `/usr/share/easy-rsa` and `/usr/local/bin/ovpn_*` from `kylemanna/openvpn` into `python:3.12-slim` (Debian glibc) and installs pinned dependencies with `--only-binary=:all:` (no Rust/C compilation).
- **PKI Concurrency Lock:** All write operations (`create`, `recreate`, `batch`, `revoke`, `backup`) serialize through an exclusive `threading.Lock` + `fcntl.flock` lock on `/etc/openvpn/.api.lock`.
- **Random-Password-Only Policy:** Client creation enforces lowercase `first.lastname` usernames (`^[a-z][a-z0-9_-]*\.[a-z][a-z0-9_-]*$`) and always generates a cryptographically secure random password.
- **CA Passphrase Guard & Orphan Cleanup:** If `pki/private/ca.key` is encrypted and `OPENVPN_CA_PASS` (or `X-CA-Passphrase`) is missing/wrong, the API returns `400 INVALID_CA_PASSPHRASE` and cleans up any orphaned `.req`/`.key` files left behind by a failed signing step.
- **GNU `date` Compatibility:** Includes a native Python `pki/index.txt` parser fallback when `ovpn_listclients` encounters GNU `date` (instead of BusyBox `date -D`).

---

## Directory Layout

```text
server/
├── docker-compose.yaml   # Full stack: openvpn + openvpn-api
├── Dockerfile            # Multi-stage build for openvpn-api
├── requirements.txt      # Pinned FastAPI / Uvicorn / Pydantic dependencies
├── app/
│   ├── config.py         # Environment settings loader
│   ├── main.py           # FastAPI application, OpenAPI docs & routes
│   ├── schemas.py        # Pydantic v2 request/response models
│   ├── security.py       # Fail-closed X-API-Key / Bearer auth + X-CA-Passphrase
│   └── service.py        # EasyRSA / ovpn_* execution, PKI lock & backup logic
└── tests/
    └── test_server.py    # FastAPI & service unit tests (no Docker required)
```

---

## Configuration (Environment Variables)

Loaded automatically from `../config.env` when using the repository `Makefile`:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `OPENVPN_PORT` | `3000` | Public UDP port mapped to container `1194/udp` |
| `OPENVPN_VOLUME_DIR` | `/mnt/market_place/volumes/openvpn` | Persistent EasyRSA PKI & OpenVPN config volume |
| `OPENVPN_BACKUP_DIR` | `/mnt/market_place/backups/openvpn` | Destination directory for `.tar.gz` PKI backups |
| `OPENVPN_API_BIND` | `127.0.0.1` | Host bind IP (`127.0.0.1` for local/SSH tunnel, `0.0.0.0` for LAN) |
| `OPENVPN_API_PORT` | `8080` | Host TCP port for the REST API |
| `OPENVPN_API_KEY` | *(required)* | Shared secret for `X-API-Key` / `Authorization: Bearer` (fail-closed if empty) |
| `OPENVPN_CA_PASS` | *(optional)* | EasyRSA CA passphrase for signing/revoking (can also be sent per request via `X-CA-Passphrase`) |
| `OPENVPN_API_DOCS` | `true` | Enable `/docs`, `/redoc`, and `/openapi.json` |

---

## Running the Stack

From the repository root (recommended — loads `config.env` automatically):

```bash
# Build and start openvpn + openvpn-api (Compose only recreates changed containers)
make up

# View status and logs
make status
make logs

# Restart or stop the stack
make restart
make down
```

Or directly inside `server/` (with env vars exported):

```bash
set -a && source ../config.env && set +a
docker compose up -d --build
```

---

## Accessing Swagger UI (`/docs`)

Because `OPENVPN_API_BIND` defaults to `127.0.0.1` and UFW blocks external access to port `8080`, open `/docs` safely via SSH tunnel from your workstation:

```bash
ssh -L 8080:127.0.0.1:8080 cluster@146.164.147.6
# Or through a bastion host:
ssh -J <user>@<bastion> -L 8080:127.0.0.1:8080 cluster@146.164.147.6
```

Then open:
- **Swagger UI:** `http://127.0.0.1:8080/docs`
- **ReDoc:** `http://127.0.0.1:8080/redoc`

Click **Authorize** and paste the token from `../token.key` into **`APIKeyHeader` (`X-API-Key`)**.

---

## REST Endpoints

| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Public | PKI readiness, CRL presence, and certificate status counts |
| `GET` | `/clients` | API Key | List certificates (`?status=VALID\|REVOKED\|EXPIRED&search=...`) |
| `GET` | `/clients/{username}` | API Key | Effective status and certificate history for one user |
| `POST` | `/clients` | API Key | Create `first.lastname` client with random password (`password` + `ovpn_content`) |
| `GET` | `/clients/{username}/ovpn` | API Key | Download `<username>.ovpn` (`application/x-openvpn-profile`) |
| `POST` | `/clients/{username}/recreate` | API Key | Revoke old `VALID` cert and issue a new `.ovpn` + fresh random password |
| `POST` | `/clients/batch` | API Key | Provision up to 200 clients sequentially under one PKI lock |
| `DELETE` | `/clients/{username}` | API Key | Revoke certificate and regenerate `crl.pem` (`?remove=true`) |
| `POST` | `/backups` | API Key | Create a timestamped `.tar.gz` PKI backup with SHA256 metadata |
| `GET` | `/backups` | API Key | List available backup archives |

---

## Running Server Tests

From the repository root:

```bash
PYTHONPATH=server pytest -v server/tests
```
