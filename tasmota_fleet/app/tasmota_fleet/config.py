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
    def load(cls, path: Path | None = None, overrides: Path | None = None) -> "Options":
        path = path or DATA_DIR / "options.json"
        raw = {}
        if path.exists():
            raw = json.loads(path.read_text() or "{}")
        known = {k: v for k, v in raw.items() if k in cls.__dataclass_fields__ and v is not None}
        ov = overrides if overrides is not None else DATA_DIR / "settings.json"
        if ov.exists():
            try:
                extra = json.loads(ov.read_text() or "{}")
            except json.JSONDecodeError:
                extra = {}
            known.update({k: v for k, v in extra.items() if k in EDITABLE})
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


# Options that can also be changed in the app's own settings page (stored in /data/settings.json,
# they win over the values from the app configuration tab).
EDITABLE = {
    "web_password": str, "enforce_password": bool, "scan_networks": list, "poll_interval_min": int,
    "backup_enabled": bool, "backup_dir": str, "backup_time": str, "backup_keep": int,
    "ota_auto": bool, "ota_min_age_h": int, "ota_days": list, "ota_window_start": str,
    "ota_window_end": str, "ota_stop_entity": str, "notify_offline_h": int,
}
LIMITS = {"poll_interval_min": (1, 60), "backup_keep": (1, 100), "ota_min_age_h": (0, 720),
          "notify_offline_h": (0, 720)}


def validate_settings(data: dict) -> dict:
    """Check user-edited settings; returns the cleaned dict or raises ValueError."""
    import ipaddress
    out: dict = {}
    for k, v in data.items():
        if k not in EDITABLE:
            continue
        typ = EDITABLE[k]
        if typ is bool:
            v = bool(v)
        elif typ is int:
            v = int(v)
            lo, hi = LIMITS[k]
            if not lo <= v <= hi:
                raise ValueError(f"{k}: {lo}-{hi}")
        elif typ is list:
            v = [str(x).strip() for x in (v or []) if str(x).strip()]
        else:
            v = str(v).strip()
        if k in ("backup_time", "ota_window_start", "ota_window_end"):
            parse_hhmm(v)
        if k == "ota_days" and any(d not in WEEKDAYS for d in v):
            raise ValueError("ota_days")
        if k == "scan_networks":
            for n in v:
                ipaddress.ip_network(n, strict=False)
        if k == "backup_dir":
            norm = str(Path(v))
            if not (norm.startswith("/share/") or norm.startswith("/media/")) or ".." in Path(v).parts:
                raise ValueError("backup_dir must be below /share or /media")
            v = norm
        if k == "web_password":
            problem = password_problem(v)
            if problem:
                raise ValueError(problem)
        out[k] = v
    return out
