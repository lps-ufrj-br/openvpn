from __future__ import annotations

import inspect
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, Path as PathParam, Query, Request, status
from fastapi.responses import JSONResponse, PlainTextResponse

from app.config import Settings, get_settings
from app.schemas import (
    BackupListResponse,
    BackupRecord,
    BatchCreateRequest,
    BatchCreateResponse,
    ClientCreateRequest,
    ClientCreateResponse,
    ClientDetailResponse,
    ClientListResponse,
    ClientRecreateRequest,
    ClientRecreateResponse,
    ClientStatus,
    ErrorResponse,
    HealthResponse,
    RevokeResponse,
)
from app.security import require_api_key, resolve_ca_passphrase
from app.service import OpenVPNService, OpenVPNServiceError

API_DESCRIPTION = """
REST API sidecar for managing the **LPS / UFRJ OpenVPN Server** (`kylemanna/openvpn`).

### Authentication
All endpoints (except `GET /health`) require an API key configured in `OPENVPN_API_KEY` via either:
- Header **`X-API-Key: <token>`**
- Header **`Authorization: Bearer <token>`**

Click the **Authorize** button above to authenticate interactively in Swagger UI.

### Password Policy (Random-Password Only)
To guarantee strong private-key encryption on every distributed `.ovpn` profile:
- `POST /clients`, `POST /clients/{username}/recreate`, and `POST /clients/batch` accept usernames in lowercase **`first.lastname`** format (e.g., `maria.silva`).
- The API **always generates a cryptographically secure random password** (no manual passwords, no `nopass`) and returns both `password` and `ovpn_content` in the response payload.
- Because EasyRSA never stores client passphrases in plaintext, use **`POST /clients/{username}/recreate`** if a user forgets their VPN password (atomically revokes the old cert, updates `crl.pem`, and issues a brand-new `.ovpn` + password).

### CA Passphrase Handling
For signing/revocation operations, the EasyRSA CA passphrase can be configured on the server via `OPENVPN_CA_PASS` **or** passed per request via the optional **`X-CA-Passphrase`** header.

### Concurrency Safety
All PKI write operations (`create`, `recreate`, `batch`, `revoke`, `backup`) acquire an exclusive lock (`threading.Lock` + `fcntl.flock`) so concurrent requests cannot corrupt `pki/index.txt` or `pki/serial`.
"""

OPENAPI_TAGS = [
    {
        "name": "Health",
        "description": "Service readiness, PKI integrity checks, and certificate status counters.",
    },
    {
        "name": "Clients",
        "description": "Single-client OpenVPN certificate lifecycle: list, inspect, create (`first.lastname`), download `.ovpn`, recreate (password reset), and revoke.",
    },
    {
        "name": "Batch Operations",
        "description": "Sequential multi-client provisioning under a single exclusive PKI lock.",
    },
    {
        "name": "Backups",
        "description": "Timestamped `.tar.gz` PKI/configuration backups with SHA256 verification.",
    },
]

COMMON_AUTH_RESPONSES = {
    401: {
        "model": ErrorResponse,
        "description": "Missing or invalid `X-API-Key` / `Bearer` token.",
    },
    503: {
        "model": ErrorResponse,
        "description": "API key is not configured on the server (fail-closed).",
    },
}


def get_service(settings: Settings = Depends(get_settings)) -> OpenVPNService:
    return OpenVPNService(settings=settings)


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    cfg = settings or get_settings()
    docs_url = "/docs" if cfg.enable_docs else None
    redoc_url = "/redoc" if cfg.enable_docs else None
    openapi_url = "/openapi.json" if cfg.enable_docs else None

    extra_kwargs: Dict[str, Any] = {}
    if "telemetry" in inspect.signature(FastAPI.__init__).parameters:
        extra_kwargs["telemetry"] = {"tracing": False, "metrics": False, "logs": False}

    application = FastAPI(
        title="LPS / UFRJ — OpenVPN Management API",
        summary="FastAPI + Pydantic v2 REST sidecar for managing OpenVPN client certificates, profiles, and backups.",
        description=API_DESCRIPTION,
        version=cfg.app_version,
        contact={
            "name": "LPS / UFRJ Cluster Administration",
            "email": "cluster@lps.ufrj.br",
        },
        openapi_tags=OPENAPI_TAGS,
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        **extra_kwargs,
    )

    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: cfg

    @application.exception_handler(OpenVPNServiceError)
    async def service_error_handler(_request: Request, exc: OpenVPNServiceError) -> JSONResponse:
        payload = ErrorResponse(error_code=exc.error_code, detail=exc.detail)
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump(mode="json"))

    @application.get(
        "/health",
        tags=["Health"],
        response_model=HealthResponse,
        summary="Check API and PKI health",
        description="Public health endpoint verifying that the mounted OpenVPN PKI (`index.txt`, `ca.crt`, `crl.pem`) is readable and returning total client counts.",
        responses={
            200: {"description": "API is reachable and reports current PKI readiness."},
        },
    )
    def health(svc: OpenVPNService = Depends(get_service)) -> HealthResponse:
        return svc.health()

    @application.get(
        "/clients",
        tags=["Clients"],
        response_model=ClientListResponse,
        summary="List OpenVPN client certificates",
        description="Returns all certificates recorded in the EasyRSA PKI (`ovpn_listclients`), optionally filtered by status or username substring.",
        responses={**COMMON_AUTH_RESPONSES, 500: {"model": ErrorResponse, "description": "PKI read failure."}},
    )
    def list_clients(
        status_filter: Optional[ClientStatus] = Query(
            default=None,
            alias="status",
            description="Filter results by certificate status (`VALID`, `REVOKED`, or `EXPIRED`).",
        ),
        search: Optional[str] = Query(
            default=None,
            description="Case-insensitive substring filter applied to client usernames.",
            examples=["maria"],
        ),
        _auth: str = Depends(require_api_key),
        svc: OpenVPNService = Depends(get_service),
    ) -> ClientListResponse:
        return svc.list_clients(status=status_filter, search=search)

    @application.get(
        "/clients/{username}",
        tags=["Clients"],
        response_model=ClientDetailResponse,
        summary="Inspect a single OpenVPN client",
        description="Returns the effective status (`VALID` > `EXPIRED` > `REVOKED`) and full certificate history for one username.",
        responses={
            **COMMON_AUTH_RESPONSES,
            404: {"model": ErrorResponse, "description": "Client does not exist in PKI."},
        },
    )
    def get_client(
        username: str = PathParam(..., description="Client username (e.g., `maria.silva`).", examples=["maria.silva"]),
        _auth: str = Depends(require_api_key),
        svc: OpenVPNService = Depends(get_service),
    ) -> ClientDetailResponse:
        return svc.get_client_detail(username)

    @application.post(
        "/clients",
        tags=["Clients"],
        response_model=ClientCreateResponse,
        status_code=status.HTTP_201_CREATED,
        summary="Create a new OpenVPN client (`first.lastname`) with a random password",
        description=(
            "Creates a password-protected OpenVPN client certificate using EasyRSA under an exclusive PKI lock.\n\n"
            "- Only accepts lowercase **`first.lastname`** usernames.\n"
            "- Always generates a cryptographically secure random password (ambiguity-free).\n"
            "- Returns both the generated `password` and the complete inline `ovpn_content` ready to save or email."
        ),
        responses={
            **COMMON_AUTH_RESPONSES,
            400: {"model": ErrorResponse, "description": "Invalid or missing CA passphrase."},
            409: {"model": ErrorResponse, "description": "Client already exists in PKI (use `/recreate` to rotate)."},
            422: {"model": ErrorResponse, "description": "Validation error (username must match `first.lastname`)."},
            500: {"model": ErrorResponse, "description": "EasyRSA execution error."},
        },
    )
    def create_client(
        payload: ClientCreateRequest,
        _auth: str = Depends(require_api_key),
        ca_pass: Optional[str] = Depends(resolve_ca_passphrase),
        svc: OpenVPNService = Depends(get_service),
    ) -> ClientCreateResponse:
        return svc.create_client(
            username=payload.username,
            password_length=payload.password_length,
            ca_passphrase=ca_pass,
        )

    @application.get(
        "/clients/{username}/ovpn",
        tags=["Clients"],
        response_class=PlainTextResponse,
        summary="Download an existing client's `.ovpn` profile",
        description="Exports and streams `<username>.ovpn` directly via `ovpn_getclient` with `Content-Disposition: attachment`.",
        responses={
            **COMMON_AUTH_RESPONSES,
            200: {
                "content": {"application/x-openvpn-profile": {"example": "client\nnobind\ndev tun\n..."}},
                "description": "Raw `.ovpn` profile file.",
            },
            404: {"model": ErrorResponse, "description": "Client not found in PKI."},
        },
    )
    def download_ovpn(
        username: str = PathParam(..., description="Existing client username.", examples=["maria.silva"]),
        _auth: str = Depends(require_api_key),
        svc: OpenVPNService = Depends(get_service),
    ) -> PlainTextResponse:
        content = svc.get_ovpn(username)
        return PlainTextResponse(
            content=content,
            media_type="application/x-openvpn-profile",
            headers={"Content-Disposition": f'attachment; filename="{username}.ovpn"'},
        )

    @application.post(
        "/clients/{username}/recreate",
        tags=["Clients"],
        response_model=ClientRecreateResponse,
        summary="Recreate a client VPN (revoke old cert + issue fresh `.ovpn` and random password)",
        description=(
            "Use this endpoint when a user forgets their VPN passphrase or loses their `.ovpn` file:\n\n"
            "1. If the user currently has a `VALID` certificate, it is revoked (`ovpn_revokeclient <user> remove`) and `crl.pem` is updated.\n"
            "2. Any residual PKI files (`reqs`/`private`/`issued`) are cleaned.\n"
            "3. A brand-new certificate is issued with a newly generated random password and returned with its `.ovpn` profile."
        ),
        responses={
            **COMMON_AUTH_RESPONSES,
            400: {"model": ErrorResponse, "description": "Invalid or missing CA passphrase."},
            422: {"model": ErrorResponse, "description": "Invalid username format (`first.lastname`)."},
            500: {"model": ErrorResponse, "description": "EasyRSA revocation or signing error."},
        },
    )
    def recreate_client(
        username: str = PathParam(..., description="Username (`first.lastname`) to rotate.", examples=["maria.silva"]),
        payload: Optional[ClientRecreateRequest] = None,
        _auth: str = Depends(require_api_key),
        ca_pass: Optional[str] = Depends(resolve_ca_passphrase),
        svc: OpenVPNService = Depends(get_service),
    ) -> ClientRecreateResponse:
        req = payload or ClientRecreateRequest()
        return svc.recreate_client(
            username=username,
            password_length=req.password_length,
            ca_passphrase=ca_pass,
        )

    @application.delete(
        "/clients/{username}",
        tags=["Clients"],
        response_model=RevokeResponse,
        summary="Revoke an OpenVPN client certificate",
        description="Revokes the client certificate in EasyRSA, updates `crl.pem`, and optionally deletes `.crt`/`.key`/`.req` files.",
        responses={
            **COMMON_AUTH_RESPONSES,
            404: {"model": ErrorResponse, "description": "Client not found in PKI."},
            500: {"model": ErrorResponse, "description": "EasyRSA revocation failure."},
        },
    )
    def revoke_client(
        username: str = PathParam(..., description="Client username to revoke.", examples=["maria.silva"]),
        remove: bool = Query(
            default=True,
            description="When `true` (default), delete `.crt`, `.key`, and `.req` files from PKI after revoking.",
        ),
        _auth: str = Depends(require_api_key),
        ca_pass: Optional[str] = Depends(resolve_ca_passphrase),
        svc: OpenVPNService = Depends(get_service),
    ) -> RevokeResponse:
        return svc.revoke_client(username=username, remove=remove, ca_passphrase=ca_pass)

    @application.post(
        "/clients/batch",
        tags=["Batch Operations"],
        response_model=BatchCreateResponse,
        summary="Batch-create multiple OpenVPN clients with unique random passwords",
        description=(
            "Sequentially provisions up to 200 `first.lastname` users under one exclusive PKI lock.\n\n"
            "- Each created user receives an independent cryptographically random password and inline `.ovpn`.\n"
            "- Existing `VALID` users are skipped by default (`skip_existing=true`), and `REVOKED` users are skipped unless `recreate_revoked=true`."
        ),
        responses={
            **COMMON_AUTH_RESPONSES,
            400: {"model": ErrorResponse, "description": "Invalid or missing CA passphrase."},
            422: {"model": ErrorResponse, "description": "Invalid batch request payload."},
        },
    )
    def create_batch(
        payload: BatchCreateRequest,
        _auth: str = Depends(require_api_key),
        ca_pass: Optional[str] = Depends(resolve_ca_passphrase),
        svc: OpenVPNService = Depends(get_service),
    ) -> BatchCreateResponse:
        return svc.create_batch(
            usernames=payload.usernames,
            password_length=payload.password_length,
            skip_existing=payload.skip_existing,
            recreate_revoked=payload.recreate_revoked,
            ca_passphrase=ca_pass,
        )

    @application.post(
        "/backups",
        tags=["Backups"],
        response_model=BackupRecord,
        status_code=status.HTTP_201_CREATED,
        summary="Create a PKI/config backup archive",
        description="Archives `/etc/openvpn` into a timestamped `.tar.gz` under `/backups` with a companion `.json` SHA256 metadata file (`chmod 0600`).",
        responses={
            **COMMON_AUTH_RESPONSES,
            500: {"model": ErrorResponse, "description": "Backup archive creation failed."},
        },
    )
    def create_backup(
        _auth: str = Depends(require_api_key),
        svc: OpenVPNService = Depends(get_service),
    ) -> BackupRecord:
        return svc.create_backup()

    @application.get(
        "/backups",
        tags=["Backups"],
        response_model=BackupListResponse,
        summary="List available PKI backup archives",
        description="Lists all `openvpn-backup-*.tar.gz` archives stored in `/backups` with sizes, timestamps, and SHA256 checksums.",
        responses={**COMMON_AUTH_RESPONSES},
    )
    def list_backups(
        _auth: str = Depends(require_api_key),
        svc: OpenVPNService = Depends(get_service),
    ) -> BackupListResponse:
        return svc.list_backups()

    return application


app = create_app()
