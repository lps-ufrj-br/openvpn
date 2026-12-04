from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class ClientStatus(str, Enum):
    VALID = "VALID"
    REVOKED = "REVOKED"
    EXPIRED = "EXPIRED"


class HealthResponse(BaseModel):
    status: str
    pki_ready: bool
    crl_present: bool = False
    pki_dir: str
    clients_total: int = 0
    by_status: Dict[str, int] = Field(default_factory=dict)


class ClientRecord(BaseModel):
    name: str
    begin: str
    end: str
    status: ClientStatus


class ClientListResponse(BaseModel):
    generated_at: datetime
    total: int
    by_status: Dict[str, int] = Field(default_factory=dict)
    clients: List[ClientRecord] = Field(default_factory=list)


class ClientDetailResponse(BaseModel):
    username: str
    effective_status: ClientStatus
    certificates: List[ClientRecord] = Field(default_factory=list)


class ClientCreateResponse(BaseModel):
    username: str
    password: str
    ovpn_filename: str
    ovpn_content: str
    created_at: datetime


class ClientRecreateResponse(ClientCreateResponse):
    previous_status: Optional[str] = None
    previous_revoked: bool = False


class BatchCreateResponse(BaseModel):
    generated_at: datetime
    created_count: int
    skipped_count: int
    failed_count: int
    created: List[ClientCreateResponse] = Field(default_factory=list)
    skipped: Dict[str, str] = Field(default_factory=dict)
    failed: Dict[str, str] = Field(default_factory=dict)


class RevokeResponse(BaseModel):
    username: str
    revoked: bool
    removed_files: bool
    timestamp: datetime


class BackupRecord(BaseModel):
    archive: str
    filename: str
    size_bytes: int
    sha256: Optional[str] = None
    created_at: str


class BackupListResponse(BaseModel):
    backup_dir: str
    total: int
    backups: List[BackupRecord] = Field(default_factory=list)
