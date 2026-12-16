"""Persistent state in /data (devices, pending changes, scheduler marks)."""

from __future__ import annotations

import json
import os
import re
import time
from collections import deque
from pathlib import Path
from typing import Any

FLAGS = ("", "winter", "skip")

# Fields kept only in memory (not written to disk).
_VOLATILE = {"power", "sensors"}


def norm_mac(mac: str | None) -> str:
    return re.sub(r"[^0-9a-f]", "", (mac or "").lower())


def new_device(dev_id: str, ip: str) -> dict[str, Any]:
    return {
        "id": dev_id, "ip": ip, "mac": "", "name": "", "hostname": "", "topic": "",
        "fulltopic": "", "module": "", "hardware": "", "fw": "", "ota_url": "",
        "online": False, "last_seen": 0, "offline_since": 0, "rssi": None, "uptime": 0,
        "auth": "unknown", "flag": "", "tags": [], "password_override": "",
        "last_backup": 0, "last_backup_error": "", "last_update": None,
        "ha_device_id": "", "ha_area": "", "source": "", "notified_offline": 0,
        "power": {}, "sensors": {},
    }


class Store:
    def __init__(self, data_dir: Path):
        self.dir = data_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        self.devices: dict[str, dict[str, Any]] = {}
        self.pending: list[dict[str, Any]] = []
        self.marks: dict[str, Any] = {}
        self.events: deque[dict[str, Any]] = deque(maxlen=500)
        self.telemetry: dict[str, dict[str, deque]] = {}
        self._load()

    # --- persistence -------------------------------------------------------------
    def _read(self, name: str, default):
        p = self.dir / name
        try:
            return json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            return default

    def _write(self, name: str, data) -> None:
        p = self.dir / name
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
        os.replace(tmp, p)

    def _load(self) -> None:
        for dev in self._read("devices.json", []):
            base = new_device(dev["id"], dev.get("ip", ""))
            base.update({k: v for k, v in dev.items() if k in base})
            self.devices[base["id"]] = base
        self.pending = self._read("pending.json", [])
        self.marks = self._read("marks.json", {})
        self.events.extend(self._read("events.json", [])[-500:])

    def save(self) -> None:
        devs = [{k: v for k, v in d.items() if k not in _VOLATILE} for d in self.devices.values()]
        self._write("devices.json", devs)
        self._write("pending.json", self.pending)
        self._write("marks.json", self.marks)
        self._write("events.json", list(self.events))

    # --- devices -----------------------------------------------------------------
    def find(self, *, mac: str = "", ip: str = "", topic: str = "") -> dict[str, Any] | None:
        m = norm_mac(mac)
        for d in self.devices.values():
            if m and d["mac"] == m:
                return d
        for d in self.devices.values():
            if ip and d["ip"] == ip:
                return d
            if topic and d["topic"] == topic:
                return d
        return None

    def upsert(self, *, mac: str = "", ip: str = "", **fields) -> dict[str, Any]:
        m = norm_mac(mac)
        dev = self.find(mac=m, ip=ip)
        if dev is None:
            dev = new_device(m or ip.replace(".", "-"), ip)
            self.devices[dev["id"]] = dev
        if m:
            dev["mac"] = m
            self.rekey(dev)
        if ip:
            # another known device had this IP before (DHCP re-use): clear it there
            for other in self.devices.values():
                if other is not dev and other["ip"] == ip:
                    other["ip"] = ""
            dev["ip"] = ip
        for k, v in fields.items():
            if v not in (None, "") and k in dev:
                dev[k] = v
        return dev

    def rekey(self, dev: dict[str, Any]) -> None:
        """Devices found by IP get the MAC as id as soon as we know it."""
        m = dev["mac"]
        if m and dev["id"] != m and m not in self.devices:
            old = dev["id"]
            self.devices.pop(old, None)
            dev["id"] = m
            self.devices[m] = dev
            for p in self.pending:
                if p["device"] == old:
                    p["device"] = m
            if old in self.telemetry:
                self.telemetry[m] = self.telemetry.pop(old)

    # --- events ------------------------------------------------------------------
    def event(self, level: str, text: str, device: str = "") -> dict[str, Any]:
        ev = {"ts": time.time(), "level": level, "text": text, "device": device}
        self.events.append(ev)
        return ev

    # --- telemetry ---------------------------------------------------------------
    def add_reading(self, dev_id: str, key: str, value: float, ts: float | None = None) -> None:
        series = self.telemetry.setdefault(dev_id, {}).setdefault(key, deque(maxlen=240))
        series.append((ts or time.time(), value))

    def readings(self, dev_id: str, window_s: int = 3600) -> dict[str, list]:
        cut = time.time() - window_s
        return {k: [p for p in s if p[0] >= cut] for k, s in self.telemetry.get(dev_id, {}).items()}


def flatten_sensors(payload: dict, prefix: str = "") -> dict[str, float]:
    """{'AM2301': {'Temperature': 21.3}} -> {'AM2301.Temperature': 21.3} (numbers only)."""
    out: dict[str, float] = {}
    for k, v in payload.items():
        if k in ("Time", "TempUnit", "PressureUnit", "SpeedUnit"):
            continue
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(flatten_sensors(v, key + "."))
        elif isinstance(v, bool):
            continue
        elif isinstance(v, (int, float)):
            out[key] = float(v)
    return out
