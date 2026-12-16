"""App options (from /data/options.json, written by the Supervisor)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

DATA_DIR = Path(os.environ.get("TF_DATA_DIR", "/data"))
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


@dataclass
class Options:
    web_password: str = ""
    enforce_password: bool = False
    scan_networks: list[str] = field(default_factory=list)
    poll_interval_min: int = 5
    backup_enabled: bool = True
    backup_dir: str = "/share/tasmota-fleet/backups"
    backup_time: str = "03:15"
    backup_keep: int = 12
    ota_auto: bool = False
    ota_min_age_h: int = 48
    ota_days: list[str] = field(default_factory=lambda: ["sat"])
    ota_window_start: str = "05:00"
    ota_window_end: str = "07:00"
    ota_stop_entity: str = ""
    ha_entities: bool = True
    discovery_prefix: str = "homeassistant"
    notify_offline_h: int = 0
    mqtt_host: str = ""
    mqtt_port: int = 1883
    mqtt_user: str = ""
    mqtt_password: str = ""
    log_level: str = "info"

    @classmethod
    def load(cls, path: Path | None = None) -> "Options":
        path = path or DATA_DIR / "options.json"
        raw = {}
        if path.exists():
            raw = json.loads(path.read_text() or "{}")
        known = {k: v for k, v in raw.items() if k in cls.__dataclass_fields__ and v is not None}
        opts = cls(**known)
        opts.ota_days = [d for d in opts.ota_days if d in WEEKDAYS]
        opts.discovery_prefix = opts.discovery_prefix or "homeassistant"
        opts.scan_networks = [n for n in opts.scan_networks if n]
        return opts


def parse_hhmm(value: str) -> tuple[int, int]:
    h, m = value.strip().split(":", 1)
    hh, mm = int(h), int(m)
    if not (0 <= hh < 24 and 0 <= mm < 60):
        raise ValueError(f"invalid time {value!r}")
    return hh, mm


def password_problem(pw: str) -> str | None:
    """Tasmota WebPassword: max 32 chars; ';' would split a Backlog."""
    if not pw:
        return None
    if len(pw) > 32:
        return "web_password is longer than 32 characters"
    if ";" in pw or pw != pw.strip():
        return "web_password must not contain ';' or start/end with a space"
    if len(pw) < 4:
        return "web_password is shorter than 4 characters"
    return None
