"""Talking to Home Assistant through the Supervisor proxy."""

from __future__ import annotations

import logging
import os
from typing import Any

import aiohttp

_LOG = logging.getLogger(__name__)
SUPERVISOR = os.environ.get("TF_SUPERVISOR_URL", "http://supervisor")


class HomeAssistant:
    def __init__(self, session: aiohttp.ClientSession):
        self._s = session
        self.token = os.environ.get("SUPERVISOR_TOKEN", "")

    @property
    def available(self) -> bool:
        return bool(self.token)

    def _h(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    async def _get(self, path: str) -> Any:
        if not self.available:
            return None
        try:
            async with self._s.get(f"{SUPERVISOR}{path}", headers=self._h(),
                                   timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status != 200:
                    return None
                return await r.json()
        except (aiohttp.ClientError, TimeoutError, OSError) as exc:
            _LOG.debug("GET %s failed: %s", path, exc)
            return None

    async def mqtt_service(self) -> dict[str, Any] | None:
        res = await self._get("/services/mqtt")
        return (res or {}).get("data") or None

    async def config(self) -> dict[str, Any]:
        return await self._get("/core/api/config") or {}

    async def state(self, entity_id: str) -> str | None:
        res = await self._get(f"/core/api/states/{entity_id}")
        return res.get("state") if res else None

    async def notify(self, title: str, message: str, notification_id: str = "") -> None:
        if not self.available:
            return
        data = {"title": title, "message": message}
        if notification_id:
            data["notification_id"] = notification_id
        try:
            async with self._s.post(f"{SUPERVISOR}/core/api/services/persistent_notification/create",
                                    headers=self._h(), json=data,
                                    timeout=aiohttp.ClientTimeout(total=10)):
                pass
        except (aiohttp.ClientError, TimeoutError, OSError) as exc:
            _LOG.warning("notification failed: %s", exc)

    async def registry(self) -> dict[str, dict[str, str]]:
        """MAC -> {device_id, name, area} from HA's device registry (websocket API)."""
        if not self.available:
            return {}
        out: dict[str, dict[str, str]] = {}
        try:
            async with self._s.ws_connect(f"{SUPERVISOR}/core/websocket".replace("http", "ws", 1),
                                          timeout=aiohttp.ClientWSTimeout(ws_close=10)) as ws:
                await ws.receive_json()  # auth_required
                await ws.send_json({"type": "auth", "access_token": self.token})
                if (await ws.receive_json()).get("type") != "auth_ok":
                    return {}
                await ws.send_json({"id": 1, "type": "config/device_registry/list"})
                await ws.send_json({"id": 2, "type": "config/area_registry/list"})
                devices, areas = [], {}
                for _ in range(2):
                    msg = await ws.receive_json()
                    if msg.get("id") == 1:
                        devices = msg.get("result") or []
                    elif msg.get("id") == 2:
                        areas = {a["area_id"]: a["name"] for a in msg.get("result") or []}
        except (aiohttp.ClientError, TimeoutError, OSError, ValueError, KeyError) as exc:
            _LOG.debug("registry read failed: %s", exc)
            return {}
        for d in devices:
            for kind, value in d.get("connections") or []:
                if kind == "mac":
                    mac = value.replace(":", "").lower()
                    out[mac] = {"device_id": d["id"],
                                "name": d.get("name_by_user") or d.get("name") or "",
                                "area": areas.get(d.get("area_id") or "", "")}
        return out
