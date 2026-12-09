FROM kylemanna/openvpn AS ovpn-base

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    EASYRSA=/usr/share/easy-rsa \
    OPENVPN=/etc/openvpn \
    EASYRSA_PKI=/etc/openvpn/pki

# Minimal runtime deps for EasyRSA and ovpn_* shell scripts
RUN apt-get update && \
    apt-get install -y --no-install-recommends bash openssl && \
    rm -rf /var/lib/apt/lists/*

# Copy exact easy-rsa and ovpn_* scripts from kylemanna/openvpn for 100% PKI compatibility
COPY --from=ovpn-base /usr/share/easy-rsa /usr/share/easy-rsa
COPY --from=ovpn-base /usr/local/bin/ /usr/local/bin/
RUN if [ ! -e /usr/local/bin/easyrsa ] && [ -f /usr/share/easy-rsa/easyrsa ]; then \
        ln -sf /usr/share/easy-rsa/easyrsa /usr/local/bin/easyrsa; \
    fi && \
    chmod +x /usr/local/bin/ovpn_* /usr/share/easy-rsa/easyrsa 2>/dev/null || true

WORKDIR /srv/openvpn-api

COPY requirements.txt ./
# Debian glibc uses prebuilt manylinux binary wheels (no Rust/C compilation!)
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt

COPY app ./app

EXPOSE 8080

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
