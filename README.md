# LPS / UFRJ — OpenVPN Server

Dockerized OpenVPN server (`kylemanna/openvpn`) for secure remote access to the LPS / UFRJ laboratory network (`146.164.147.0/24` and `10.1.1.0/24`), targeting **Debian 11 (Bullseye)**.

## Architecture Overview

| Parameter | Value |
| :--- | :--- |
| **Target OS** | Debian GNU/Linux 11 (Bullseye) |
| **Server IP** | `146.164.147.6` |
| **Public Port** | `3000/udp` → container `1194/udp` |
| **Docker Image** | `kylemanna/openvpn` |
| **Persistent Volume (NFS)** | `/mnt/market_place/volumes/openvpn` → `/etc/openvpn` |
| **Backup Directory (NFS)** | `/mnt/market_place/backups/openvpn` |
| **CLI Tools** | `/usr/local/sbin/vpn-user`, `/usr/local/sbin/vpn-backup` (Typer + Rich + Pydantic) |

## Repository Structure

```text
openvpn/
├── config.env                    # Centralized environment variables (network, NFS, OpenVPN)
├── Makefile                      # Installation, Docker lifecycle, and CLI tool deployment
├── scripts/
│   ├── 01_setup_network.sh       # Static network, hostname, sudoers, and resolvconf setup (Debian 11)
│   ├── 02_install_base.sh        # Base packages, NFS /mnt/market_place mount, Docker CE
│   └── 03_install_openvpn.sh     # First-time OpenVPN config & PKI initialization
└── files/
    ├── docker-compose.yaml       # OpenVPN service definition (env-configurable)
    └── tools/
        ├── vpn-user              # Client lifecycle, batch creation, and JSON dumps
        └── vpn-backup            # Volume backup and restore with SHA256 verification
```

---

## Configuration (`config.env`)

All scripts, Docker Compose settings, and `Makefile` targets read defaults from [config.env](config.env). You can either edit `config.env` directly or override any variable on the command line:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `NODE_HOSTNAME` | `vpn-server` | Server hostname |
| `NODE_IP` | `146.164.147.6` | Static IPv4 address |
| `NETMASK` | `255.255.255.0` | Subnet mask |
| `GATEWAY` | `146.164.147.1` | Default gateway |
| `DNS_SERVERS` | `146.164.147.2 8.8.8.8 8.8.8.4` | Space-separated DNS servers |
| `DOMAIN` | `lps.ufrj.br` | DNS search domain |
| `NET_INTERFACE` | *(auto-detect)* | Explicit network interface name |
| `ADMIN_USER` | `cluster` | Local admin user (sudo + docker group) |
| `NFS_MARKETPLACE` | `10.1.1.202:/volume1/market_place` | NFS share for persistent volumes/backups |
| `NFS_MOUNT_POINT` | `/mnt/market_place` | Local NFS mount point |
| `OPENVPN_PUBLIC_HOST` | `${NODE_IP}` | Public IP or FQDN embedded in client `.ovpn` profiles |
| `OPENVPN_PROTO` | `udp` | Transport protocol (`udp` or `tcp`) |
| `OPENVPN_PORT` | `3000` | Host UDP port mapped to container `1194/udp` |
| `OPENVPN_VOLUME_DIR` | `/mnt/market_place/volumes/openvpn` | Persistent OpenVPN PKI/config directory |
| `OPENVPN_BACKUP_DIR` | `/mnt/market_place/backups/openvpn` | Default backup destination for `vpn-backup` |
| `LDAP_URI` | `ldap://auth-server.lps.ufrj.br` | Auth-server OpenLDAP URI for `sync-ldap` |
| `LDAP_BASE_DN` | `ou=People,dc=lps,dc=ufrj,dc=br` | LDAP People search base |
| `LDAP_GROUP_BASE_DN` | `ou=group,dc=lps,dc=ufrj,dc=br` | LDAP POSIX groups search base |
| `LDAP_USER_FILTER` | `(objectClass=posixAccount)` | LDAP filter used to discover users |
| `AUTO_REBOOT` | `true` | Auto-reboot at the end of scripts 01 & 02 (`false` during `make install`) |

Example override:

```bash
sudo NODE_IP=146.164.147.6 OPENVPN_PORT=3000 make install
```

---

## Installation & Service Management

View all available Make targets:

```bash
make help
```

### 1. Provisioning the Server (Debian 11)

```bash
# Full setup: runs scripts/01_setup_network.sh + scripts/02_install_base.sh (without intermediate reboot) + setup-tools
sudo make install
sudo reboot
```

Or run step-by-step (note: standalone `network` and `base` reboot automatically unless `AUTO_REBOOT=false` is set):

```bash
# Step 1: Configure static networking (reboots automatically)
sudo make network

# Step 2 (after reboot): Mount NFS and install Docker (reboots automatically)
sudo make base

# Step 3 (after reboot): Deploy CLI tools (installs typer, rich, pydantic if missing)
sudo make setup-tools
```

### 2. First-Time PKI Initialization (New Deployment Only)

> **Warning:** Only run `make init-openvpn` if `/mnt/market_place/volumes/openvpn` does **not** already contain your existing PKI and certificates.

```bash
sudo make init-openvpn
```

### 3. Docker Lifecycle (`up`, `down`, `logs`, `status`)

```bash
# Start OpenVPN in detached mode
make up

# Stop and remove the container
make down

# Restart the container
make restart

# Check container status
make status

# Follow live logs
make logs
```

### 4. DNS Persistence & Tool Updates

```bash
# Write persistent static /etc/resolv.conf (locked with chattr +i)
sudo make resolv

# Pull latest changes and update /usr/local/sbin/{vpn-user,vpn-backup}
git pull && sudo make setup-tools
```

---

## Managing VPN Clients (`vpn-user`)

Once `sudo make setup-tools` has been executed, `vpn-user` can be run from **any directory** (it automatically uses `/etc/lps-openvpn/docker-compose.yaml`, or `./files/docker-compose.yaml` when inside the repository).

```bash
vpn-user --help
```

### List Clients

```bash
# Display formatted Rich table
vpn-user list

# Filter by certificate status (VALID, REVOKED, EXPIRED)
vpn-user list --status VALID
vpn-user list --status REVOKED

# Output as JSON (stdout or file)
vpn-user list --json
vpn-user list --status VALID -o valid_clients.json
```

### Dump Full Inventory to JSON

```bash
# Print structured JSON with status summary and all clients
vpn-user dump-json

# Save dump to a file
vpn-user dump-json -o /tmp/openvpn-clients.json
```

### Create a Client (With Client Password)

Omitting `--nopass` encrypts the client private key inside the `.ovpn` file with a passphrase (minimum 4 characters, required by EasyRSA):

```bash
# 1. Interactive EasyRSA prompts (asks for client password and CA passphrase)
vpn-user create joao.pinto

# 2. Secure CLI prompt (prompts & confirms hidden client password before running)
vpn-user create joao.pinto --prompt-password

# 3. Non-interactive (pass client password and CA passphrase)
vpn-user create joao.pinto --password 'StrongClientPass123' --ca-password 'YourCAPassphrase'

# Save output .ovpn into a specific folder and emit JSON result
vpn-user create joao.pinto --password 'StrongClientPass123' -d ./ovpn-out --json
```

> **Tip:** Export `OPENVPN_CA_PASS` in your shell (`export OPENVPN_CA_PASS='...'`) to avoid repeating `--ca-password` across commands.

### Create a Client (Without Password)

```bash
vpn-user create joao.pinto --nopass
```

### Batch / Sequential Client Creation (`create-batch`)

Create multiple clients sequentially using a numeric range, a CSV file, or an explicit list of names:

```bash
# 1. Sequential range: creates aluno01 .. aluno10 with a shared password
export OPENVPN_CA_PASS='YourCAPassphrase'
vpn-user create-batch \
  --prefix aluno --start 1 --end 10 --pad 2 \
  --password 'TempPass2026' \
  -d ./ovpn-alunos \
  --manifest ./ovpn-alunos/manifest.json

# 2. From a CSV/text file (format: "username" or "username,password" per line)
cat <<'EOF' > users.csv
# username,password
maria.silva,PassMaria2026
carlos.souza,PassCarlos2026
ana.costa,PassAna2026
EOF
vpn-user create-batch -f users.csv -d ./ovpn-batch --manifest ./ovpn-batch/manifest.json

# 3. Explicit list of usernames (passwordless)
vpn-user create-batch user1 user2 user3 --nopass -d ./ovpn-batch
```

### Sync Users from `auth-server` LDAP (`ldap-users` & `sync-ldap`)

Query all POSIX accounts from the central OpenLDAP server (`ldap://auth-server.lps.ufrj.br`, `ou=People,dc=lps,dc=ufrj,dc=br`), cross-check them against existing OpenVPN certificates, and automatically generate password-protected `.ovpn` profiles with cryptographically secure random passwords:

```bash
# 1. Inspect LDAP users and their current OpenVPN status
vpn-user ldap-users
vpn-user ldap-users --only-missing
make ldap-users

# 2. Preview who would be created (dry-run — no certificates generated)
vpn-user sync-ldap --dry-run
sudo make sync-ldap ARGS="--dry-run"

# 3. Create VPNs with random 16-char passwords for all LDAP users without a VALID cert
export OPENVPN_CA_PASS='YourCAPassphrase'
sudo vpn-user sync-ldap -d /root/ovpn-sync-2026 --password-length 16

# 4. Filter by POSIX group or exclude specific accounts
sudo vpn-user sync-ldap --group lps --exclude admin,testuser -d /root/ovpn-sync-lps

# 5. Recreate certificates even for previously REVOKED users (skipped by default)
sudo vpn-user sync-ldap --recreate-revoked -d /root/ovpn-sync-2026
```

At the end of `sync-ldap`, the tool prints a Rich summary table with every username, full name, status, generated password, and `.ovpn` path, and writes restricted (`chmod 0600`) files inside `--output-dir`:
- `<output-dir>/<username>.ovpn`
- `<output-dir>/credentials.csv`
- `<output-dir>/credentials.json`

> **Security Note:** EasyRSA does not store client passwords in plaintext. Keep `--output-dir` on local root-only storage (outside shared `/mnt/market_place`), distribute credentials securely, and delete `credentials.csv`/`credentials.json` afterwards.

### Export `.ovpn` for an Existing Client

```bash
vpn-user get joao.pinto
vpn-user get joao.pinto -o /tmp/joao.pinto.ovpn
```

### Revoke a Client Certificate

```bash
# Revoke certificate (keeps historical crt/key/req files)
vpn-user revoke joao.pinto

# Revoke AND delete crt/key/req files without interactive confirmation
vpn-user revoke joao.pinto --remove --force
```

---

## Backup & Restore (`vpn-backup`)

`vpn-backup` archives the entire `/mnt/market_place/volumes/openvpn` directory (configuration, EasyRSA PKI, CA keys, CRL, and client certificates) into timestamped `.tar.gz` archives with SHA256 checksums and JSON metadata.

```bash
vpn-backup --help
```

### Create a Backup

```bash
# Save backup to default NFS path (/mnt/market_place/backups/openvpn)
sudo vpn-backup dump

# Custom destination directory and JSON output
sudo vpn-backup dump -o /tmp/vpn-backups --json
```

### List Available Backups

```bash
vpn-backup list
vpn-backup list --json
```

### Restore from Backup

The restore workflow automatically verifies the SHA256 checksum (if the companion `.json` metadata file is present), stops the OpenVPN container, moves the current volume to a timestamped `.pre-restore-*` safety backup, extracts the archive, and restarts the OpenVPN container:

```bash
sudo vpn-backup restore /mnt/market_place/backups/openvpn/openvpn-backup-20261201_180000.tar.gz

# Non-interactive restore without auto-starting the container
sudo vpn-backup restore /mnt/market_place/backups/openvpn/openvpn-backup-20261201_180000.tar.gz --force --no-restart
```

---

## Debugging

```bash
# Follow container logs
make logs

# Run container in verbose debug mode
docker-compose -f files/docker-compose.yaml run --rm -e DEBUG=1 -p 3000:1194/udp openvpn
```
