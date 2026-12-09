from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import secrets
import subprocess
import tarfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterator, List, Optional

from app.config import Settings
from app.schemas import (
    USERNAME_REGEX,
    BackupListResponse,
    BackupRecord,
    BatchCreateResponse,
    ClientCreateResponse,
    ClientDetailResponse,
    ClientListResponse,
    ClientRecord,
    ClientRecreateResponse,
    ClientStatus,
    HealthResponse,
    RevokeResponse,
)

_PW_UPPER = "ABCDEFGHJKLMNPQRSTUVWXYZ"
_PW_LOWER = "abcdefghijkmnopqrstuvwxyz"
_PW_DIGITS = "23456789"
_PW_ALPHABET = _PW_UPPER + _PW_LOWER + _PW_DIGITS
_USERNAME_RE = re.compile(USERNAME_REGEX)


class OpenVPNServiceError(Exception):
    error_code: str = "OPENVPN_ERROR"
    status_code: int = 500

    def __init__(self, detail: str, error_code: Optional[str] = None, status_code: Optional[int] = None) -> None:
        super().__init__(detail)
        self.detail = detail
        if error_code is not None:
            self.error_code = error_code
        if status_code is not None:
            self.status_code = status_code


class ClientAlreadyExistsError(OpenVPNServiceError):
    error_code = "CLIENT_ALREADY_EXISTS"
    status_code = 409


class ClientNotFoundError(OpenVPNServiceError):
    error_code = "CLIENT_NOT_FOUND"
    status_code = 404


class InvalidUsernameError(OpenVPNServiceError):
    error_code = "INVALID_USERNAME"
    status_code = 422


class PKIExecutionError(OpenVPNServiceError):
    error_code = "PKI_EXECUTION_ERROR"
    status_code = 500


def generate_random_password(length: int = 16) -> str:
    """Generate a cryptographically secure, ambiguity-free random password (excludes 0/O/1/l/I)."""
    if length < 8:
        raise ValueError("Password length must be >= 8 characters.")
    chars = [
        secrets.choice(_PW_UPPER),
        secrets.choice(_PW_LOWER),
        secrets.choice(_PW_DIGITS),
    ]
    chars.extend(secrets.choice(_PW_ALPHABET) for _ in range(length - len(chars)))
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class OpenVPNService:
    """Thread- and process-safe wrapper around OpenVPN EasyRSA scripts mounted at /etc/openvpn."""

    _thread_lock = threading.Lock()

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.ovpn_dir = settings.openvpn_dir
        self.pki_dir = self.ovpn_dir / "pki"
        self.backup_dir = settings.backup_dir

    @contextmanager
    def _pki_lock(self) -> Iterator[None]:
        """Serialize PKI writes across threads and processes to prevent index.txt/serial corruption."""
        lock_file = self.ovpn_dir / ".api.lock"
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        with self._thread_lock:
            with lock_file.open("a+", encoding="utf-8") as fh:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    def _run_tool(
        self,
        args: List[str],
        extra_env: Optional[Dict[str, str]] = None,
    ) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env.setdefault("OPENVPN", str(self.ovpn_dir))
        env.setdefault("EASYRSA_PKI", str(self.pki_dir))
        if extra_env:
            env.update(extra_env)
        return subprocess.run(args, capture_output=True, text=True, env=env)

    @staticmethod
    def _parse_clients_csv(stdout: str) -> List[ClientRecord]:
        records: List[ClientRecord] = []
        for raw_line in stdout.splitlines():
            line = raw_line.strip()
            if not line or line.lower().startswith("name,begin,end,status"):
                continue
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 4:
                status_val = parts[3].upper()
                if status_val in ("VALID", "REVOKED", "EXPIRED"):
                    records.append(
                        ClientRecord(
                            name=parts[0],
                            begin=parts[1],
                            end=parts[2],
                            status=ClientStatus(status_val),
                        )
                    )
        return records

    @staticmethod
    def _effective_status_map(records: List[ClientRecord]) -> Dict[str, ClientStatus]:
        priority = {ClientStatus.VALID: 3, ClientStatus.EXPIRED: 2, ClientStatus.REVOKED: 1}
        result: Dict[str, ClientStatus] = {}
        for rec in records:
            prev = result.get(rec.name)
            if prev is None or priority[rec.status] > priority[prev]:
                result[rec.name] = rec.status
        return result

    @staticmethod
    def _format_asn1_time(raw: str) -> str:
        val = raw.strip()
        if not val:
            return ""
        for fmt in ("%y%m%d%H%M%SZ", "%Y%m%d%H%M%SZ"):
            try:
                dt = datetime.strptime(val, fmt).replace(tzinfo=timezone.utc)
                return dt.strftime("%b %e %H:%M:%S %Y GMT")
            except ValueError:
                continue
        return val

    def _read_server_cn(self) -> Optional[str]:
        env_file = self.ovpn_dir / "ovpn_env.sh"
        if not env_file.is_file():
            return None
        try:
            content = env_file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return None
        match = re.search(r'\bOVPN_CN=["\']?([^"\'\s]+)', content)
        return match.group(1).strip() if match else None

    def _parse_index_txt(self) -> List[ClientRecord]:
        """Native Python parser for OpenSSL/EasyRSA pki/index.txt (immune to BusyBox vs GNU date differences)."""
        index_path = self.pki_dir / "index.txt"
        if not index_path.is_file():
            return []
        skip_cns = {"server"}
        server_cn = self._read_server_cn()
        if server_cn:
            skip_cns.add(server_cn)
        status_map = {"V": ClientStatus.VALID, "R": ClientStatus.REVOKED, "E": ClientStatus.EXPIRED}
        records: List[ClientRecord] = []
        for raw_line in index_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not raw_line.strip():
                continue
            cols = raw_line.split("\t")
            if len(cols) < 6:
                continue
            code = cols[0].strip().upper()
            st = status_map.get(code)
            if st is None:
                continue
            subject = cols[5].strip()
            m = re.search(r"/CN=([^/\n]+)", subject)
            if not m:
                continue
            name = m.group(1).strip()
            if name in skip_cns:
                continue
            end_str = self._format_asn1_time(cols[1])
            begin_str = ""
            crt_path = self.pki_dir / "issued" / f"{name}.crt"
            if crt_path.is_file():
                try:
                    out = subprocess.run(
                        ["openssl", "x509", "-in", str(crt_path), "-noout", "-startdate"],
                        capture_output=True,
                        text=True,
                    )
                    if out.returncode == 0 and "=" in out.stdout:
                        begin_str = out.stdout.split("=", 1)[1].strip()
                except Exception:
                    pass
            records.append(ClientRecord(name=name, begin=begin_str, end=end_str, status=st))
        return records

    def _fetch_all_records(self) -> List[ClientRecord]:
        try:
            res = self._run_tool(["ovpn_listclients"])
        except FileNotFoundError:
            if (self.pki_dir / "index.txt").is_file():
                return self._parse_index_txt()
            raise PKIExecutionError("ovpn_listclients binary not found and pki/index.txt is missing.")
        stderr_lower = res.stderr.lower()
        gnu_date_err = "invalid option" in stderr_lower or "unrecognized option" in stderr_lower
        if res.returncode == 0 and not gnu_date_err:
            return self._parse_clients_csv(res.stdout)
        # Fallback to native Python parser when ovpn_listclients uses BusyBox-only `date -D` on Debian glibc
        if (self.pki_dir / "index.txt").is_file():
            return self._parse_index_txt()
        raise PKIExecutionError(f"ovpn_listclients failed: {res.stderr.strip() or res.stdout.strip()}")

    def _validate_username(self, username: str) -> str:
        clean = username.strip()
        if not _USERNAME_RE.match(clean):
            raise InvalidUsernameError(
                f"Invalid username '{username}': must follow lowercase 'first.lastname' format (e.g. 'maria.silva')."
            )
        return clean

    def _is_ca_key_encrypted(self) -> bool:
        ca_key = self.pki_dir / "private" / "ca.key"
        if not ca_key.is_file():
            return False
        try:
            header = "\n".join(ca_key.read_text(encoding="utf-8", errors="ignore").splitlines()[:5])
            return "ENCRYPTED" in header.upper()
        except OSError:
            return False

    @staticmethod
    def _is_ca_passphrase_error(err_msg: str) -> bool:
        lower = err_msg.lower()
        return any(
            token in lower
            for token in (
                "unable to load ca private key",
                "could not find ca private key",
                "bad decrypt",
                "bad password read",
                "while reading strings",
            )
        )

    def _ensure_ca_passphrase_if_encrypted(self, ca_passphrase: Optional[str]) -> None:
        if self._is_ca_key_encrypted() and not ca_passphrase:
            raise OpenVPNServiceError(
                "CA private key (/etc/openvpn/pki/private/ca.key) is encrypted, "
                "but OPENVPN_CA_PASS is not configured and no X-CA-Passphrase header was provided.",
                error_code="INVALID_CA_PASSPHRASE",
                status_code=400,
            )

    def _cleanup_stale_pki_files(self, username: str) -> None:
        for rel in (
            self.pki_dir / "reqs" / f"{username}.req",
            self.pki_dir / "private" / f"{username}.key",
            self.pki_dir / "issued" / f"{username}.crt",
        ):
            if rel.exists():
                rel.unlink()

    def _build_and_export(
        self,
        username: str,
        password_length: int,
        ca_passphrase: Optional[str],
    ) -> ClientCreateResponse:
        self._ensure_ca_passphrase_if_encrypted(ca_passphrase)

        client_pw = generate_random_password(password_length)
        env: Dict[str, str] = {"EASYRSA_PASSOUT": f"pass:{client_pw}"}
        if ca_passphrase:
            env["EASYRSA_PASSIN"] = f"pass:{ca_passphrase}"

        res = self._run_tool(["easyrsa", "--batch", "build-client-full", username], extra_env=env)
        if res.returncode != 0:
            # Remove orphaned .req/.key files left if gen-req succeeded before sign-req failed
            self._cleanup_stale_pki_files(username)
            err_msg = res.stderr.strip() or res.stdout.strip() or f"exit code {res.returncode}"
            if self._is_ca_passphrase_error(err_msg):
                raise OpenVPNServiceError(
                    "Invalid or missing CA passphrase. Set OPENVPN_CA_PASS or send X-CA-Passphrase header.",
                    error_code="INVALID_CA_PASSPHRASE",
                    status_code=400,
                )
            raise PKIExecutionError(f"Failed to build certificate for '{username}': {err_msg}")

        ovpn_content = self._export_ovpn_unlocked(username)
        return ClientCreateResponse(
            username=username,
            password=client_pw,
            ovpn_filename=f"{username}.ovpn",
            ovpn_content=ovpn_content,
        )

    def _export_ovpn_unlocked(self, username: str) -> str:
        res = self._run_tool(["ovpn_getclient", username])
        if res.returncode != 0 or not res.stdout.strip():
            err_msg = res.stderr.strip() or res.stdout.strip() or "empty profile"
            if "Unable to find" in err_msg or "No such file" in err_msg:
                raise ClientNotFoundError(f"OpenVPN client '{username}' not found.")
            raise PKIExecutionError(f"ovpn_getclient failed for '{username}': {err_msg}")
        return res.stdout

    def health(self) -> HealthResponse:
        pki_ready = (self.pki_dir / "index.txt").is_file() and (self.pki_dir / "ca.crt").is_file()
        crl_present = (self.pki_dir / "crl.pem").is_file()
        by_status: Dict[str, int] = {}
        total = 0
        if pki_ready:
            try:
                recs = self._fetch_all_records()
                total = len(recs)
                for r in recs:
                    by_status[r.status.value] = by_status.get(r.status.value, 0) + 1
            except OpenVPNServiceError:
                pki_ready = False

        return HealthResponse(
            status="ok" if pki_ready else "degraded",
            pki_ready=pki_ready,
            crl_present=crl_present,
            pki_dir=str(self.pki_dir),
            clients_total=total,
            by_status=by_status,
        )

    def list_clients(
        self,
        status: Optional[ClientStatus] = None,
        search: Optional[str] = None,
    ) -> ClientListResponse:
        records = self._fetch_all_records()
        if status is not None:
            records = [r for r in records if r.status == status]
        if search:
            q = search.strip().lower()
            records = [r for r in records if q in r.name.lower()]
        counts: Dict[str, int] = {}
        for r in records:
            counts[r.status.value] = counts.get(r.status.value, 0) + 1
        return ClientListResponse(total=len(records), by_status=counts, clients=records)

    def get_client_detail(self, username: str) -> ClientDetailResponse:
        clean = username.strip()
        records = [r for r in self._fetch_all_records() if r.name == clean]
        if not records:
            raise ClientNotFoundError(f"OpenVPN client '{clean}' not found in PKI.")
        eff = self._effective_status_map(records)[clean]
        return ClientDetailResponse(username=clean, effective_status=eff, certificates=records)

    def get_ovpn(self, username: str) -> str:
        clean = username.strip()
        records = [r for r in self._fetch_all_records() if r.name == clean]
        if not records:
            raise ClientNotFoundError(f"OpenVPN client '{clean}' not found.")
        return self._export_ovpn_unlocked(clean)

    def create_client(
        self,
        username: str,
        password_length: int = 16,
        ca_passphrase: Optional[str] = None,
    ) -> ClientCreateResponse:
        clean = self._validate_username(username)
        with self._pki_lock():
            eff_map = self._effective_status_map(self._fetch_all_records())
            existing = eff_map.get(clean)
            if existing == ClientStatus.VALID:
                raise ClientAlreadyExistsError(
                    f"Client '{clean}' already has a VALID certificate. Use POST /clients/{clean}/recreate to rotate."
                )
            if existing in (ClientStatus.REVOKED, ClientStatus.EXPIRED):
                raise ClientAlreadyExistsError(
                    f"Client '{clean}' has an existing {existing.value} certificate record. "
                    f"Use POST /clients/{clean}/recreate to issue a fresh certificate."
                )
            # Clean up any orphaned .req/.key left by an earlier failed signing attempt
            self._cleanup_stale_pki_files(clean)
            return self._build_and_export(clean, password_length, ca_passphrase)

    def recreate_client(
        self,
        username: str,
        password_length: int = 16,
        ca_passphrase: Optional[str] = None,
    ) -> ClientRecreateResponse:
        clean = self._validate_username(username)
        with self._pki_lock():
            eff_map = self._effective_status_map(self._fetch_all_records())
            prev = eff_map.get(clean)
            prev_revoked = False

            if prev == ClientStatus.VALID:
                self._ensure_ca_passphrase_if_encrypted(ca_passphrase)
                env: Dict[str, str] = {}
                if ca_passphrase:
                    env["EASYRSA_PASSIN"] = f"pass:{ca_passphrase}"
                rev = self._run_tool(["ovpn_revokeclient", clean, "remove"], extra_env=env)
                if rev.returncode != 0:
                    err_msg = rev.stderr.strip() or rev.stdout.strip() or f"exit code {rev.returncode}"
                    if self._is_ca_passphrase_error(err_msg):
                        raise OpenVPNServiceError(
                            "Invalid or missing CA passphrase. Set OPENVPN_CA_PASS or send X-CA-Passphrase header.",
                            error_code="INVALID_CA_PASSPHRASE",
                            status_code=400,
                        )
                    raise PKIExecutionError(f"Failed to revoke previous certificate for '{clean}': {err_msg}")
                prev_revoked = True
            elif prev in (ClientStatus.REVOKED, ClientStatus.EXPIRED):
                self._cleanup_stale_pki_files(clean)

            created = self._build_and_export(clean, password_length, ca_passphrase)
            return ClientRecreateResponse(
                username=created.username,
                password=created.password,
                ovpn_filename=created.ovpn_filename,
                ovpn_content=created.ovpn_content,
                created_at=created.created_at,
                previous_status=prev.value if prev else None,
                previous_revoked=prev_revoked,
            )

    def create_batch(
        self,
        usernames: List[str],
        password_length: int = 16,
        skip_existing: bool = True,
        recreate_revoked: bool = False,
        ca_passphrase: Optional[str] = None,
    ) -> BatchCreateResponse:
        created: List[ClientCreateResponse] = []
        skipped: Dict[str, str] = {}
        failed: Dict[str, str] = {}

        with self._pki_lock():
            eff_map = self._effective_status_map(self._fetch_all_records())
            seen = set()
            for raw_name in usernames:
                clean = raw_name.strip()
                if clean in seen:
                    continue
                seen.add(clean)

                if not _USERNAME_RE.match(clean):
                    failed[clean] = "Invalid username format (expected lowercase 'first.lastname')."
                    continue

                prev = eff_map.get(clean)
                if prev == ClientStatus.VALID:
                    if skip_existing:
                        skipped[clean] = "ALREADY_VALID"
                    else:
                        failed[clean] = "Client already has a VALID certificate."
                    continue
                if prev == ClientStatus.REVOKED and not recreate_revoked:
                    skipped[clean] = "PREVIOUSLY_REVOKED"
                    continue
                if prev == ClientStatus.EXPIRED and not recreate_revoked:
                    skipped[clean] = "PREVIOUSLY_EXPIRED"
                    continue

                try:
                    if prev in (ClientStatus.REVOKED, ClientStatus.EXPIRED):
                        self._cleanup_stale_pki_files(clean)
                    res = self._build_and_export(clean, password_length, ca_passphrase)
                    created.append(res)
                    eff_map[clean] = ClientStatus.VALID
                except Exception as exc:
                    failed[clean] = getattr(exc, "detail", str(exc))

        return BatchCreateResponse(
            created_count=len(created),
            skipped_count=len(skipped),
            failed_count=len(failed),
            created=created,
            skipped=skipped,
            failed=failed,
        )

    def revoke_client(
        self,
        username: str,
        remove: bool = True,
        ca_passphrase: Optional[str] = None,
    ) -> RevokeResponse:
        clean = username.strip()
        with self._pki_lock():
            eff_map = self._effective_status_map(self._fetch_all_records())
            if clean not in eff_map:
                raise ClientNotFoundError(f"OpenVPN client '{clean}' not found in PKI.")
            if eff_map[clean] == ClientStatus.REVOKED:
                if remove:
                    self._cleanup_stale_pki_files(clean)
                return RevokeResponse(username=clean, revoked=True, removed_files=remove)

            self._ensure_ca_passphrase_if_encrypted(ca_passphrase)
            args = ["ovpn_revokeclient", clean]
            if remove:
                args.append("remove")
            env = {"EASYRSA_PASSIN": f"pass:{ca_passphrase}"} if ca_passphrase else None
            res = self._run_tool(args, extra_env=env)
            if res.returncode != 0:
                err_msg = res.stderr.strip() or res.stdout.strip() or f"exit code {res.returncode}"
                if self._is_ca_passphrase_error(err_msg):
                    raise OpenVPNServiceError(
                        "Invalid or missing CA passphrase. Set OPENVPN_CA_PASS or send X-CA-Passphrase header.",
                        error_code="INVALID_CA_PASSPHRASE",
                        status_code=400,
                    )
                raise PKIExecutionError(f"ovpn_revokeclient failed for '{clean}': {err_msg}")
            return RevokeResponse(username=clean, revoked=True, removed_files=remove)

    def create_backup(self) -> BackupRecord:
        if not self.ovpn_dir.is_dir():
            raise PKIExecutionError(f"OpenVPN volume directory not found: {self.ovpn_dir}")

        with self._pki_lock():
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            archive = self.backup_dir / f"openvpn-backup-{stamp}.tar.gz"
            meta_file = archive.with_suffix(".json")

            with tarfile.open(archive, "w:gz") as tar:
                tar.add(self.ovpn_dir, arcname=self.ovpn_dir.name)
            os.chmod(archive, 0o600)

            sha256 = compute_sha256(archive)
            size_bytes = archive.stat().st_size
            created_at = datetime.now(timezone.utc).isoformat()
            meta = {
                "created_at": created_at,
                "source_dir": str(self.ovpn_dir),
                "archive": str(archive),
                "size_bytes": size_bytes,
                "sha256": sha256,
            }
            meta_file.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
            os.chmod(meta_file, 0o600)

            return BackupRecord(
                archive=str(archive),
                filename=archive.name,
                size_bytes=size_bytes,
                sha256=sha256,
                created_at=created_at,
            )

    def list_backups(self) -> BackupListResponse:
        if not self.backup_dir.is_dir():
            return BackupListResponse(backup_dir=str(self.backup_dir), total=0, backups=[])

        entries: List[BackupRecord] = []
        for archive in sorted(self.backup_dir.glob("openvpn-backup-*.tar.gz"), reverse=True):
            st = archive.stat()
            created_at = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat()
            sha: Optional[str] = None
            meta_path = archive.with_suffix(".json")
            if meta_path.is_file():
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    sha = meta.get("sha256")
                    created_at = meta.get("created_at", created_at)
                except Exception:
                    pass
            entries.append(
                BackupRecord(
                    archive=str(archive),
                    filename=archive.name,
                    size_bytes=st.st_size,
                    sha256=sha,
                    created_at=created_at,
                )
            )
        return BackupListResponse(backup_dir=str(self.backup_dir), total=len(entries), backups=entries)
