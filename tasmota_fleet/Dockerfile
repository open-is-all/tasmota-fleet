ARG BUILD_FROM=ghcr.io/home-assistant/base:3.23
FROM ${BUILD_FROM}

RUN apk add --no-cache python3
COPY requirements.txt /tmp/requirements.txt
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

COPY app /opt/app
COPY rootfs /

LABEL \
    org.opencontainers.image.title="Home Assistant App: Tasmota Fleet" \
    org.opencontainers.image.description="Find, back up, update and batch-configure Tasmota devices" \
    org.opencontainers.image.source="https://github.com/open-is-all/tasmota-fleet" \
    org.opencontainers.image.licenses="MIT"
