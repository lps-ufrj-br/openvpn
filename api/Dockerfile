FROM kylemanna/openvpn

# Install Python 3 + isolated virtualenv inside the same OpenVPN/EasyRSA image
# so the API invokes the exact same easyrsa/ovpn_* scripts without needing docker.sock
RUN apk add --no-cache python3 py3-pip && \
    python3 -m venv /opt/venv

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv/openvpn-api

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

EXPOSE 8080

ENTRYPOINT []
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
