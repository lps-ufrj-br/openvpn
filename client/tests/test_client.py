from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from unittest.mock import patch

import httpx
from typer.testing import CliRunner

from openvpn_client import OpenVPNAPIError, OpenVPNClient
from openvpn_client.cli import app


def _make_mock_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "pki_ready": True,
                    "crl_present": True,
                    "pki_dir": "/etc/openvpn/pki",
                    "clients_total": 1,
                    "by_status": {"VALID": 1},
                },
            )
        if request.headers.get("X-API-Key") != "secret-key":
            return httpx.Response(401, json={"error_code": "UNAUTHORIZED", "detail": "Invalid API key"})

        if request.url.path == "/clients" and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "generated_at": "2026-12-04T15:00:00Z",
                    "total": 1,
                    "by_status": {"VALID": 1},
                    "clients": [
                        {
                            "name": "maria.silva",
                            "begin": "Dec  4 15:00:00 2026 GMT",
                            "end": "Dec  1 15:00:00 2036 GMT",
                            "status": "VALID",
                        }
                    ],
                },
            )

        if request.url.path == "/clients" and request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            uname = body["username"]
            return httpx.Response(
                201,
                json={
                    "username": uname,
                    "password": "Kx9m4pQv7nRw2bHt",
                    "ovpn_filename": f"{uname}.ovpn",
                    "ovpn_content": f"client\ndev tun\n# {uname}\n",
                    "created_at": "2026-12-04T15:00:00Z",
                },
            )

        if request.url.path == "/clients/maria.silva/recreate" and request.method == "POST":
            return httpx.Response(
                200,
                json={
                    "username": "maria.silva",
                    "password": "Nw7p2kLm9xQz4rBv",
                    "ovpn_filename": "maria.silva.ovpn",
                    "ovpn_content": "client\ndev tun\n# recreated\n",
                    "created_at": "2026-12-04T15:10:00Z",
                    "previous_status": "VALID",
                    "previous_revoked": True,
                },
            )

        if request.url.path == "/clients/maria.silva/ovpn" and request.method == "GET":
            return httpx.Response(200, text="client\ndev tun\n# downloaded\n")

        if request.url.path == "/clients/maria.silva" and request.method == "DELETE":
            return httpx.Response(
                200,
                json={
                    "username": "maria.silva",
                    "revoked": True,
                    "removed_files": True,
                    "timestamp": "2026-12-04T15:15:00Z",
                },
            )

        return httpx.Response(404, json={"error_code": "NOT_FOUND", "detail": "Not found"})

    return httpx.MockTransport(handler)


def test_sdk_create_recreate_download_and_revoke(tmp_path: Path):
    transport = _make_mock_transport()
    with OpenVPNClient(base_url="http://testserver", api_key="secret-key", transport=transport) as vpn:
        h = vpn.health()
        assert h.status == "ok" and h.pki_ready is True

        ovpn_path = tmp_path / "maria.silva.ovpn"
        created = vpn.create_client("maria.silva", save_to=ovpn_path)
        assert created.password == "Kx9m4pQv7nRw2bHt"
        assert ovpn_path.is_file()
        assert stat.S_IMODE(os.stat(ovpn_path).st_mode) == 0o600

        recreated = vpn.recreate_client("maria.silva", save_to=ovpn_path)
        assert recreated.previous_revoked is True
        assert recreated.password == "Nw7p2kLm9xQz4rBv"
        assert "# recreated" in ovpn_path.read_text(encoding="utf-8")

        dl_path = vpn.download_ovpn("maria.silva", tmp_path / "dl.ovpn")
        assert "# downloaded" in dl_path.read_text(encoding="utf-8")

        rev = vpn.revoke_client("maria.silva", remove=True)
        assert rev.revoked is True


def test_sdk_raises_typed_api_error_on_401():
    transport = _make_mock_transport()
    with OpenVPNClient(base_url="http://testserver", api_key="bad-key", transport=transport) as vpn:
        try:
            vpn.list_clients()
            assert False, "Expected OpenVPNAPIError"
        except OpenVPNAPIError as exc:
            assert exc.status_code == 401
            assert exc.error_code == "UNAUTHORIZED"


def test_typer_cli_commands_via_rest(tmp_path: Path):
    runner = CliRunner()
    transport = _make_mock_transport()

    def fake_build_client(url, api_key, ca_password, insecure):
        return OpenVPNClient(base_url="http://testserver", api_key="secret-key", transport=transport)

    with patch("openvpn_client.cli._build_client", side_effect=fake_build_client):
        r_health = runner.invoke(app, ["health"])
        assert r_health.exit_code == 0 and "OK" in r_health.stdout

        r_list = runner.invoke(app, ["list", "--csv"])
        assert r_list.exit_code == 0 and "maria.silva" in r_list.stdout

        r_create = runner.invoke(app, ["create", "maria.silva", "-d", str(tmp_path)])
        assert r_create.exit_code == 0
        assert "Kx9m4pQv7nRw2bHt" in r_create.stdout
        assert (tmp_path / "maria.silva.ovpn").is_file()

        r_recreate = runner.invoke(app, ["recreate", "maria.silva", "-d", str(tmp_path), "--force"])
        assert r_recreate.exit_code == 0
        assert "Nw7p2kLm9xQz4rBv" in r_recreate.stdout
