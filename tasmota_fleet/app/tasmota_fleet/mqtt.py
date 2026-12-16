"""MQTT: Tasmota discovery + telemetry in, Home Assistant entities out."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import aiomqtt

from . import __version__
from .fleet import Fleet

_LOG = logging.getLogger(__name__)
BASE = "tasmota_fleet"
AVAIL = f"{BASE}/status"


class MqttBridge:
    def __init__(self, fleet: Fleet, settings: dict[str, Any]):
        self.fleet = fleet
        self.s = settings
        self.client: aiomqtt.Client | None = None
        self.connected = False
        self.announced: set[str] = set()
        self.topics: dict[str, str] = {}   # tele topic part -> device id
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        fleet.listeners.append(lambda dev: self._queue.put_nowait(dev["id"]))

    # --- main loop ---------------------------------------------------------------
    async def run(self) -> None:
        delay = 5
        while True:
            try:
                async with aiomqtt.Client(
                    hostname=self.s["host"], port=int(self.s.get("port") or 1883),
                    username=self.s.get("username") or None, password=self.s.get("password") or None,
                    identifier=f"tasmota-fleet-{int(time.time())}",
                    will=aiomqtt.Will(AVAIL, "offline", retain=True),
                ) as client:
                    self.client, self.connected, delay = client, True, 5
                    self.announced.clear()
                    _LOG.info("MQTT connected to %s", self.s["host"])
                    await client.publish(AVAIL, "online", retain=True)
                    for t in ("tasmota/discovery/+/config", "tele/+/STATE", "tele/+/SENSOR",
                              "tele/+/LWT", "stat/+/RESULT", f"{BASE}/+/+"):
                        await client.subscribe(t)
                    if self.fleet.o.ha_entities:
                        await self._announce_hub()
                        for dev in list(self.fleet.store.devices.values()):
                            await self.publish_device(dev)
                    pub = asyncio.create_task(self._publisher())
                    try:
                        async for msg in client.messages:
                            await self._handle(str(msg.topic), msg.payload)
                    finally:
                        pub.cancel()
            except aiomqtt.MqttError as exc:
                self.connected = False
                _LOG.warning("MQTT: %s - retry in %s s", exc, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 300)

    async def _publisher(self) -> None:
        while True:
            dev_id = await self._queue.get()
            await asyncio.sleep(0.2)
            ids = {dev_id}
            while not self._queue.empty():
                ids.add(self._queue.get_nowait())
            for i in ids:
                dev = self.fleet.store.devices.get(i)
                if dev:
                    await self.publish_device(dev)
            await self._publish_hub_state()

    # --- inbound -----------------------------------------------------------------
    async def _handle(self, topic: str, payload: bytes) -> None:
        parts = topic.split("/")
        text = payload.decode(errors="replace") if payload else ""
        try:
            if topic.startswith("tasmota/discovery/") and topic.endswith("/config"):
                if not text:
                    return
                dev = self.fleet.on_discovery(json.loads(text))
                if dev:
                    self.topics[dev["topic"]] = dev["id"]
                    self.fleet.changed(dev)
                return
            if parts[0] == BASE and len(parts) == 3:
                await self._command(parts[1], parts[2], text)
                return
            if len(parts) != 3:
                return
            dev = self._by_topic(parts[1])
            if not dev:
                return
            kind = parts[2]
            if kind == "LWT":
                dev["online"] = text == "Online"
                if dev["online"]:
                    dev["last_seen"] = time.time()
            elif kind in ("STATE", "RESULT"):
                data = json.loads(text)
                if isinstance(data, dict):
                    self.fleet.apply_state(dev, data)
                    dev["last_seen"] = time.time()
            elif kind == "SENSOR":
                data = json.loads(text)
                if isinstance(data, dict):
                    self.fleet.apply_sensors(dev, data)
                    dev["last_seen"] = time.time()
            self.fleet.changed(dev)
        except (ValueError, TypeError) as exc:
            _LOG.debug("ignored %s: %s", topic, exc)

    def _by_topic(self, t: str) -> dict | None:
        dev_id = self.topics.get(t)
        if dev_id and dev_id in self.fleet.store.devices:
            return self.fleet.store.devices[dev_id]
        dev = self.fleet.store.find(topic=t)
        if dev:
            self.topics[t] = dev["id"]
        return dev

    async def _command(self, dev_id: str, what: str, payload: str) -> None:
        if dev_id == "hub":
            if what == "backup_all":
                asyncio.create_task(self.fleet.backup_all())
            elif what == "scan":
                asyncio.create_task(self.fleet.scan())
            return
        dev = self.fleet.store.devices.get(dev_id)
        if not dev:
            return
        if what == "install":
            asyncio.create_task(self.fleet.update(dev, manual=True))
        elif what == "backup":
            asyncio.create_task(self.fleet.backup(dev, "manual"))

    # --- outbound (Home Assistant MQTT discovery) --------------------------------
    def _device_block(self, dev: dict) -> dict:
        block: dict[str, Any] = {"identifiers": [f"tasmota_fleet_{dev['id']}"]}
        if dev["mac"]:
            mac = ":".join(dev["mac"][i:i + 2] for i in range(0, 12, 2))
            block["connections"] = [["mac", mac]]  # joins the existing Tasmota device in HA
        block["name"] = dev["name"] or dev["ip"]
        return block

    async def _cfg(self, component: str, obj: str, payload: dict) -> None:
        prefix = self.fleet.o.discovery_prefix
        await self.client.publish(f"{prefix}/{component}/{obj}/config", json.dumps(payload), retain=True)

    async def publish_device(self, dev: dict) -> None:
        if not (self.client and self.connected and self.fleet.o.ha_entities):
            return
        did, st = dev["id"], f"{BASE}/{dev['id']}/state"
        try:
            if did not in self.announced:
                common = {"device": self._device_block(dev), "availability_topic": AVAIL,
                          "state_topic": st}
                await self._cfg("update", f"tf_{did}", {
                    **common, "name": "Firmware", "unique_id": f"tf_{did}_fw",
                    "device_class": "firmware", "entity_category": "config",
                    "value_template": "{{ value_json.update | tojson }}",
                    "command_topic": f"{BASE}/{did}/install", "payload_install": "install",
                })
                await self._cfg("binary_sensor", f"tf_{did}_online", {
                    **common, "name": "Reachable", "unique_id": f"tf_{did}_online",
                    "device_class": "connectivity", "entity_category": "diagnostic",
                    "value_template": "{{ 'ON' if value_json.online else 'OFF' }}",
                })
                await self._cfg("sensor", f"tf_{did}_backup", {
                    **common, "name": "Last config backup", "unique_id": f"tf_{did}_backup",
                    "device_class": "timestamp", "entity_category": "diagnostic",
                    "value_template": "{{ value_json.last_backup }}",
                })
                await self._cfg("button", f"tf_{did}_backup", {
                    "device": common["device"], "availability_topic": AVAIL,
                    "name": "Back up config", "unique_id": f"tf_{did}_backup_btn",
                    "entity_category": "config", "icon": "mdi:content-save",
                    "command_topic": f"{BASE}/{did}/backup", "payload_press": "press",
                })
                self.announced.add(did)
            rel = self.fleet.release
            state = {
                "online": bool(dev["online"]),
                "last_backup": _iso(dev["last_backup"]),
                "update": {
                    "installed_version": dev["fw"] or None,
                    "latest_version": (rel.version if rel and dev["fw"] else dev["fw"]) or None,
                    "title": "Tasmota",
                    "release_url": rel.url if rel else None,
                    "release_summary": rel.notes if rel else None,
                    "in_progress": self.fleet.busy.get(did) == "update",
                },
            }
            await self.client.publish(st, json.dumps(state), retain=True)
        except aiomqtt.MqttError as exc:
            _LOG.debug("publish failed: %s", exc)

    async def _announce_hub(self) -> None:
        dev = {"identifiers": ["tasmota_fleet_hub"], "name": "Tasmota Fleet",
               "sw_version": __version__, "model": "Home Assistant app"}
        st = f"{BASE}/hub/state"
        common = {"device": dev, "availability_topic": AVAIL}
        await self._cfg("sensor", "tf_hub_online", {**common, "name": "Devices online",
                        "unique_id": "tf_hub_online", "state_topic": st,
                        "value_template": "{{ value_json.online }}", "icon": "mdi:lan-connect"})
        await self._cfg("sensor", "tf_hub_updates", {**common, "name": "Updates available",
                        "unique_id": "tf_hub_updates", "state_topic": st,
                        "value_template": "{{ value_json.updates }}", "icon": "mdi:update"})
        await self._cfg("button", "tf_hub_backup", {**common, "name": "Back up all devices",
                        "unique_id": "tf_hub_backup", "command_topic": f"{BASE}/hub/backup_all",
                        "icon": "mdi:content-save-all"})
        await self._cfg("button", "tf_hub_scan", {**common, "name": "Scan network",
                        "unique_id": "tf_hub_scan", "command_topic": f"{BASE}/hub/scan",
                        "icon": "mdi:magnify"})

    async def _publish_hub_state(self) -> None:
        if not (self.client and self.connected and self.fleet.o.ha_entities):
            return
        devs = list(self.fleet.store.devices.values())
        state = {"online": sum(1 for d in devs if d["online"]),
                 "updates": sum(1 for d in devs if self.fleet.update_available(d))}
        try:
            await self.client.publish(f"{BASE}/hub/state", json.dumps(state), retain=True)
        except aiomqtt.MqttError:
            pass

    async def forget(self, dev_id: str) -> None:
        """Remove the HA entities of a deleted device."""
        if not (self.client and self.connected):
            return
        prefix = self.fleet.o.discovery_prefix
        for comp, obj in (("update", f"tf_{dev_id}"), ("binary_sensor", f"tf_{dev_id}_online"),
                          ("sensor", f"tf_{dev_id}_backup"), ("button", f"tf_{dev_id}_backup")):
            await self.client.publish(f"{prefix}/{comp}/{obj}/config", b"", retain=True)
        await self.client.publish(f"{BASE}/{dev_id}/state", b"", retain=True)
        self.announced.discard(dev_id)


def _iso(ts: float) -> str | None:
    if not ts:
        return None
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()
