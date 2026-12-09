from __future__ import annotations

import hmac
from typing import Optional

from fastapi import Depends, Header, HTTPException, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings

api_key_header_scheme = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="Static API key configured via `OPENVPN_API_KEY` on the server.",
)
bearer_scheme = HTTPBearer(
    auto_error=False,
    description="Alternative `Authorization: Bearer <OPENVPN_API_KEY>` header.",
)


def require_api_key(
    api_key_header: Optional[str] = Security(api_key_header_scheme),
    bearer_creds: Optional[HTTPAuthorizationCredentials] = Security(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> str:
    """Validate X-API-Key or Authorization: Bearer token using constant-time comparison."""
    expected = settings.api_key
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Server misconfiguration: OPENVPN_API_KEY is not configured (fail-closed).",
        )

    provided = api_key_header or (bearer_creds.credentials if bearer_creds else None)
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key. Provide a valid X-API-Key or Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return provided


def resolve_ca_passphrase(
    x_ca_passphrase: Optional[str] = Header(
        default=None,
        alias="X-CA-Passphrase",
        description="Optional EasyRSA CA passphrase override (falls back to server `OPENVPN_CA_PASS` when omitted).",
    ),
    settings: Settings = Depends(get_settings),
) -> Optional[str]:
    if x_ca_passphrase is not None and x_ca_passphrase != "":
        return x_ca_passphrase
    return settings.ca_pass or None
