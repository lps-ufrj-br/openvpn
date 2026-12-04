# Proposta de Modernização — Repositório `openvpn` (Debian 13 + REST API FastAPI + Tools REST)

- **Servidor Alvo:** `vpn-server.lps.ufrj.br` (`146.164.147.6`)
- **Sistema Operacional Alvo:** **Debian GNU/Linux 13 (Trixie)** *(migração a partir do Debian 11 Bullseye)*
- **Stack:** Docker CE + Docker Compose v2, **FastAPI**, **Pydantic v2**, **Uvicorn**, **Typer**, **Rich**, **httpx** e **`typing`** completo
- **Status:** Proposta Técnica para Revisão

---

## 1. Visão Geral da Arquitetura

O repositório `openvpn` será modernizado para o padrão **Debian 13 (Trixie)** dos demais servidores do cluster LPS/UFRJ (`bastion`, `slurmcontrol`, `authenticator`, `worknode`), operando com **dois containers no `docker-compose.yaml`** e **dois modos oficiais de uso** (ambos passando sempre pela mesma REST API):

- **Modo 1 — Uso Local na Própria Máquina (`vpn-server`):**  
  `vpn-user` (CLI Typer + Rich) → `http://127.0.0.1:8080` (`openvpn-api`) → OpenVPN PKI (`/etc/openvpn`).  
  A CLI lê automaticamente URL e `OPENVPN_API_KEY` de `/etc/lps-openvpn/.env` (gerado pelo `make setup-tools`), sem precisar passar flags nem executar `docker exec` diretamente.
- **Modo 2 — Uso Externo por Fora (REST):**  
  `datacenter` (`OpenVPNClient` / `play` CLI), portal web, scripts Python ou `curl` → `https://vpn-api.lps.ufrj.br` (via Nginx Proxy Manager) ou `http://146.164.147.6:8080` (LAN) → `openvpn-api` → OpenVPN PKI (`/etc/openvpn`).

```mermaid
flowchart TD
    subgraph Modo2["Modo 2 — Acesso Externo (REST por fora)"]
        Ext["datacenter (`play` / `OpenVPNClient`)<br/>Portal Web / Scripts / curl"]
        NPM["Nginx Proxy Manager<br/>146.164.147.7 (HTTPS TLS)"]
        Ext -->|"HTTPS + X-API-Key"| NPM
    end

    subgraph Host["vpn-server (146.164.147.6 — Debian 13 Trixie)"]
        CLI["Modo 1 — CLI Local<br/>/usr/local/sbin/vpn-user (Typer + Rich)<br/>lê /etc/lps-openvpn/.env"]

        subgraph Compose["files/docker-compose.yaml (Docker Compose v2)"]
            API["Container: openvpn-api<br/>FROM kylemanna/openvpn + FastAPI / Pydantic v2<br/>:8080 (Swagger em /docs)"]
            OVPN["Container: openvpn<br/>kylemanna/openvpn<br/>3000/udp -> 1194/udp"]
        end

        VOL[("/mnt/market_place/volumes/openvpn<br/>PKI, index.txt, crl.pem, ovpn_env.sh")]
        BKP[("/mnt/market_place/backups/openvpn<br/>.tar.gz + SHA256 + .json")]

        CLI -->|"REST http://127.0.0.1:8080<br/>(X-API-Key)"| API
        API -->|"easyrsa / ovpn_* + flock"| VOL
        API -->|"tar.gz + sha256"| BKP
        OVPN --> VOL
    end

    NPM -->|"HTTP interno :8080"| API
```

---

## 2. Nova Estrutura do Repositório `openvpn/`

```text
openvpn/
├── PROPOSTA.md                      # Este documento
├── README.md                        # Documentação completa em inglês (Debian 13 + REST + CLI)
├── config.env                       # Rede, NFS, OpenVPN, LDAP e variáveis da REST API
├── Makefile                         # install, network, base, docker, init-openvpn, up, down, api-*, setup-tools, test-*
├── scripts/
│   ├── 01_setup_network.sh          # Debian 13: IP estático (iproute2), DNS persistente (chattr +i), sudoers, sysctl
│   ├── 02_install_base.sh           # Debian 13: locales UTF-8, fix SSH AcceptEnv, NTP, NFS resiliente, UFW, MOTD
│   ├── 03_install_docker.sh         # Debian 13: Docker CE + docker-compose-plugin (v2) + daemon.json (log rotation)
│   ├── 04_install_openvpn.sh        # Inicialização segura da PKI (com trava se PKI já existir!)
│   └── 05_setup_tools.sh            # Instala python3-{typer,rich,pydantic,httpx} via APT + deploy em /usr/local/sbin
├── files/
│   ├── 00-main-message              # Banner MOTD padrão LPS/UFRJ (status Docker/OpenVPN/API)
│   ├── docker-compose.yaml          # Compose v2 moderno com serviços `openvpn` + `openvpn-api`
│   └── tools/
│       ├── vpn-user                 # CLI unificada (Typer + Rich + Pydantic + httpx) -> interage via REST API
│       └── vpn-backup               # CLI de backup (via REST) + restore local (recuperação de desastre)
├── api/                             # Sidecar REST API (FastAPI + Pydantic v2)
│   ├── Dockerfile                   # FROM kylemanna/openvpn + Python 3 + FastAPI + Pydantic v2 + Uvicorn
│   ├── requirements.txt
│   ├── app/
│   │   ├── __init__.py
│   │   ├── config.py                # Settings (Pydantic BaseSettings)
│   │   ├── schemas.py               # Modelos Pydantic v2 com Field(description=..., examples=...) e ErrorResponse
│   │   ├── security.py              # APIKeyHeader (X-API-Key), HTTPBearer e X-CA-Passphrase no OpenAPI
│   │   ├── service.py               # Serviço EasyRSA / ovpn_* / backups com asyncio.Lock + fcntl.flock
│   │   └── main.py                  # FastAPI com metadados ricos, tags OpenAPI, responses explícitas e /docs
│   └── tests/
│       └── test_api.py              # Testes pytest com FastAPI TestClient + validação do schema OpenAPI
├── client/                          # Pacote Python portável (instalável no `datacenter` via pip)
│   ├── pyproject.toml               # Expõe `openvpn_client` + console script `ovpn-cli`
│   ├── openvpn_client/
│   │   ├── __init__.py
│   │   ├── models.py                # Modelos Pydantic v2 tipados
│   │   ├── client.py                # SDK `OpenVPNClient` (httpx + typing)
│   │   └── cli.py                   # CLI Typer + Rich reutilizada por `files/tools/vpn-user`
│   └── tests/
│       └── test_client.py           # Testes pytest do SDK + CliRunner Typer
└── tests/
    └── test_in_docker.sh            # Validação automatizada dos scripts em container `debian:trixie-slim`
```

*(Os 3 scripts `.sh` legados em `files/tools/` — `create_user.sh`, `list_users.sh`, `revoke_user.sh` — serão removidos ou arquivados, substituídos integralmente por `vpn-user` via REST.)*

---

## 3. Atualização dos Scripts para Debian 13 (Trixie)

Mapeamento exato do que quebra no Debian 11 → Debian 13 e como cada script será atualizado seguindo o padrão já validado em `bastion`, `slurmcontrol`, `authenticator` e `worknode`:

| Script Atual (Debian 11) | Problema no Debian 13 | Atualização Proposta (Debian 13) |
| :--- | :--- | :--- |
| `01_setup_network.sh` | Usa `resolvconf` (substituído por `dhcpcd-base`, que apaga `/etc/resolv.conf` no boot) e `ifconfig`/`net-tools`; reboot forçado sem opção. | Limpar `/etc/network/interfaces.d/*`, desabilitar `systemd-resolved`/`NetworkManager`/`dhcpcd`, adicionar `nohook resolv.conf` em `/etc/dhcpcd.conf`, gravar `/etc/resolv.conf` estático e travar com **`chattr +i`**; usar `iproute2` (`ip addr`); configurar `vm.panic_on_oom=1` e `kernel.panic=10`; suportar `AUTO_REBOOT`. |
| `02_install_base.sh` | Mistura NFS + Docker no mesmo script; usa `docker-compose` v1 (obsoleto no Trixie); não configura NTP, locales nem `AcceptEnv` SSH; NFS sem `_netdev,nofail`. | Separar responsabilidades: `02_install_base.sh` instala utilitários, `locales` UTF-8 + comentário em `AcceptEnv` do `/etc/ssh/sshd_config` (fix macOS `LC_CTYPE`), `systemd-timesyncd` (NTP essencial para TLS/certificados), montagem NFS `/mnt/market_place` resiliente (`_netdev,nofail,nolock,timeo=14,retrans=2,bg,intr` + `DefaultTimeoutStopSec=10s`), regras UFW (`22/tcp`, `3000/udp`, `8080/tcp` restrito à LAN) e MOTD (`00-main-message`). |
| *(Novo)* `03_install_docker.sh` | Docker no `02_install_base.sh` usava formato antigo `.list` e `docker-compose` v1 sem rotação de logs. | Script dedicado idêntico ao `slurmcontrol`/`worknode`: repositório DEB822 (`/etc/apt/sources.list.d/docker.sources` com suite `bookworm`/trixie segura), `docker-ce`, `docker-ce-cli`, `containerd.io`, **`docker-compose-plugin`** (`docker compose` v2), `/etc/docker/daemon.json` com rotação `50m` (3 arquivos) e grupo `docker` para `cluster`. |
| `03_install_openvpn.sh` → `04_install_openvpn.sh` | Não verifica se já existe PKI antes de rodar `ovpn_initpki` (risco de sobrescrever produção!). | Verifica se `${OPENVPN_VOLUME_DIR}/pki/ca.crt` já existe e **aborta com aviso seguro** (salvo `--force`), usa `docker compose` v2 e sobe apenas o serviço `openvpn`. |
| *(Novo)* `05_setup_tools.sh` | `Makefile` rodava `pip3 install` manualmente com `--break-system-packages`. | Instala **`python3-typer`, `python3-rich`, `python3-pydantic`, `python3-httpx`, `python3-ldap3`** direto do APT oficial do Debian 13 (zero `pip3` no host!), gera `/etc/lps-openvpn/.env` (`chmod 0640`) e instala `files/tools/*` em `/usr/local/sbin` (`0755`). |
| *(Novo)* `tests/test_in_docker.sh` | Não existia validação em Docker. | Valida Steps `01` a `05` em container `debian:trixie-slim` (`make test-all`, `make test-step STEP=02`). |

### Atualização do `files/docker-compose.yaml` (Compose v2)
Removemos o atributo obsoleto `version: '2'` e declaramos ambos os serviços com healthchecks e limites claros:

```yaml
services:
  openvpn:
    image: ${OPENVPN_IMAGE:-kylemanna/openvpn}
    container_name: ${OPENVPN_CONTAINER_NAME:-openvpn}
    cap_add:
      - NET_ADMIN
    ports:
      - "${OPENVPN_PORT:-3000}:1194/udp"
    restart: unless-stopped
    volumes:
      - ${OPENVPN_VOLUME_DIR:-/mnt/market_place/volumes/openvpn}:/etc/openvpn

  openvpn-api:
    build:
      context: ../api
      dockerfile: Dockerfile
    image: ${OPENVPN_API_IMAGE:-lps-openvpn-api:latest}
    container_name: ${OPENVPN_API_CONTAINER_NAME:-openvpn-api}
    restart: unless-stopped
    depends_on:
      - openvpn
    ports:
      - "${OPENVPN_API_BIND:-127.0.0.1}:${OPENVPN_API_PORT:-8080}:8080"
    environment:
      OPENVPN_API_KEY: "${OPENVPN_API_KEY:-}"
      OPENVPN_CA_PASS: "${OPENVPN_CA_PASS:-}"
      OPENVPN_API_DOCS: "${OPENVPN_API_DOCS:-true}"
      OPENVPN_DIR: "/etc/openvpn"
      OPENVPN_BACKUP_DIR: "/backups"
    volumes:
      - ${OPENVPN_VOLUME_DIR:-/mnt/market_place/volumes/openvpn}:/etc/openvpn
      - ${OPENVPN_BACKUP_DIR:-/mnt/market_place/backups/openvpn}:/backups
    healthcheck:
      test: ["CMD", "python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3)"]
      interval: 30s
      timeout: 5s
      retries: 3
```

---

## 4. REST API (`openvpn-api`) — FastAPI + Pydantic v2 com `/docs` Detalhado

### 4.1 Padrão de Documentação OpenAPI / Swagger (`/docs` e `/redoc`)

A documentação interativa do FastAPI será tratada como **produto de primeira classe**, contendo:

1. **Metadados globais ricos no `FastAPI(...)`:**
   - `title="LPS / UFRJ — OpenVPN Management API"`
   - `version="1.0.0"`
   - `summary`: resumo executivo do serviço
   - `description` (Markdown estruturado): explica arquitetura da PKI, como autenticar via botão **Authorize** (`X-API-Key` ou `Bearer`), como funciona o header opcional `X-CA-Passphrase`, política de concorrência (`flock`), e formato padrão de erros (`ErrorResponse`).
   - `contact={"name": "LPS / UFRJ Infrastructure", "email": "cluster@lps.ufrj.br"}`
   - `openapi_tags` com descrições detalhadas para cada grupo:
     - **`Health`** — Verificação de prontidão da API, PKI e volume NFS.
     - **`Clients`** — Ciclo de vida completo de certificados OpenVPN (listar, consultar, criar, baixar `.ovpn`, recriar/rotacionar senha e revogar).
     - **`Batch Operations`** — Provisionamento sequencial atômico em lote com proteção contra duplicatas.
     - **`Backups`** — Geração e inventário de arquivos `.tar.gz` com integridade SHA256.
2. **Botão `Authorize` funcional no Swagger UI:**
   - Segurança declarada com `APIKeyHeader(name="X-API-Key", auto_error=False)` e `HTTPBearer(auto_error=False)` para permitir testar qualquer rota diretamente pelo navegador em `/docs`.
3. **Modelos Pydantic v2 ricos em exemplos e validações:**
   - Todo campo usa `Field(..., description="...", examples=[...])` e restrições explícitas (`min_length`, `max_length`, `ge`, `le`, `pattern`).
   - Cada modelo de Request/Response define `model_config = ConfigDict(json_schema_extra={"examples": [...]})` com cenários reais do LPS (ex: `maria.silva`, `joao.pinto`).
   - Schema unificado de erro **`ErrorResponse`**:
     ```json
     {
       "error_code": "CLIENT_ALREADY_EXISTS",
       "detail": "Client 'maria.silva' already has a VALID certificate. Use POST /clients/maria.silva/recreate to rotate.",
       "timestamp": "2026-12-04T15:30:00Z"
     }
     ```
4. **Contrato completo por rota (`responses={...}`):**
   - Cada endpoint documenta explicitamente **todos os códigos HTTP possíveis** (`200`/`201`, `400`, `401`, `403`, `404`, `409`, `422`, `500`), com exemplos específicos para cada falha (ex: `409 Conflict` ao criar usuário já existente vs `404 Not Found` ao baixar `.ovpn` inexistente vs `400 Bad Request` quando a CA passphrase não foi informada).

### 4.2 Catálogo de Endpoints REST

| Tag | Método & Rota | Sucesso | Erros Documentados | Descrição |
| :--- | :--- | :---: | :--- | :--- |
| `Health` | `GET /health` | `200` | `503` | Verifica se `/etc/openvpn/pki/index.txt` está acessível, status do CRL e total de clientes por estado. *(Público, sem API Key, para healthchecks.)* |
| `Clients` | `GET /clients` | `200` | `401`, `422` | Lista todos os clientes. Query params documentados: `status` (`VALID\|REVOKED\|EXPIRED`) e `search` (filtro por substring no nome). |
| `Clients` | `GET /clients/{username}` | `200` | `401`, `404` | Retorna o estado efetivo e histórico de certificados de um cliente específico. |
| `Clients` | `POST /clients` | `201` | `400`, `401`, `409`, `422`, `500` | Recebe apenas `username` (`first.lastname`), gera **sempre uma senha aleatória segura** (sem `nopass` nem senha manual), cria o certificado EasyRSA sob lock exclusivo e devolve JSON com `password` + `ovpn_content`. |
| `Clients` | `GET /clients/{username}/ovpn` | `200` | `401`, `404`, `500` | Download direto do arquivo `<username>.ovpn` (`Content-Type: application/x-openvpn-profile`, `Content-Disposition: attachment`). |
| `Clients` | `POST /clients/{username}/recreate` | `200` | `400`, `401`, `422`, `500` | **Regera VPN (esquecimento de senha / perda do `.ovpn`)**: revoga cert `VALID` anterior (atualizando `crl.pem`), limpa arquivos residuais da PKI, gera **nova senha aleatória** e devolve o novo `.ovpn` + nova senha. |
| `Clients` | `DELETE /clients/{username}` | `200` | `400`, `401`, `404`, `500` | Revoga o certificado e regenera o `crl.pem`. Query param `remove: bool = True` remove `.crt`/`.key`/`.req`. |
| `Batch Operations` | `POST /clients/batch` | `200` | `400`, `401`, `422`, `500` | Recebe lista de até 200 usernames (`first.lastname`), gera **senha aleatória individual** para cada um sob lock único (`skip_existing=true`), retornando todos os `.ovpn` e senhas (`created`, `skipped`, `failed`). |
| `Backups` | `POST /backups` | `201` | `401`, `500` | Gera arquivo `.tar.gz` timestampado de `/etc/openvpn` em `/backups`, calcula SHA256 e grava metadados `.json`. |
| `Backups` | `GET /backups` | `200` | `401` | Lista todos os backups disponíveis com tamanho em bytes, data UTC e checksum SHA256. |

### 4.3 Modelos Pydantic v2 com Política "Senha Aleatória Somente" (`api/app/schemas.py`)

Para eliminar senhas fracas ou perfis sem proteção (`nopass`), a API **sempre gera internamente uma senha aleatória criptograficamente segura** (`secrets`, sem caracteres ambíguos `0/O/1/l/I`). O chamador envia apenas o `username` no padrão `first.lastname`:

```python
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field

class ClientStatus(str, Enum):
    VALID = "VALID"
    REVOKED = "REVOKED"
    EXPIRED = "EXPIRED"

class ErrorResponse(BaseModel):
    error_code: str = Field(..., description="Código estável de erro da API.", examples=["CLIENT_ALREADY_EXISTS"])
    detail: str = Field(..., description="Mensagem legível explicando a causa e a ação recomendada.")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class ClientCreateRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"username": "maria.silva"},
                {"username": "joao.pinto", "password_length": 20},
            ]
        }
    )

    username: str = Field(
        ...,
        min_length=3,
        max_length=64,
        pattern=r"^[a-z][a-z0-9_-]*\.[a-z][a-z0-9_-]*$",
        description="Identificador do usuário no padrão `first.lastname` (tudo minúsculo, ex: `maria.silva`).",
        examples=["maria.silva"],
    )
    password_length: int = Field(
        16,
        ge=8,
        le=64,
        description="Tamanho da senha aleatória gerada automaticamente pela API (padrão: 16 caracteres).",
        examples=[16],
    )

class ClientCreateResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "username": "maria.silva",
                    "password": "Kx9m4pQv7nRw2bHt",
                    "ovpn_filename": "maria.silva.ovpn",
                    "ovpn_content": "client\nnobind\ndev tun\nremote 146.164.147.6 3000 udp\n...",
                    "created_at": "2026-12-04T15:30:00Z",
                }
            ]
        }
    )

    username: str = Field(..., description="Nome do cliente no formato `first.lastname`.")
    password: str = Field(..., description="Senha aleatória única gerada pela API para a chave privada do `.ovpn`.")
    ovpn_filename: str = Field(..., description="Nome sugerido para salvar o anexo (ex: `maria.silva.ovpn`).")
    ovpn_content: str = Field(..., description="Conteúdo completo do arquivo `.ovpn` pronto para salvar ou enviar por e-mail.")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class ClientRecreateRequest(BaseModel):
    password_length: int = Field(
        16,
        ge=8,
        le=64,
        description="Tamanho da nova senha aleatória gerada ao recriar a VPN.",
        examples=[16],
    )

class ClientRecreateResponse(ClientCreateResponse):
    previous_status: Optional[str] = Field(None, description="Estado do certificado anterior (`VALID`, `REVOKED`, `EXPIRED` ou `null`).")
    previous_revoked: bool = Field(False, description="Indica se um certificado `VALID` anterior foi revogado antes da emissão do novo.")
```

### 4.4 Exemplo Principal de Uso: Enviar `first.lastname` → Receber `.ovpn` + Senha Aleatória

#### Via `curl` (REST direto)
```bash
# 1. Enviar apenas o username (first.lastname)
RESP=$(curl -fsS -X POST "http://146.164.147.6:8080/clients" \
  -H "X-API-Key: ${OPENVPN_API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{"username": "maria.silva"}')

# 2. Resposta retornada pela API (201 Created):
# {
#   "username": "maria.silva",
#   "password": "Kx9m4pQv7nRw2bHt",
#   "ovpn_filename": "maria.silva.ovpn",
#   "ovpn_content": "client\nnobind\ndev tun\nremote 146.164.147.6 3000 udp\n...",
#   "created_at": "2026-12-04T15:30:00Z"
# }

# 3. Extrair o arquivo .ovpn (chmod 600) e exibir a senha aleatória gerada
echo "$RESP" | jq -r '.ovpn_content' > maria.silva.ovpn
chmod 600 maria.silva.ovpn
echo "Senha VPN de maria.silva: $(echo "$RESP" | jq -r '.password')"
```

#### Via Python (`httpx` puro — ex: integração em portal, bot ou `datacenter`)
```python
import os
from pathlib import Path
import httpx

resp = httpx.post(
    "http://146.164.147.6:8080/clients",
    headers={"X-API-Key": os.environ["OPENVPN_API_KEY"]},
    json={"username": "maria.silva"},
    timeout=30.0,
)
resp.raise_for_status()
data = resp.json()

# Salva o .ovpn retornado com permissão restrita (0600)
ovpn_path = Path(data["ovpn_filename"])
ovpn_path.write_text(data["ovpn_content"], encoding="utf-8")
os.chmod(ovpn_path, 0o600)

print("Usuário :", data["username"])
print("Senha   :", data["password"])       # Senha aleatória gerada pela API
print("Arquivo :", ovpn_path.resolve())    # Pronto para entregar ou anexar em e-mail
```

#### Via CLI (`vpn-user` — Typer + Rich)
```bash
# Cria a VPN com senha aleatória gerada pela API, salva ./ovpn-out/maria.silva.ovpn (chmod 600)
# e exibe painel Rich com a senha gerada:
vpn-user create maria.silva -d ./ovpn-out
```

---

## 5. CLI Tools (`files/tools/`) + SDK Python (`client/`) Interagindo via REST

Todas as ferramentas serão construídas com **Typer + Rich + Pydantic v2 + `httpx` + `typing`**, consumindo a REST API (eliminando `docker-compose run --rm` lento e permitindo uso tanto local quanto remoto):

### 5.1 Dois Modos de Operação da CLI e da API

1. **Modo 1 — Local no `vpn-server` (uso padrão direto na máquina):**
   - `vpn-user` lê automaticamente `/etc/lps-openvpn/.env` (gerado por `sudo make setup-tools`), conectando-se em **`http://127.0.0.1:8080`** com a `OPENVPN_API_KEY` local.
   - Fluxo: **`vpn-user` (CLI) → REST (`http://127.0.0.1:8080`) → `openvpn-api` → OpenVPN PKI (`/etc/openvpn`)**.
   - Basta rodar `vpn-user list` ou `vpn-user create maria.silva` no terminal do `vpn-server`, sem passar `--url` nem `--api-key`.
2. **Modo 2 — Remoto por fora (REST externo):**
   - De qualquer máquina autorizada (ex: `datacenter`, scripts Python ou `curl`), defina `OPENVPN_API_URL=https://vpn-api.lps.ufrj.br` (ou `http://146.164.147.6:8080`) + `OPENVPN_API_KEY` (ou passe `--url` e `--api-key`).
   - Funciona tanto com chamadas HTTP diretas (`curl`/`httpx`), quanto com o SDK `OpenVPNClient` ou com a mesma CLI (`ovpn-cli`).

Ordem de precedência de configuração:
1. Flags explícitas (`--url`, `--api-key`, `--ca-password`, `--insecure`)
2. Variáveis de ambiente (`OPENVPN_API_URL`, `OPENVPN_API_KEY`, `OPENVPN_CA_PASS`)
3. Arquivo `/etc/lps-openvpn/.env` (padrão local `http://127.0.0.1:8080`)

### 5.2 Comandos da CLI (`vpn-user` / `ovpn-cli`)

| Comando | Opções | Ação na REST API & Saída |
| :--- | :--- | :--- |
| `vpn-user health` | `--json` | `GET /health` → Painel Rich com status da API, PKI e contagens por status. |
| `vpn-user list` | `--status`, `--search`, `--json`, `--csv`, `-o` | `GET /clients` → Tabela Rich colorida (`VALID` verde, `REVOKED` vermelho, `EXPIRED` amarelo) ou exportação JSON/CSV. |
| `vpn-user show <user>` | `--json` | `GET /clients/{user}` → Painel Rich com status atual e histórico do certificado. |
| `vpn-user create <user>` | `--password-length 16`, `-d`, `--json` | `POST /clients` (formato `first.lastname`, senha aleatória gerada pela API) → Salva `<user>.ovpn` com **`chmod 0600`** e mostra painel Rich com a senha (sem truncar!). |
| `vpn-user get <user>` | `-o` | `GET /clients/{user}/ovpn` → Download direto para arquivo local (`chmod 0600`). |
| `vpn-user recreate <user>` | `--password-length 16`, `-d`, `-f`, `--json` | `POST /clients/{user}/recreate` → Revoga antigo + gera nova senha aleatória + salva novo `<user>.ovpn` (`0600`). |
| `vpn-user create-batch` | `USERS...`, `-f csv`, `--prefix/--start/--end`, `--skip-existing`, `-d`, `--csv`, `--json-out` | `POST /clients/batch` → Salva todos os `.ovpn`, `credentials.csv` e `credentials.json` (`0600`) + tabela Rich consolidada. |
| `vpn-user sync-ldap` | `--dry-run`, `--group`, `--exclude`, `--recreate-revoked`, `-d` | Consulta usuários LDAP no `auth-server` (`ldap3`), cruza com `GET /clients` e cria faltantes via `POST /clients/batch` (ou `recreate`). |
| `vpn-user revoke <user>` | `--remove/--keep-files`, `-f`, `--json` | `DELETE /clients/{user}` → Revoga certificado e atualiza CRL. |
| `vpn-user backup` / `backups` | `--json`, `--csv` | `POST /backups` e `GET /backups` → Dispara/lista backups `.tar.gz` + SHA256. |

*(E `vpn-backup` continua disponível: `vpn-backup dump` e `vpn-backup list` chamam a REST API quando disponível, enquanto `vpn-backup restore` opera localmente no volume `/mnt/market_place/volumes/openvpn` para recuperação de desastre com a stack parada.)*

### 5.3 Exemplo de Uso do SDK Python (`openvpn_client`) no `datacenter`
```python
from pathlib import Path
from openvpn_client import OpenVPNClient

with OpenVPNClient.from_env() as vpn:
    # Envia apenas first.lastname -> API gera senha aleatória, cria o cert e devolve o .ovpn (salvo em 0600)
    created = vpn.create_client("maria.silva", save_to=Path("./maria.silva.ovpn"))
    print(f"Criado: {created.username} | Senha: {created.password}")

    # Recriar se o aluno esqueceu a senha (revoga antigo + nova senha aleatória + novo .ovpn)
    rotated = vpn.recreate_client("maria.silva", save_to=Path("./maria.silva.ovpn"))
    print(f"Nova senha: {rotated.password} (anterior revogado: {rotated.previous_revoked})")

    # Listar e revogar
    active = vpn.list_clients(status="VALID")
    vpn.revoke_client("ex.aluno", remove=True)
```

---

## 6. Segurança

1. **Autenticação *fail-closed*:** `openvpn-api` recusa subir se `OPENVPN_API_KEY` estiver vazio; comparação em tempo constante (`hmac.compare_digest`). Target `make api-keygen` gera chave aleatória segura (`openssl rand -hex 32`).
2. **Passphrase da CA:** pode ficar em `OPENVPN_CA_PASS` no container **ou** vazia no servidor e enviada por requisição no header `X-CA-Passphrase` (nunca gravada em disco). `EASYRSA_PASSIN`/`PASSOUT` trafegam somente via `env` de subprocesso (invisíveis no `ps`).
3. **Sem `/var/run/docker.sock`:** o container da API não tem acesso ao daemon Docker do host.
4. **Concorrência segura:** `asyncio.Lock` + `fcntl.flock` evita corrupção simultânea da PKI.
5. **Bind padrão seguro:** `OPENVPN_API_BIND=127.0.0.1` por padrão; para acesso externo ao host, usar Nginx Proxy Manager (`146.164.147.7` com HTTPS TLS) + regra UFW restringindo porta `8080/tcp` à rede interna `146.164.147.0/24`.
6. **Permissões locais:** `.ovpn`, `credentials.csv` e `credentials.json` gravados sempre com `chmod 0600` (e diretório `0700`).

---

## 7. Novos Targets no `Makefile`

- **Instalação Debian 13:** `make install` (interativo, Steps 1–5 com `AUTO_REBOOT=false`), `make network`, `make base`, `make docker`, `make init-openvpn`, `make setup-tools`, `make resolv`, `make motd`, `make reboot`.
- **Docker Compose (`openvpn` + `openvpn-api`):**
  - `make up` / `make down` / `make restart` / `make status` / `make logs` (sobe/gerencia toda a stack ou `SERVICE=openvpn`)
  - `make api-keygen` (gera `OPENVPN_API_KEY` e ajuda a salvar no `config.env`)
  - `make api-build` / `make api-up` / `make api-down` / `make api-logs`
- **Operações via REST (`vpn-user`):** `make health`, `make list`, `make dump-json`, `make backup`.
- **Testes:** `make test-api` (`pytest` da API + cliente), `make test-all` / `make test-step` (Debian 13 em Docker).

---

## 8. Plano de Implementação (5 Etapas)

| Etapa | Escopo | Entregáveis |
| :--- | :--- | :--- |
| **1. Migração Debian 13** | `scripts/01..05_*.sh`, `files/00-main-message`, `config.env`, `tests/test_in_docker.sh` | Scripts modernos Debian 13 (DNS `chattr +i`, fix SSH locale, NTP, NFS resiliente, Docker CE + Compose v2, UFW, proteção PKI, `05_setup_tools.sh` via APT). |
| **2. REST API (`api/`)** | `api/Dockerfile`, `api/requirements.txt`, `api/app/*`, `files/docker-compose.yaml` | Container `openvpn-api` (`FROM kylemanna/openvpn`), FastAPI + Pydantic v2 com `/docs` detalhado (tags, `examples`, `ErrorResponse`, `Authorize`), lock de PKI e todos os endpoints (incluindo `recreate`, `batch`, `backups`). |
| **3. SDK + CLI REST (`client/` + `files/tools/`)** | `client/openvpn_client/*`, `files/tools/vpn-user`, `files/tools/vpn-backup` | `OpenVPNClient` (httpx + Pydantic + typing) + `vpn-user` / `ovpn-cli` (Typer + Rich + CSV/JSON) interagindo 100% via REST. |
| **4. Makefile & README** | `Makefile`, `README.md` (em inglês) | Targets Debian 13 + Compose v2 + API + `api-keygen` + documentação completa de uso. |
| **5. Validação Completa** | `api/tests/test_api.py`, `client/tests/test_client.py` | Testes `pytest` (API `TestClient`, schema OpenAPI `/openapi.json`, SDK, CLI `CliRunner`), `bash -n`, `make -n` e verificação de sintaxe completa. |

---

## 9. Confirmações Rápidas Antes de Implementar

1. **Docker Compose (`make up`):** prefere que `make up` suba **`openvpn` + `openvpn-api` juntos** por padrão (com `make api-up`/`make api-down` separados se quiser mexer só na API)?
2. **Scripts legados (`files/tools/{create_user,list_users,revoke_user}.sh`):** podemos remover esses `.sh` antigos já que tudo fica coberto pelo `vpn-user` via REST?
3. **Posso iniciar a implementação das 5 etapas agora?**
