from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, Field


class Settings(BaseModel):
    api_key: str = Field(default="")
    ca_pass: str = Field(default="")
    enable_docs: bool = Field(default=True)
    openvpn_dir: Path = Field(default=Path("/etc/openvpn"))
    backup_dir: Path = Field(default=Path("/backups"))
    app_version: str = Field(default="1.0.0")

    @classmethod
    def from_env(cls) -> Settings:
        docs_raw = os.environ.get("OPENVPN_API_DOCS", "true").strip().lower()
        return cls(
            api_key=os.environ.get("OPENVPN_API_KEY", "").strip(),
            ca_pass=os.environ.get("OPENVPN_CA_PASS", ""),
            enable_docs=docs_raw in ("1", "true", "yes", "on"),
            openvpn_dir=Path(os.environ.get("OPENVPN_DIR", "/etc/openvpn")),
            backup_dir=Path(os.environ.get("OPENVPN_BACKUP_DIR", "/backups")),
        )


def get_settings() -> Settings:
    return Settings.from_env()
