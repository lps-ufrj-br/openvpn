from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Optional

import typer
from pydantic import BaseModel, Field
from rich.console import Console
from rich.table import Table

from openvpn_api.client import OpenVPNAPIError, OpenVPNClient, load_env_file_defaults

app = typer.Typer(
    name="vpn-backup",
    help="Backup (REST API or local) and restore the OpenVPN PKI & configuration volume.",
    context_settings={"help_option_names": ["-h", "--help"]},
    no_args_is_help=True,
    add_completion=False,
)
console = Console()
err_console = Console(stderr=True)

_ENV_DEFAULTS = load_env_file_defaults()
DEFAULT_VOLUME_DIR = Path(
    os.environ.get("OPENVPN_VOLUME_DIR", _ENV_DEFAULTS.get("OPENVPN_VOLUME_DIR", "/mnt/market_place/volumes/openvpn"))
)
DEFAULT_BACKUP_DIR = Path(
    os.environ.get("OPENVPN_BACKUP_DIR", _ENV_DEFAULTS.get("OPENVPN_BACKUP_DIR", "/mnt/market_place/backups/openvpn"))
)
DEFAULT_COMPOSE_PATHS: List[Path] = [
    Path("server/docker-compose.yaml"),
    Path("../server/docker-compose.yaml"),
    Path("/etc/lps-openvpn/docker-compose.yaml"),
]


class BackupMetadata(BaseModel):
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    source_dir: str
    archive: str
    size_bytes: int
    sha256: str


def _dump_json(model: Any) -> str:
    if hasattr(model, "model_dump"):
        return json.dumps(model.model_dump(mode="json"), indent=2)
    return json.dumps(model, indent=2)


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_compose_cmd() -> List[str]:
    if shutil.which("docker"):
        res = subprocess.run(["docker", "compose", "version"], capture_output=True, text=True)
        if res.returncode == 0:
            return ["docker", "compose"]
    if shutil.which("docker-compose"):
        return ["docker-compose"]
    return []


def resolve_compose_file(explicit: Optional[str]) -> Optional[Path]:
    if explicit:
        p = Path(explicit)
        return p.resolve() if p.is_file() else None
    for candidate in DEFAULT_COMPOSE_PATHS:
        if candidate.is_file():
            return candidate.resolve()
    return None


@app.command("dump")
def dump_backup(
    local: bool = typer.Option(False, "--local", help="Archive volume directly on local filesystem instead of calling REST API"),
    source_dir: Path = typer.Option(DEFAULT_VOLUME_DIR, "-s", "--source-dir", help="Local volume dir (used with --local)"),
    output_dir: Path = typer.Option(DEFAULT_BACKUP_DIR, "-o", "--output-dir", help="Local backup dir (used with --local)"),
    as_json: bool = typer.Option(False, "--json", help="Output backup metadata as JSON"),
    url: Optional[str] = typer.Option(None, "--url", help="OpenVPN API base URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="API key"),
    insecure: bool = typer.Option(False, "--insecure", help="Skip TLS verification"),
) -> None:
    """Create a timestamped tar.gz backup with SHA256 checksum (via REST API by default, or --local)."""
    if not local:
        try:
            with OpenVPNClient.from_env(base_url=url, api_key=api_key, verify_ssl=not insecure) as client:
                rec = client.create_backup()
            if as_json:
                print(_dump_json(rec))
            else:
                console.print(f"[bold green]✔[/bold green] Backup created via REST API -> [cyan]{rec.archive}[/cyan]")
                console.print(f"  Size   : {rec.size_bytes:,} bytes")
                console.print(f"  SHA256 : [yellow]{rec.sha256}[/yellow]")
            return
        except OpenVPNAPIError as exc:
            err_console.print(f"[bold red]API Error ({exc.status_code} {exc.error_code}):[/bold red] {exc.detail}")
            raise typer.Exit(code=1)
        except Exception as exc:
            err_console.print(f"[bold yellow]Notice:[/bold yellow] REST API unavailable ({exc}); use --local for direct filesystem backup.")
            raise typer.Exit(code=1)

    if not source_dir.is_dir():
        err_console.print(f"[bold red]Error:[/bold red] OpenVPN volume directory not found: {source_dir}")
        raise typer.Exit(code=1)

    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    archive_path = output_dir / f"openvpn-backup-{stamp}.tar.gz"
    meta_path = archive_path.with_suffix(".json")

    with tarfile.open(archive_path, "w:gz") as tar:
        tar.add(source_dir, arcname=source_dir.name)
    os.chmod(archive_path, 0o600)

    meta = BackupMetadata(
        source_dir=str(source_dir.resolve()),
        archive=str(archive_path.resolve()),
        size_bytes=archive_path.stat().st_size,
        sha256=compute_sha256(archive_path),
    )
    meta_path.write_text(_dump_json(meta) + "\n", encoding="utf-8")
    os.chmod(meta_path, 0o600)

    if as_json:
        print(_dump_json(meta))
    else:
        console.print(f"[bold green]✔[/bold green] Local backup created -> [cyan]{archive_path}[/cyan]")
        console.print(f"  Size   : {meta.size_bytes:,} bytes")
        console.print(f"  SHA256 : [yellow]{meta.sha256}[/yellow]")


@app.command("list")
def list_backups(
    local: bool = typer.Option(False, "--local", help="List directly from local filesystem instead of REST API"),
    backup_dir: Path = typer.Option(DEFAULT_BACKUP_DIR, "-d", "--backup-dir", help="Local backup dir (used with --local)"),
    as_json: bool = typer.Option(False, "--json", help="Output as JSON"),
    url: Optional[str] = typer.Option(None, "--url", help="OpenVPN API base URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="API key"),
    insecure: bool = typer.Option(False, "--insecure", help="Skip TLS verification"),
) -> None:
    """List available OpenVPN backup archives."""
    if not local:
        try:
            with OpenVPNClient.from_env(base_url=url, api_key=api_key, verify_ssl=not insecure) as client:
                res = client.list_backups()
            if as_json:
                print(_dump_json(res))
                return
            if not res.backups:
                console.print(f"[yellow]No backups found in {res.backup_dir}.[/yellow]")
                return
            table = Table(title=f"OpenVPN Backups ({res.backup_dir})")
            table.add_column("Archive", style="cyan bold")
            table.add_column("Size", justify="right", style="white")
            table.add_column("Created (UTC)", style="green")
            table.add_column("SHA256", style="dim")
            for b in res.backups:
                table.add_row(b.filename, f"{b.size_bytes:,} B", b.created_at, (b.sha256 or "-")[:16] + ("…" if b.sha256 else ""))
            console.print(table)
            return
        except Exception as exc:
            err_console.print(f"[bold red]Error querying REST API:[/bold red] {exc} (try --local)")
            raise typer.Exit(code=1)

    if not backup_dir.is_dir():
        console.print(f"[yellow]Backup directory does not exist: {backup_dir}[/yellow]")
        return

    archives = sorted(backup_dir.glob("openvpn-backup-*.tar.gz"), reverse=True)
    if as_json:
        print(json.dumps([str(a) for a in archives], indent=2))
        return
    table = Table(title=f"Local OpenVPN Backups ({backup_dir})")
    table.add_column("Archive", style="cyan bold")
    table.add_column("Size", justify="right")
    for a in archives:
        table.add_row(a.name, f"{a.stat().st_size:,} B")
    console.print(table)


@app.command("restore")
def restore_backup(
    archive: Path = typer.Argument(..., help="Path to openvpn-backup-*.tar.gz archive"),
    target_dir: Path = typer.Option(DEFAULT_VOLUME_DIR, "-t", "--target-dir", help="Target OpenVPN volume directory"),
    compose_file: Optional[str] = typer.Option(None, "-c", "--compose-file", help="Path to docker-compose.yaml"),
    no_restart: bool = typer.Option(False, "--no-restart", help="Do not stop/start OpenVPN containers during restore"),
    force: bool = typer.Option(False, "-f", "--force", help="Skip confirmation prompt"),
) -> None:
    """Restore an OpenVPN volume locally from a tar.gz backup archive (with SHA256 verification)."""
    if os.geteuid() != 0:
        err_console.print("[bold red]Error:[/bold red] restore must be executed as root (or via sudo).")
        raise typer.Exit(code=1)

    if not archive.is_file():
        err_console.print(f"[bold red]Error:[/bold red] Backup archive not found: {archive}")
        raise typer.Exit(code=1)

    meta_path = archive.with_suffix(".json")
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        expected_sha = meta.get("sha256")
        if expected_sha:
            actual_sha = compute_sha256(archive)
            if actual_sha != expected_sha:
                err_console.print(f"[bold red]Checksum mismatch![/bold red] Expected {expected_sha}, got {actual_sha}")
                raise typer.Exit(code=1)
            console.print("[bold green]✔[/bold green] SHA256 integrity verified.")

    if not force:
        if not typer.confirm(f"Restore '{archive.name}' into '{target_dir}' (moves current dir aside)?"):
            console.print("[yellow]Aborted.[/yellow]")
            raise typer.Exit(code=0)

    compose_cmd = detect_compose_cmd()
    cf = resolve_compose_file(compose_file)
    if not no_restart and compose_cmd and cf:
        console.print("[bold blue]Stopping OpenVPN containers...[/bold blue]")
        subprocess.run(compose_cmd + ["-f", str(cf), "down"], check=False)

    if target_dir.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        safety = target_dir.parent / f"{target_dir.name}.pre-restore-{stamp}"
        shutil.move(str(target_dir), str(safety))
        console.print(f"[yellow]Moved existing volume to safety backup:[/yellow] {safety}")

    target_dir.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(path=target_dir.parent)
    console.print(f"[bold green]✔[/bold green] Extracted archive into [cyan]{target_dir}[/cyan].")

    if not no_restart and compose_cmd and cf:
        console.print("[bold blue]Starting OpenVPN containers...[/bold blue]")
        subprocess.run(compose_cmd + ["-f", str(cf), "up", "-d"], check=False)


if __name__ == "__main__":
    app()
