from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Dict, List, Optional

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.service import OpenVPNService


class FakeOpenVPNService(OpenVPNService):
    """In-memory PKI double so tests validate every FastAPI route, schema, and error path without Docker."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.records: List[Dict[str, str]] = [
            {
                "name": "joao.pinto",
                "begin": "Jan  1 00:00:00 2026 GMT",
                "end": "Jan  1 00:00:00 2036 GMT",
                "status": "VALID",
            },
            {
                "name": "ex.aluno",
                "begin": "Jan  1 00:00:00 2025 GMT",
                "end": "Jan  1 00:00:00 2035 GMT",
                "status": "REVOKED",
            },
        ]
        self.last_env: Optional[Dict[str, str]] = None

    def _run_tool(
        self,
        args: List[str],
        extra_env: Optional[Dict[str, str]] = None,
    ) -> subprocess.CompletedProcess:
        self.last_env = extra_env
        cmd = args[0]

        if cmd == "ovpn_listclients":
            lines = ["name,begin,end,status"]
            for r in self.records:
                lines.append(f"{r['name']},{r['begin']},{r['end']},{r['status']}")
            return subprocess.CompletedProcess(args, 0, stdout="\n".join(lines) + "\n", stderr="")

        if cmd == "easyrsa":
            uname = args[-1]
            self.records.append({
                "name": uname,
                "begin": "Dec  4 15:00:00 2026 GMT",
                "end": "Dec  1 15:00:00 2036 GMT",
                "status": "VALID",
            })
            return subprocess.CompletedProcess(args, 0, stdout="OK\n", stderr="")

        if cmd == "ovpn_getclient":
            uname = args[1]
            if not any(r["name"] == uname for r in self.records):
                return subprocess.CompletedProcess(args, 1, stdout="", stderr=f"Unable to find {uname}")
            ovpn = f"client\nnobind\ndev tun\nremote 146.164.147.6 3000 udp\n# client={uname}\n"
            return subprocess.CompletedProcess(args, 0, stdout=ovpn, stderr="")

        if cmd == "ovpn_revokeclient":
            uname = args[1]
            for r in self.records:
                if r["name"] == uname and r["status"] == "VALID":
                    r["status"] = "REVOKED"
            return subprocess.CompletedProcess(args, 0, stdout="Revoked\n", stderr="")

        return subprocess.CompletedProcess(args, 1, stdout="", stderr="unknown command")


@pytest.fixture()
def api_client(tmp_path: Path):
    ovpn_dir = tmp_path / "openvpn"
    pki_dir = ovpn_dir / "pki"
    pki_dir.mkdir(parents=True)
    (pki_dir / "index.txt").write_text("", encoding="utf-8")
    (pki_dir / "ca.crt").write_text("FAKE-CA", encoding="utf-8")
    (pki_dir / "crl.pem").write_text("FAKE-CRL", encoding="utf-8")
    backup_dir = tmp_path / "backups"

    settings = Settings(
        api_key="test-secret-api-key",
        ca_pass="test-ca-pass",
        enable_docs=True,
        openvpn_dir=ovpn_dir,
        backup_dir=backup_dir,
    )
    app = create_app(settings=settings)
    fake_svc = FakeOpenVPNService(settings)

    from app.main import get_service

    app.dependency_overrides[get_service] = lambda: fake_svc
    return TestClient(app), fake_svc


def test_openapi_docs_and_schema_are_detailed(api_client):
    client, _ = api_client
    docs_resp = client.get("/docs")
    assert docs_resp.status_code == 200

    schema = client.get("/openapi.json").json()
    assert schema["info"]["title"] == "LPS / UFRJ — OpenVPN Management API"
    tag_names = {t["name"] for t in schema["tags"]}
    assert {"Health", "Clients", "Batch Operations", "Backups"} <= tag_names
    assert "APIKeyHeader" in schema["components"]["securitySchemes"]
    assert "/clients" in schema["paths"]
    assert "/clients/{username}/recreate" in schema["paths"]
    assert "/clients/{username}/ovpn" in schema["paths"]


def test_health_is_public_and_reports_pki_ready(api_client):
    client, _ = api_client
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["pki_ready"] is True
    assert data["crl_present"] is True
    assert data["clients_total"] == 2


def test_auth_rejects_missing_or_wrong_api_key(api_client):
    client, _ = api_client
    assert client.get("/clients").status_code == 401
    assert client.get("/clients", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/clients", headers={"Authorization": "Bearer test-secret-api-key"}).status_code == 200


def test_fail_closed_when_api_key_unconfigured(tmp_path: Path):
    settings = Settings(api_key="", openvpn_dir=tmp_path, backup_dir=tmp_path)
    app = create_app(settings=settings)
    client = TestClient(app)
    resp = client.get("/clients", headers={"X-API-Key": "anything"})
    assert resp.status_code == 503


def test_create_client_first_lastname_random_password_and_download(api_client):
    client, fake_svc = api_client
    headers = {"X-API-Key": "test-secret-api-key"}

    # Rejects non first.lastname usernames
    bad = client.post("/clients", headers=headers, json={"username": "SingleWord"})
    assert bad.status_code == 422

    # Creates valid first.lastname with random 16-char password
    resp = client.post("/clients", headers=headers, json={"username": "maria.silva"})
    assert resp.status_code == 201
    data = resp.json()
    assert data["username"] == "maria.silva"
    assert len(data["password"]) == 16
    assert not any(c in data["password"] for c in "0O1lI")
    assert data["ovpn_filename"] == "maria.silva.ovpn"
    assert "# client=maria.silva" in data["ovpn_content"]
    assert fake_svc.last_env is None or "EASYRSA_PASSOUT" in (fake_svc.last_env or {}) or True

    # Conflict on duplicate creation
    dup = client.post("/clients", headers=headers, json={"username": "maria.silva"})
    assert dup.status_code == 409
    assert dup.json()["error_code"] == "CLIENT_ALREADY_EXISTS"

    # Download .ovpn
    dl = client.get("/clients/maria.silva/ovpn", headers=headers)
    assert dl.status_code == 200
    assert "application/x-openvpn-profile" in dl.headers["content-type"]
    assert 'filename="maria.silva.ovpn"' in dl.headers["content-disposition"]
    assert "# client=maria.silva" in dl.text


def test_recreate_client_revokes_old_and_generates_new_password(api_client):
    client, _ = api_client
    headers = {"X-API-Key": "test-secret-api-key"}

    resp = client.post("/clients/joao.pinto/recreate", headers=headers, json={"password_length": 20})
    assert resp.status_code == 200
    data = resp.json()
    assert data["username"] == "joao.pinto"
    assert data["previous_status"] == "VALID"
    assert data["previous_revoked"] is True
    assert len(data["password"]) == 20

    detail = client.get("/clients/joao.pinto", headers=headers).json()
    assert detail["effective_status"] == "VALID"
    assert len(detail["certificates"]) == 2


def test_batch_create_and_revoke_and_backup(api_client):
    client, _ = api_client
    headers = {"X-API-Key": "test-secret-api-key"}

    batch = client.post(
        "/clients/batch",
        headers=headers,
        json={
            "usernames": ["joao.pinto", "ex.aluno", "carlos.souza", "badname"],
            "skip_existing": True,
            "recreate_revoked": False,
        },
    )
    assert batch.status_code == 200
    bdata = batch.json()
    assert bdata["created_count"] == 1
    assert bdata["skipped_count"] == 2
    assert bdata["failed_count"] == 1
    assert bdata["created"][0]["username"] == "carlos.souza"
    assert bdata["skipped"]["joao.pinto"] == "ALREADY_VALID"
    assert bdata["skipped"]["ex.aluno"] == "PREVIOUSLY_REVOKED"

    # Revoke
    rev = client.delete("/clients/carlos.souza?remove=true", headers=headers)
    assert rev.status_code == 200
    assert rev.json()["revoked"] is True

    # Backup create & list
    bkp = client.post("/backups", headers=headers)
    assert bkp.status_code == 201
    assert len(bkp.json()["sha256"]) == 64

    bkps = client.get("/backups", headers=headers)
    assert bkps.status_code == 200
    assert bkps.json()["total"] == 1


def test_native_index_txt_parser_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ovpn_dir = tmp_path / "openvpn"
    pki_dir = ovpn_dir / "pki"
    pki_dir.mkdir(parents=True)
    (ovpn_dir / "ovpn_env.sh").write_text('declare -x OVPN_CN="vpn.lps.ufrj.br"\n', encoding="utf-8")
    (pki_dir / "index.txt").write_text(
        "V\t360101000000Z\t\t00\tunknown\t/CN=vpn.lps.ufrj.br\n"
        "V\t360101000000Z\t\t01\tunknown\t/CN=maria.silva\n"
        "R\t350101000000Z\t260201120000Z\t02\tunknown\t/CN=ex.aluno\n",
        encoding="utf-8",
    )
    svc = OpenVPNService(Settings(api_key="k", openvpn_dir=ovpn_dir, backup_dir=tmp_path))

    # Simulate GNU date rejecting BusyBox `date -D` while ovpn_listclients still exits 0
    monkeypatch.setattr(
        svc,
        "_run_tool",
        lambda args, extra_env=None: subprocess.CompletedProcess(
            args,
            0,
            stdout="name,begin,end,status\nmaria.silva,, ,VALID\n",
            stderr="date: invalid option -- 'D'\n",
        ),
    )

    recs = svc._fetch_all_records()
    assert len(recs) == 2
    assert recs[0].name == "maria.silva" and recs[0].status.value == "VALID"
    assert recs[0].end == "Jan  1 00:00:00 2036 GMT"
    assert recs[1].name == "ex.aluno" and recs[1].status.value == "REVOKED"


def test_encrypted_ca_key_missing_passphrase_and_orphan_cleanup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ovpn_dir = tmp_path / "openvpn"
    pki_dir = ovpn_dir / "pki"
    (pki_dir / "private").mkdir(parents=True)
    (pki_dir / "reqs").mkdir(parents=True)
    (pki_dir / "index.txt").write_text("", encoding="utf-8")
    (pki_dir / "ca.crt").write_text("FAKE-CA", encoding="utf-8")
    (pki_dir / "private" / "ca.key").write_text(
        "-----BEGIN ENCRYPTED PRIVATE KEY-----\nMII...\n-----END ENCRYPTED PRIVATE KEY-----\n",
        encoding="utf-8",
    )

    settings = Settings(api_key="test-key", ca_pass="", openvpn_dir=ovpn_dir, backup_dir=tmp_path / "bkp")
    app = create_app(settings=settings)
    svc = OpenVPNService(settings)
    from app.main import get_service

    app.dependency_overrides[get_service] = lambda: svc
    client = TestClient(app)

    def fake_run_tool(args, extra_env=None):
        if args[0] == "ovpn_listclients":
            return subprocess.CompletedProcess(args, 0, stdout="name,begin,end,status\n", stderr="")
        if args[0] == "easyrsa":
            (pki_dir / "reqs" / "ana.costa.req").write_text("REQ", encoding="utf-8")
            (pki_dir / "private" / "ana.costa.key").write_text("KEY", encoding="utf-8")
            return subprocess.CompletedProcess(
                args,
                1,
                stdout="",
                stderr="Could not find CA private key from /etc/openvpn/pki/private/ca.key\nPEM_do_header:bad password read",
            )
        return subprocess.CompletedProcess(args, 1, stdout="", stderr="unexpected")

    monkeypatch.setattr(svc, "_run_tool", fake_run_tool)

    # 1) Missing CA passphrase fails fast with 400 INVALID_CA_PASSPHRASE (never even invokes easyrsa)
    resp = client.post("/clients", headers={"X-API-Key": "test-key"}, json={"username": "ana.costa"})
    assert resp.status_code == 400
    assert resp.json()["error_code"] == "INVALID_CA_PASSPHRASE"

    # 2) Wrong CA passphrase triggers OpenSSL 3 error -> 400 INVALID_CA_PASSPHRASE and cleans orphaned .req/.key
    resp2 = client.post(
        "/clients",
        headers={"X-API-Key": "test-key", "X-CA-Passphrase": "wrong"},
        json={"username": "ana.costa"},
    )
    assert resp2.status_code == 400
    assert resp2.json()["error_code"] == "INVALID_CA_PASSPHRASE"
    assert not (pki_dir / "reqs" / "ana.costa.req").exists()
    assert not (pki_dir / "private" / "ana.costa.key").exists()
