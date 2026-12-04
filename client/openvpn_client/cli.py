from __future__ import annotations

import csv
import io
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from openvpn_client.client import OpenVPNAPIError, OpenVPNClient, load_env_file_defaults
from openvpn_client.models import ClientStatus

app = typer.Typer(
    name="ovpn-cli",
    help="REST CLI for the LPS / UFRJ OpenVPN Management API (Typer + Rich + Pydantic).",
    context_settings={"help_option_names": ["-h", "--help"]},
    no_args_is_help=True,
    add_completion=False,
)
console = Console()
err_console = Console(stderr=True)


def _dump_json(model: Any) -> str:
    if hasattr(model, "model_dump"):
        return json.dumps(model.model_dump(mode="json"), indent=2)
    return json.dumps(model, indent=2)


def _build_client(
    url: Optional[str],
    api_key: Optional[str],
    ca_password: Optional[str],
    insecure: bool,
) -> OpenVPNClient:
    return OpenVPNClient.from_env(
        base_url=url,
        api_key=api_key,
        ca_passphrase=ca_password,
        verify_ssl=not insecure,
    )


def _handle_error(exc: Exception) -> None:
    if isinstance(exc, OpenVPNAPIError):
        err_console.print(f"[bold red]API Error ({exc.status_code} {exc.error_code}):[/bold red] {exc.detail}")
    else:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
    raise typer.Exit(code=1)


@app.command("health")
def cmd_health(
    url: Optional[str] = typer.Option(None, "--url", help="OpenVPN API base URL (default: OPENVPN_API_URL or http://127.0.0.1:8080)"),
    insecure: bool = typer.Option(False, "--insecure", help="Skip TLS certificate verification"),
    as_json: bool = typer.Option(False, "--json", help="Output health payload as JSON"),
) -> None:
    """Check OpenVPN REST API and PKI readiness."""
    try:
        with _build_client(url, "", None, insecure) as client:
            res = client.health()
    except Exception as exc:
        _handle_error(exc)
        return

    if as_json:
        print(_dump_json(res))
        return

    color = "green" if res.status == "ok" else "red"
    lines = [
        f"[bold]Status:[/bold] [{color}]{res.status.upper()}[/{color}]",
        f"[bold]PKI Ready:[/bold] {res.pki_ready} ({res.pki_dir})",
        f"[bold]CRL Present:[/bold] {res.crl_present}",
        f"[bold]Total Certs:[/bold] {res.clients_total} ({res.by_status})",
    ]
    console.print(Panel("\n".join(lines), title="OpenVPN REST API Health", border_style=color))


@app.command("list")
def cmd_list(
    status: Optional[ClientStatus] = typer.Option(None, "--status", help="Filter by status (VALID, REVOKED, EXPIRED)"),
    search: Optional[str] = typer.Option(None, "--search", help="Filter clients by username substring"),
    as_json: bool = typer.Option(False, "--json", help="Output as JSON"),
    as_csv: bool = typer.Option(False, "--csv", help="Output as CSV"),
    output: Optional[Path] = typer.Option(None, "-o", "--output", help="Save JSON or CSV output to file"),
    url: Optional[str] = typer.Option(None, "--url", help="OpenVPN API base URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="API key (or OPENVPN_API_KEY)"),
    insecure: bool = typer.Option(False, "--insecure", help="Skip TLS verification"),
) -> None:
    """List OpenVPN client certificates via REST."""
    if as_json and as_csv:
        err_console.print("[bold red]Error:[/bold red] Cannot combine --json and --csv.")
        raise typer.Exit(code=1)
    if output is not None and not as_json and not as_csv:
        if output.suffix.lower() == ".csv":
            as_csv = True
        else:
            as_json = True

    try:
        with _build_client(url, api_key, None, insecure) as client:
            res = client.list_clients(status=status, search=search)
    except Exception as exc:
        _handle_error(exc)
        return

    if as_csv:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["name", "begin", "end", "status"])
        for c in res.clients:
            writer.writerow([c.name, c.begin, c.end, c.status.value])
        rendered = buf.getvalue()
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered, encoding="utf-8")
            console.print(f"[bold green]✔[/bold green] Saved {res.total} client(s) to [cyan]{output}[/cyan]")
        else:
            print(rendered, end="")
        return

    if as_json:
        rendered_json = _dump_json(res)
        if output is not None:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered_json + "\n", encoding="utf-8")
            console.print(f"[bold green]✔[/bold green] Saved {res.total} client(s) to [cyan]{output}[/cyan]")
        else:
            print(rendered_json)
        return

    if not res.clients:
        console.print("[yellow]No matching OpenVPN clients found.[/yellow]")
        return

    table = Table(title="OpenVPN Client Certificates", show_lines=False)
    table.add_column("Username", style="cyan bold", no_wrap=True)
    table.add_column("Valid From", style="white")
    table.add_column("Valid Until", style="white")
    table.add_column("Status", style="bold", no_wrap=True)
    styles = {
        ClientStatus.VALID: "[bold green]VALID[/bold green]",
        ClientStatus.REVOKED: "[bold red]REVOKED[/bold red]",
        ClientStatus.EXPIRED: "[bold yellow]EXPIRED[/bold yellow]",
    }
    for c in res.clients:
        table.add_row(c.name, c.begin, c.end, styles.get(c.status, c.status.value))
    console.print(table)
    console.print(f"[dim]Total: {res.total} | Summary: {res.by_status}[/dim]")


@app.command("show")
def cmd_show(
    username: str = typer.Argument(..., help="Username to inspect (e.g., maria.silva)"),
    as_json: bool = typer.Option(False, "--json", help="Output as JSON"),
    url: Optional[str] = typer.Option(None, "--url", help="OpenVPN API base URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="API key"),
    insecure: bool = typer.Option(False, "--insecure", help="Skip TLS verification"),
) -> None:
    """Show effective status and certificate history for a single client."""
    try:
        with _build_client(url, api_key, None, insecure) as client:
            res = client.get_client(username)
    except Exception as exc:
        _handle_error(exc)
        return

    if as_json:
        print(_dump_json(res))
        return

    table = Table(title=f"Client Detail — {res.username} (Effective: {res.effective_status.value})")
    table.add_column("Valid From", style="white")
    table.add_column("Valid Until", style="white")
    table.add_column("Status", style="bold")
    for c in res.certificates:
        table.add_row(c.begin, c.end, c.status.value)
    console.print(table)


@app.command("create")
def cmd_create(
    username: str = typer.Argument(..., help="Username in lowercase 'first.lastname' format (e.g., maria.silva)"),
    password_length: int = typer.Option(16, "--password-length", help="Random password length generated by API (default 16)"),
    output_dir: Path = typer.Option(Path("./ovpn-out"), "-d", "--output-dir", help="Local directory to save <username>.ovpn (chmod 600)"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON response"),
    url: Optional[str] = typer.Option(None, "--url", help="OpenVPN API base URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="API key"),
    ca_password: Optional[str] = typer.Option(None, "--ca-password", help="Optional CA passphrase header"),
    insecure: bool = typer.Option(False, "--insecure", help="Skip TLS verification"),
) -> None:
    """Create a new OpenVPN profile (`first.lastname`) with a server-generated random password."""
    dest = output_dir / f"{username}.ovpn"
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(output_dir, 0o700)
        with _build_client(url, api_key, ca_password, insecure) as client:
            res = client.create_client(username=username, password_length=password_length, save_to=dest)
    except Exception as exc:
        _handle_error(exc)
        return

    if as_json:
        print(_dump_json(res))
        return

    console.print(
        Panel(
            f"[bold]Username :[/bold] [cyan]{res.username}[/cyan]\n"
            f"[bold]Password :[/bold] [bold yellow]{res.password}[/bold yellow]\n"
            f"[bold]OVPN File:[/bold] [green]{dest.resolve()}[/green] (chmod 600)",
            title="OpenVPN Profile Created",
            border_style="green",
        )
    )


@app.command("get")
def cmd_get(
    username: str = typer.Argument(..., help="Existing client username"),
    output: Optional[Path] = typer.Option(None, "-o", "--output", help="Destination .ovpn path (default: ./<username>.ovpn)"),
    url: Optional[str] = typer.Option(None, "--url", help="OpenVPN API base URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="API key"),
    insecure: bool = typer.Option(False, "--insecure", help="Skip TLS verification"),
) -> None:
    """Download an existing client's .ovpn profile via REST."""
    dest = output if output is not None else Path(f"./{username}.ovpn")
    try:
        with _build_client(url, api_key, None, insecure) as client:
            saved = client.download_ovpn(username, dest)
    except Exception as exc:
        _handle_error(exc)
        return
    console.print(f"[bold green]✔[/bold green] Downloaded [cyan]{saved}[/cyan] (chmod 600)")


@app.command("recreate")
def cmd_recreate(
    username: str = typer.Argument(..., help="Username (`first.lastname`) whose VPN should be recreated"),
    password_length: int = typer.Option(16, "--password-length", help="Length of new random password"),
    output_dir: Path = typer.Option(Path("./ovpn-out"), "-d", "--output-dir", help="Local directory to save new <username>.ovpn"),
    force: bool = typer.Option(False, "-f", "--force", help="Skip confirmation prompt"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON response"),
    url: Optional[str] = typer.Option(None, "--url", help="OpenVPN API base URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="API key"),
    ca_password: Optional[str] = typer.Option(None, "--ca-password", help="Optional CA passphrase header"),
    insecure: bool = typer.Option(False, "--insecure", help="Skip TLS verification"),
) -> None:
    """Revoke old cert (if VALID) and generate a fresh .ovpn + new random password (for forgotten passwords)."""
    if not force:
        if not typer.confirm(f"Revoke any active cert for '{username}' and generate a brand-new .ovpn + random password?"):
            console.print("[yellow]Aborted.[/yellow]")
            raise typer.Exit(code=0)

    dest = output_dir / f"{username}.ovpn"
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(output_dir, 0o700)
        with _build_client(url, api_key, ca_password, insecure) as client:
            res = client.recreate_client(username=username, password_length=password_length, save_to=dest)
    except Exception as exc:
        _handle_error(exc)
        return

    if as_json:
        print(_dump_json(res))
        return

    console.print(
        Panel(
            f"[bold]Username        :[/bold] [cyan]{res.username}[/cyan]\n"
            f"[bold]Previous Status :[/bold] {res.previous_status or 'NONE'} (revoked={res.previous_revoked})\n"
            f"[bold]New Password    :[/bold] [bold yellow]{res.password}[/bold yellow]\n"
            f"[bold]New OVPN File   :[/bold] [green]{dest.resolve()}[/green] (chmod 600)",
            title="OpenVPN Profile Recreated",
            border_style="yellow",
        )
    )


@app.command("create-batch")
def cmd_create_batch(
    usernames: Optional[List[str]] = typer.Argument(None, help="Explicit list of `first.lastname` usernames"),
    file: Optional[Path] = typer.Option(None, "-f", "--file", help="Text/CSV file with one `first.lastname` username per line"),
    password_length: int = typer.Option(16, "--password-length", help="Random password length for each user"),
    skip_existing: bool = typer.Option(True, "--skip-existing/--fail-existing", help="Skip users with an existing VALID cert"),
    recreate_revoked: bool = typer.Option(False, "--recreate-revoked", help="Also recreate previously REVOKED users"),
    output_dir: Optional[Path] = typer.Option(None, "-d", "--output-dir", help="Local output folder for .ovpn & credentials"),
    url: Optional[str] = typer.Option(None, "--url", help="OpenVPN API base URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="API key"),
    ca_password: Optional[str] = typer.Option(None, "--ca-password", help="Optional CA passphrase header"),
    insecure: bool = typer.Option(False, "--insecure", help="Skip TLS verification"),
) -> None:
    """Create multiple OpenVPN profiles via REST, saving all .ovpn files and credentials.csv/json (chmod 600)."""
    names: List[str] = list(usernames or [])
    if file is not None:
        if not file.is_file():
            err_console.print(f"[bold red]Error:[/bold red] File not found: {file}")
            raise typer.Exit(code=1)
        with file.open("r", encoding="utf-8") as fh:
            for row in csv.reader(fh):
                if not row or row[0].strip().startswith("#"):
                    continue
                names.append(row[0].strip())

    if not names:
        err_console.print("[bold red]Error:[/bold red] Provide usernames or --file.")
        raise typer.Exit(code=1)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = output_dir if output_dir is not None else Path(f"./ovpn-batch-{stamp}")

    try:
        with _build_client(url, api_key, ca_password, insecure) as client:
            res = client.create_batch(
                usernames=names,
                password_length=password_length,
                skip_existing=skip_existing,
                recreate_revoked=recreate_revoked,
                output_dir=out_dir,
            )
    except Exception as exc:
        _handle_error(exc)
        return

    if res.created or res.skipped or res.failed:
        out_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(out_dir, 0o700)
        csv_path = out_dir / "credentials.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["username", "status", "password", "ovpn_file", "detail"])
            for c in res.created:
                writer.writerow([c.username, "CREATED", c.password, str((out_dir / c.ovpn_filename).resolve()), ""])
            for u, reason in res.skipped.items():
                writer.writerow([u, "SKIPPED", "", "", reason])
            for u, err in res.failed.items():
                writer.writerow([u, "FAILED", "", "", err])
        os.chmod(csv_path, 0o600)

        json_path = out_dir / "credentials.json"
        json_path.write_text(_dump_json(res) + "\n", encoding="utf-8")
        os.chmod(json_path, 0o600)
    else:
        csv_path = None
        json_path = None

    table = Table(title="OpenVPN Batch Creation Results")
    table.add_column("Username", style="cyan bold", no_wrap=True)
    table.add_column("Status", style="bold", no_wrap=True)
    table.add_column("Password", style="yellow", overflow="fold")
    table.add_column("OVPN File / Detail", style="dim", overflow="fold")
    for c in res.created:
        table.add_row(c.username, "[bold green]CREATED[/bold green]", c.password, str((out_dir / c.ovpn_filename).resolve()))
    for u, reason in res.skipped.items():
        table.add_row(u, "[yellow]SKIPPED[/yellow]", "-", reason)
    for u, err in res.failed.items():
        table.add_row(u, "[bold red]FAILED[/bold red]", "-", err)
    console.print(table)
    console.print(
        f"[bold]Summary:[/bold] [green]{res.created_count} created[/green] | "
        f"[yellow]{res.skipped_count} skipped[/yellow] | [red]{res.failed_count} failed[/red]"
    )
    if csv_path and json_path:
        console.print(f"[bold blue]Credentials CSV  (chmod 600):[/bold blue] {csv_path.resolve()}")
        console.print(f"[bold blue]Credentials JSON (chmod 600):[/bold blue] {json_path.resolve()}")


@app.command("revoke")
def cmd_revoke(
    username: str = typer.Argument(..., help="Client username to revoke"),
    remove: bool = typer.Option(True, "--remove/--keep-files", help="Delete crt/key/req files after revoking"),
    force: bool = typer.Option(False, "-f", "--force", help="Skip confirmation prompt"),
    as_json: bool = typer.Option(False, "--json", help="Output result as JSON"),
    url: Optional[str] = typer.Option(None, "--url", help="OpenVPN API base URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="API key"),
    ca_password: Optional[str] = typer.Option(None, "--ca-password", help="Optional CA passphrase header"),
    insecure: bool = typer.Option(False, "--insecure", help="Skip TLS verification"),
) -> None:
    """Revoke an OpenVPN client certificate via REST."""
    if not force:
        if not typer.confirm(f"Revoke OpenVPN client '{username}' (remove_files={remove})?"):
            console.print("[yellow]Aborted.[/yellow]")
            raise typer.Exit(code=0)

    try:
        with _build_client(url, api_key, ca_password, insecure) as client:
            res = client.revoke_client(username=username, remove=remove)
    except Exception as exc:
        _handle_error(exc)
        return

    if as_json:
        print(_dump_json(res))
    else:
        console.print(f"[bold green]✔[/bold green] Revoked [cyan]{res.username}[/cyan] (removed_files={res.removed_files}).")


@app.command("backup")
def cmd_backup(
    as_json: bool = typer.Option(False, "--json", help="Output backup metadata as JSON"),
    url: Optional[str] = typer.Option(None, "--url", help="OpenVPN API base URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="API key"),
    insecure: bool = typer.Option(False, "--insecure", help="Skip TLS verification"),
) -> None:
    """Trigger a PKI backup archive via REST (POST /backups)."""
    try:
        with _build_client(url, api_key, None, insecure) as client:
            res = client.create_backup()
    except Exception as exc:
        _handle_error(exc)
        return

    if as_json:
        print(_dump_json(res))
    else:
        console.print(
            Panel(
                f"[bold]Archive:[/bold] [cyan]{res.archive}[/cyan]\n"
                f"[bold]Size   :[/bold] {res.size_bytes:,} bytes\n"
                f"[bold]SHA256 :[/bold] [yellow]{res.sha256}[/yellow]",
                title="Backup Created",
                border_style="green",
            )
        )


@app.command("backups")
def cmd_backups(
    as_json: bool = typer.Option(False, "--json", help="Output backup inventory as JSON"),
    url: Optional[str] = typer.Option(None, "--url", help="OpenVPN API base URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="API key"),
    insecure: bool = typer.Option(False, "--insecure", help="Skip TLS verification"),
) -> None:
    """List PKI backup archives via REST (GET /backups)."""
    try:
        with _build_client(url, api_key, None, insecure) as client:
            res = client.list_backups()
    except Exception as exc:
        _handle_error(exc)
        return

    if as_json:
        print(_dump_json(res))
        return

    if not res.backups:
        console.print(f"[yellow]No backups found in {res.backup_dir}.[/yellow]")
        return

    table = Table(title=f"OpenVPN Backups ({res.backup_dir})")
    table.add_column("Filename", style="cyan bold")
    table.add_column("Size", justify="right", style="white")
    table.add_column("Created (UTC)", style="green")
    table.add_column("SHA256", style="dim")
    for b in res.backups:
        table.add_row(b.filename, f"{b.size_bytes:,} B", b.created_at, (b.sha256 or "-")[:16] + ("…" if b.sha256 else ""))
    console.print(table)


@app.command("sync-ldap")
def cmd_sync_ldap(
    ldap_uri: Optional[str] = typer.Option(None, "--ldap-uri", help="OpenLDAP URI (default from /etc/lps-openvpn/.env)"),
    base_dn: Optional[str] = typer.Option(None, "--base-dn", help="LDAP People Base DN"),
    group: Optional[str] = typer.Option(None, "--group", help="Optional POSIX group filter (e.g., lps)"),
    exclude: Optional[List[str]] = typer.Option(None, "--exclude", help="Usernames to skip"),
    recreate_revoked: bool = typer.Option(False, "--recreate-revoked", help="Recreate previously REVOKED users"),
    password_length: int = typer.Option(16, "--password-length", help="Random password length"),
    output_dir: Optional[Path] = typer.Option(None, "-d", "--output-dir", help="Local folder for .ovpn & credentials"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview LDAP users who would receive a VPN"),
    url: Optional[str] = typer.Option(None, "--url", help="OpenVPN API base URL"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="API key"),
    ca_password: Optional[str] = typer.Option(None, "--ca-password", help="Optional CA passphrase header"),
    insecure: bool = typer.Option(False, "--insecure", help="Skip TLS verification"),
) -> None:
    """Query auth-server LDAP and provision missing VPNs via REST (POST /clients/batch)."""
    try:
        from ldap3 import ALL, ANONYMOUS, SUBTREE, Connection, Server
        from ldap3.utils.conv import escape_filter_chars
    except ImportError:
        err_console.print("[bold red]Error:[/bold red] 'ldap3' is required for sync-ldap (install python3-ldap3).")
        raise typer.Exit(code=1)

    defaults = load_env_file_defaults()
    l_uri = ldap_uri or os.environ.get("LDAP_URI") or defaults.get("LDAP_URI", "ldap://auth-server.lps.ufrj.br")
    l_base = base_dn or os.environ.get("LDAP_BASE_DN") or defaults.get("LDAP_BASE_DN", "ou=People,dc=lps,dc=ufrj,dc=br")
    l_gbase = os.environ.get("LDAP_GROUP_BASE_DN") or defaults.get("LDAP_GROUP_BASE_DN", "ou=group,dc=lps,dc=ufrj,dc=br")
    l_filter = os.environ.get("LDAP_USER_FILTER") or defaults.get("LDAP_USER_FILTER", "(objectClass=posixAccount)")

    excluded = {p.strip() for item in (exclude or []) for p in item.split(",") if p.strip()}

    ldap_users: Dict[str, str] = {}
    try:
        server = Server(l_uri, get_info=ALL, connect_timeout=10)
        with Connection(server, authentication=ANONYMOUS, auto_bind=True, receive_timeout=15) as conn:
            allowed_gid: Optional[int] = None
            allowed_members: set = set()
            if group:
                conn.search(
                    search_base=l_gbase,
                    search_filter=f"(&(objectClass=posixGroup)(cn={escape_filter_chars(group)}))",
                    search_scope=SUBTREE,
                    attributes=["gidNumber", "memberUid"],
                )
                if not conn.entries:
                    raise RuntimeError(f"POSIX group '{group}' not found under {l_gbase}.")
                ge = conn.entries[0]
                if getattr(ge, "gidNumber", None):
                    allowed_gid = int(str(ge.gidNumber.value))
                if getattr(ge, "memberUid", None):
                    allowed_members = {str(v).strip() for v in (ge.memberUid.values or [])}

            for item in conn.extend.standard.paged_search(
                search_base=l_base,
                search_filter=l_filter,
                search_scope=SUBTREE,
                attributes=["uid", "cn", "gidNumber"],
                paged_size=200,
                generator=True,
            ):
                if item.get("type") != "searchResEntry":
                    continue
                attrs = item.get("attributes", {})
                raw_uid = attrs.get("uid")
                uid = str(raw_uid[0] if isinstance(raw_uid, list) else raw_uid or "").strip()
                if not uid or uid in excluded:
                    continue
                if group:
                    raw_gid = attrs.get("gidNumber")
                    gid_s = str(raw_gid[0] if isinstance(raw_gid, list) else raw_gid or "").strip()
                    gid_n = int(gid_s) if gid_s.isdigit() else None
                    if not ((allowed_gid is not None and gid_n == allowed_gid) or uid in allowed_members):
                        continue
                raw_cn = attrs.get("cn")
                cn = str(raw_cn[0] if isinstance(raw_cn, list) else raw_cn or "").strip()
                ldap_users[uid] = cn
    except Exception as exc:
        _handle_error(exc)
        return

    uids = sorted(ldap_users.keys(), key=str.lower)
    if dry_run:
        try:
            with _build_client(url, api_key, ca_password, insecure) as client:
                existing = client.list_clients()
        except Exception as exc:
            _handle_error(exc)
            return
        prio = {ClientStatus.VALID: 3, ClientStatus.EXPIRED: 2, ClientStatus.REVOKED: 1}
        eff: Dict[str, ClientStatus] = {}
        for c in existing.clients:
            if c.name not in eff or prio[c.status] > prio[eff[c.name]]:
                eff[c.name] = c.status

        table = Table(title="LDAP -> OpenVPN REST Sync (Dry-Run)")
        table.add_column("Username", style="cyan bold", no_wrap=True)
        table.add_column("Full Name", style="white")
        table.add_column("Planned Action", style="bold")
        would_create = 0
        for u in uids:
            st = eff.get(u)
            if st == ClientStatus.VALID:
                act = "[dim]SKIP (VALID)[/dim]"
            elif st == ClientStatus.REVOKED and not recreate_revoked:
                act = "[yellow]SKIP (REVOKED)[/yellow]"
            else:
                act = "[bold green]WOULD_CREATE[/bold green]"
                would_create += 1
            table.add_row(u, ldap_users[u] or "-", act)
        console.print(table)
        console.print(f"[bold blue]Dry-run:[/bold blue] {would_create} would be created out of {len(uids)} LDAP user(s).")
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = output_dir if output_dir is not None else Path(f"./ovpn-sync-{stamp}")
    try:
        with _build_client(url, api_key, ca_password, insecure) as client:
            res = client.create_batch(
                usernames=uids,
                password_length=password_length,
                skip_existing=True,
                recreate_revoked=recreate_revoked,
                output_dir=out_dir,
            )
    except Exception as exc:
        _handle_error(exc)
        return

    out_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(out_dir, 0o700)
    csv_path = out_dir / "credentials.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["username", "full_name", "status", "password", "ovpn_file", "detail"])
        for c in res.created:
            writer.writerow([c.username, ldap_users.get(c.username, ""), "CREATED", c.password, str((out_dir / c.ovpn_filename).resolve()), ""])
        for u, reason in res.skipped.items():
            writer.writerow([u, ldap_users.get(u, ""), "SKIPPED", "", "", reason])
        for u, err in res.failed.items():
            writer.writerow([u, ldap_users.get(u, ""), "FAILED", "", "", err])
    os.chmod(csv_path, 0o600)

    json_path = out_dir / "credentials.json"
    json_path.write_text(_dump_json(res) + "\n", encoding="utf-8")
    os.chmod(json_path, 0o600)

    table = Table(title="LDAP -> OpenVPN REST Sync Results")
    table.add_column("Username", style="cyan bold", no_wrap=True)
    table.add_column("Full Name", style="white")
    table.add_column("Status", style="bold", no_wrap=True)
    table.add_column("Password", style="yellow", overflow="fold")
    table.add_column("OVPN File / Detail", style="dim", overflow="fold")
    for c in res.created:
        table.add_row(c.username, ldap_users.get(c.username, ""), "[bold green]CREATED[/bold green]", c.password, str((out_dir / c.ovpn_filename).resolve()))
    for u, reason in res.skipped.items():
        table.add_row(u, ldap_users.get(u, ""), "[dim]SKIPPED[/dim]", "-", reason)
    for u, err in res.failed.items():
        table.add_row(u, ldap_users.get(u, ""), "[bold red]FAILED[/bold red]", "-", err)
    console.print(table)
    console.print(
        f"[bold]Summary:[/bold] [green]{res.created_count} created[/green] | "
        f"[yellow]{res.skipped_count} skipped[/yellow] | [red]{res.failed_count} failed[/red]"
    )
    console.print(f"[bold blue]Credentials CSV  (chmod 600):[/bold blue] {csv_path.resolve()}")
    console.print(f"[bold blue]Credentials JSON (chmod 600):[/bold blue] {json_path.resolve()}")


if __name__ == "__main__":
    app()
