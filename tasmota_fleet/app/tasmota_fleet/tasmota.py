"""HTTP access to a single Tasmota device."""

from __future__ import annotations

import asyncio
import base64
import json
import logging

import aiohttp

_LOG = logging.getLogger(__name__)
NEED_AUTH = "Need user="


class TasmotaError(Exception):
    pass


class AuthRequired(TasmotaError):
    pass


class TasmotaClient:
    def __init__(self, session: aiohttp.ClientSession, timeout: float = 8.0):
        self._s = session
        self._timeout = aiohttp.ClientTimeout(total=timeout)

    async def cmd(self, ip: str, command: str, user: str = "", password: str = "") -> dict:
        """Run a command via /cm. Raises AuthRequired if the device wants a password."""
        params = {"cmnd": command}
        if password:
            # Credentials only as /cm parameters, never as an "Authorization: Basic admin:..."
            # header: that header sent to many devices in a row matches the IDS rule
            # "ET SCAN Tomcat Auth Brute Force attempt (admin)" (sid 2008453).
            params.update(user=user or "admin", password=password)
        try:
            async with self._s.get(f"http://{ip}/cm", params=params,
                                   timeout=self._timeout) as r:
                text = await r.text(errors="replace")
                if r.status == 401:
                    raise AuthRequired(ip)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            raise TasmotaError(f"{ip}: {exc.__class__.__name__}") from exc
        if NEED_AUTH in text:
            raise AuthRequired(ip)
        try:
            return json.loads(text) if text.strip() else {}
        except json.JSONDecodeError as exc:
            raise TasmotaError(f"{ip}: no JSON answer") from exc

    async def is_open(self, ip: str) -> bool:
        """True if the device answers without any password."""
        try:
            await self.cmd(ip, "Status 2")
            return True
        except AuthRequired:
            return False

    async def download_config(self, ip: str, user: str = "", password: str = "") -> bytes:
        """Fetch the config dump (/dl). Returns raw .dmp bytes."""
        headers = basic_auth(user, password) if password else {}
        try:
            async with self._s.get(f"http://{ip}/dl", headers=headers,
                                   timeout=aiohttp.ClientTimeout(total=30)) as r:
                data = await r.read()
                status = r.status
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            raise TasmotaError(f"{ip}: {exc.__class__.__name__}") from exc
        if status == 401:
            raise AuthRequired(ip)
        if status != 200 or not valid_dump(data):
            raise TasmotaError(f"{ip}: no config dump (HTTP {status}, {len(data)} bytes)")
        return data


def valid_dump(data: bytes) -> bool:
    """A Tasmota config dump is binary and at least a few hundred bytes; an HTML page is not."""
    if len(data) < 512:
        return False
    head = data[:256].lower()
    return b"<html" not in head and b"<!doctype" not in head


def basic_auth(user: str, password: str) -> dict[str, str]:
    token = base64.b64encode(f"{user or 'admin'}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}
