"""Periodic jobs: polling, nightly backups, OTA window, offline notices, HA registry."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime

from .config import parse_hhmm
from .fleet import Fleet

_LOG = logging.getLogger(__name__)


async def run(fleet: Fleet) -> None:
    o, marks = fleet.o, fleet.store.marks
    last_poll = last_registry = 0.0
    await fleet.refresh_release()
    while True:
        now_ts = time.time()
        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        try:
            if now_ts - last_poll >= o.poll_interval_min * 60:
                last_poll = now_ts
                await fleet.poll_all()
                await check_offline(fleet)
            if now_ts - last_registry >= 900:
                last_registry = now_ts
                await sync_registry(fleet)
            await fleet.refresh_release()
            if o.backup_enabled:
                hh, mm = parse_hhmm(o.backup_time)
                due = (now.hour, now.minute) >= (hh, mm) and marks.get("backup_day") != today
                if due and any(d["online"] for d in fleet.store.devices.values()):
                    marks["backup_day"] = today
                    await fleet.backup_all()
            if o.ota_auto and marks.get("ota_day") != today:
                counts = await fleet.auto_update_run()
                if counts:  # ran (or release still too new): once per day is enough
                    marks["ota_day"] = today
                    fleet.store.save()
        except Exception:  # noqa: BLE001 - keep the scheduler alive
            _LOG.exception("scheduler step failed")
        await asyncio.sleep(30)


async def check_offline(fleet: Fleet) -> None:
    hours = fleet.o.notify_offline_h
    if hours <= 0:
        return
    now = time.time()
    for dev in fleet.store.devices.values():
        if dev["online"] or dev["flag"] in ("winter", "skip") or not dev["offline_since"]:
            continue
        if now - dev["offline_since"] >= hours * 3600 and now - dev["notified_offline"] >= 86400:
            dev["notified_offline"] = now
            since = datetime.fromtimestamp(dev["offline_since"]).strftime("%d.%m. %H:%M")
            await fleet.ha.notify("Tasmota Fleet", f"{dev['name'] or dev['ip']} ({dev['ip']}) "
                                  f"is offline since {since}.", f"tasmota_fleet_offline_{dev['id']}")


async def sync_registry(fleet: Fleet) -> None:
    reg = await fleet.ha.registry()
    for dev in fleet.store.devices.values():
        info = reg.get(dev["mac"])
        if info:
            dev["ha_device_id"], dev["ha_area"] = info["device_id"], info["area"]
