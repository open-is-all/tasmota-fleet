"""Version parsing, release lookup and the OTA policy (pure logic, unit tested)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from .config import WEEKDAYS, parse_hhmm

_VER = re.compile(r"(\d+(?:\.\d+){1,3})")
# Oldest firmware we update directly. Older devices need Tasmota's migration path by hand.
MIN_DIRECT_MAJOR = 12


def parse_version(text: str | None) -> tuple[int, ...] | None:
    """'15.4.0.2(release-tasmota)' -> (15, 4, 0, 2); padded to 4 parts."""
    if not text:
        return None
    m = _VER.search(str(text))
    if not m:
        return None
    parts = [int(p) for p in m.group(1).split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def version_str(text: str | None) -> str:
    m = _VER.search(str(text or ""))
    return m.group(1) if m else ""


def is_older(installed: str | None, latest: str | None) -> bool:
    a, b = parse_version(installed), parse_version(latest)
    return bool(a and b and a < b)


def release_ota_url(url: str) -> str | None:
    """Turn an ota.tasmota.com URL into the matching release URL.

    Development builds use .../tasmota/<file> (or .../development/<file>), releases use
    .../tasmota/release/<file>. Returns None for URLs we do not recognise (custom builds).
    """
    m = re.match(r"^(https?://ota\.tasmota\.com/(tasmota32|tasmota))/(?:(release|development)/)?([\w.\-]+)$",
                 (url or "").strip())
    if not m:
        return None
    base, _, _, fname = m.groups()
    return f"{base}/release/{fname}"


@dataclass
class Release:
    version: str
    published: datetime
    url: str
    notes: str = ""

    def age_hours(self, now: datetime) -> float:
        return (now - self.published).total_seconds() / 3600


def in_window(now: datetime, days: list[str], start: str, end: str) -> bool:
    if WEEKDAYS[now.weekday()] not in days:
        return False
    sh, sm = parse_hhmm(start)
    eh, em = parse_hhmm(end)
    t = now.hour * 60 + now.minute
    s, e = sh * 60 + sm, eh * 60 + em
    return s <= t < e if s <= e else (t >= s or t < e)


def auto_update_reason(*, installed: str | None, release: Release | None, now: datetime,
                       min_age_h: int, flag: str, online: bool) -> str | None:
    """Return None if the device may be updated automatically now, else a short reason."""
    if flag == "skip":
        return "skip"
    if not online:
        return "offline"
    if release is None:
        return "no_release"
    if not is_older(installed, release.version):
        return "current"
    if release.age_hours(now) < min_age_h:
        return "too_new"
    v = parse_version(installed)
    if v and v[0] < MIN_DIRECT_MAJOR:
        return "migration_path"
    return None


def next_release_ripe(release: Release, min_age_h: int) -> datetime:
    return release.published + timedelta(hours=min_age_h)
