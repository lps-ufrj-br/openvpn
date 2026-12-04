from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from openvpn_client.models import (
    BackupListResponse,
    BackupRecord,
    BatchCreateResponse,
    ClientCreateResponse,
    ClientDetailResponse,
    ClientListResponse,
    ClientRecreateResponse,
    ClientStatus,
    HealthResponse,
    RevokeResponse,
)


def load_env_file_defaults() -> Dict[str, str]:
    """Load plain KEY=VALUE defaults from /etc/lps-openvpn/.env or local config.env."""
    env_vars: Dict[str, str] = {}
    for candidate in (Path("/etc/lps-openvpn/.env"), Path("config.env")):
        if candidate.is_file():
            for raw in candidate.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                v = v.strip().strip('"').strip("'")
                if "${" not in v:
                    env_vars.setdefault(k.strip(), v)
    return env_vars


class OpenVPNAPIError(RuntimeError):
    """Raised when the OpenVPN REST API returns an HTTP error."""

    def __init__(self, status_code: int, detail: str, error_code: str = "API_ERROR") -> None:
        super().__init__(f"[{status_code} {error_code}] {detail}")
        self.status_code = status_code
        self.error_code = error_code
        self.detail = detail


def _write_secure_file(path: Path, content: str) -> Path:
    dest = path.resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content if content.endswith("\n") else content + "\n", encoding="utf-8")
    os.chmod(dest, 0o600)
    return dest


class OpenVPNClient:
    """Typed Python SDK for the LPS / UFRJ OpenVPN Management REST API."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8080",
        api_key: str = "",
        ca_passphrase: Optional[str] = None,
        verify_ssl: bool = True,
        timeout: float = 60.0,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.ca_passphrase = ca_passphrase
        headers: Dict[str, str] = {}
        if api_key:
            headers["X-API-Key"] = api_key
        if ca_passphrase:
            headers["X-CA-Passphrase"] = ca_passphrase

        self._client = httpx.Client(
            base_url=self.base_url,
            headers=headers,
            verify=verify_ssl,
            timeout=timeout,
            transport=transport,
        )

    @classmethod
    def from_env(
        cls,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        ca_passphrase: Optional[str] = None,
        verify_ssl: bool = True,
        timeout: float = 60.0,
    ) -> OpenVPNClient:
        defaults = load_env_file_defaults()
        resolved_url = base_url or os.environ.get("OPENVPN_API_URL") or defaults.get("OPENVPN_API_URL") or "http://127.0.0.1:8080"
        resolved_key = api_key if api_key is not None else (os.environ.get("OPENVPN_API_KEY") or defaults.get("OPENVPN_API_KEY") or "")
        resolved_ca = ca_passphrase if ca_passphrase is not None else (os.environ.get("OPENVPN_CA_PASS") or defaults.get("OPENVPN_CA_PASS") or None)
        return cls(
            base_url=resolved_url,
            api_key=resolved_key,
            ca_passphrase=resolved_ca,
            verify_ssl=verify_ssl,
            timeout=timeout,
        )

    def __enter__(self) -> OpenVPNClient:
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _raise_for_error(self, resp: httpx.Response) -> None:
        if resp.status_code < 400:
            return
        error_code = "HTTP_ERROR"
        detail = resp.text.strip() or f"HTTP {resp.status_code}"
        try:
            data = resp.json()
            if isinstance(data, dict):
                error_code = str(data.get("error_code") or error_code)
                detail = str(data.get("detail") or detail)
        except Exception:
            pass
        raise OpenVPNAPIError(status_code=resp.status_code, detail=detail, error_code=error_code)

    def health(self) -> HealthResponse:
        resp = self._client.get("/health")
        self._raise_for_error(resp)
        return HealthResponse(**resp.json())

    def list_clients(
        self,
        status: Optional[ClientStatus] = None,
        search: Optional[str] = None,
    ) -> ClientListResponse:
        params: Dict[str, str] = {}
        if status is not None:
            params["status"] = status.value if isinstance(status, ClientStatus) else str(status).upper()
        if search:
            params["search"] = search
        resp = self._client.get("/clients", params=params)
        self._raise_for_error(resp)
        return ClientListResponse(**resp.json())

    def get_client(self, username: str) -> ClientDetailResponse:
        resp = self._client.get(f"/clients/{username}")
        self._raise_for_error(resp)
        return ClientDetailResponse(**resp.json())

    def create_client(
        self,
        username: str,
        password_length: int = 16,
        save_to: Optional[Path] = None,
    ) -> ClientCreateResponse:
        resp = self._client.post(
            "/clients",
            json={"username": username, "password_length": password_length},
        )
        self._raise_for_error(resp)
        result = ClientCreateResponse(**resp.json())
        if save_to is not None:
            _write_secure_file(save_to, result.ovpn_content)
        return result

    def download_ovpn(self, username: str, dest: Path) -> Path:
        resp = self._client.get(f"/clients/{username}/ovpn")
        self._raise_for_error(resp)
        return _write_secure_file(dest, resp.text)

    def recreate_client(
        self,
        username: str,
        password_length: int = 16,
        save_to: Optional[Path] = None,
    ) -> ClientRecreateResponse:
        resp = self._client.post(
            f"/clients/{username}/recreate",
            json={"password_length": password_length},
        )
        self._raise_for_error(resp)
        result = ClientRecreateResponse(**resp.json())
        if save_to is not None:
            _write_secure_file(save_to, result.ovpn_content)
        return result

    def create_batch(
        self,
        usernames: List[str],
        password_length: int = 16,
        skip_existing: bool = True,
        recreate_revoked: bool = False,
        output_dir: Optional[Path] = None,
    ) -> BatchCreateResponse:
        resp = self._client.post(
            "/clients/batch",
            json={
                "usernames": usernames,
                "password_length": password_length,
                "skip_existing": skip_existing,
                "recreate_revoked": recreate_revoked,
            },
        )
        self._raise_for_error(resp)
        result = BatchCreateResponse(**resp.json())
        if output_dir is not None and result.created:
            output_dir.mkdir(parents=True, exist_ok=True)
            os.chmod(output_dir, 0o700)
            for item in result.created:
                _write_secure_file(output_dir / item.ovpn_filename, item.ovpn_content)
        return result

    def revoke_client(self, username: str, remove: bool = True) -> RevokeResponse:
        resp = self._client.delete(f"/clients/{username}", params={"remove": str(remove).lower()})
        self._raise_for_error(resp)
        return RevokeResponse(**resp.json())

    def create_backup(self) -> BackupRecord:
        resp = self._client.post("/backups")
        self._raise_for_error(resp)
        return BackupRecord(**resp.json())

    def list_backups(self) -> BackupListResponse:
        resp = self._client.get("/backups")
        self._raise_for_error(resp)
        return BackupListResponse(**resp.json())
