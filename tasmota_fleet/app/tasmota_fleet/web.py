"""HTTP API and static UI, served through Home Assistant ingress only."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

from aiohttp import web

from . import __version__
from .config import EDITABLE, validate_settings
from .fleet import Fleet
from .store import FLAGS
from .tasmota import TasmotaError

_LOG = logging.getLogger(__name__)
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
INGRESS_IP = "172.30.32.2"
_tasks: set[asyncio.Task] = set()


def _bg(coro) -> None:
    t = asyncio.create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


@web.middleware
async def only_ingress(request: web.Request, handler):
    if os.environ.get("TF_DEV") != "1":
        remote = request.remote or ""
        if remote not in (INGRESS_IP, "127.0.0.1", "::1"):
            raise web.HTTPForbidden(text="ingress only")
    return await handler(request)


def public_device(fleet: Fleet, d: dict) -> dict[str, Any]:
    out = {k: v for k, v in d.items() if k != "password_override"}
    out["has_password_override"] = bool(d.get("password_override"))
    out["update"] = fleet.update_available(d)
    out["busy"] = fleet.busy.get(d["id"], "")
    return out


def create_app(fleet: Fleet, bridge=None) -> web.Application:
    app = web.Application(middlewares=[only_ingress])
    r = web.RouteTableDef()
    store = fleet.store

    def dev_or_404(request) -> dict:
        dev = store.devices.get(request.match_info["id"])
        if not dev:
            raise web.HTTPNotFound(text="unknown device")
        return dev

    async def body(request) -> dict:
        try:
            data = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="JSON expected")
        if not isinstance(data, dict):
            raise web.HTTPBadRequest(text="object expected")
        return data

    @r.get("/api/state")
    async def state(request):
        rel = fleet.release
        o = fleet.o
        return web.json_response({
            "version": __version__,
            "devices": [public_device(fleet, d) for d in store.devices.values()],
            "pending": store.pending,
            "release": {"version": rel.version, "published": rel.published.timestamp(),
                        "url": rel.url} if rel else None,
            "mqtt": bool(bridge and bridge.connected),
            "scan_running": fleet.scan_running,
            "options": {"enforce_password": o.enforce_password, "password_set": bool(o.web_password),
                        "scan_networks": o.scan_networks, "backup_dir": o.backup_dir,
                        "backup_time": o.backup_time, "backup_keep": o.backup_keep,
                        "backup_enabled": o.backup_enabled,
                        "ota_auto": o.ota_auto, "ota_min_age_h": o.ota_min_age_h, "ota_days": o.ota_days,
                        "ota_window": f"{o.ota_window_start}-{o.ota_window_end}",
                        "ota_stop_entity": o.ota_stop_entity},
            "now": time.time(),
        })

    @r.get("/api/events")
    async def events(request):
        dev = request.query.get("device", "")
        evs = [e for e in store.events if not dev or e["device"] == dev]
        return web.json_response(evs[-300:][::-1])

    @r.post("/api/scan")
    async def scan(request):
        data = await body(request) if request.can_read_body else {}
        nets = data.get("networks") or None
        _bg(fleet.scan(nets))
        return web.json_response({"started": True})

    @r.post("/api/devices")
    async def add(request):
        ip = str((await body(request)).get("ip", "")).strip()
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            raise web.HTTPBadRequest(text="invalid IP")
        dev = store.upsert(ip=ip)
        dev["source"] = dev["source"] or "manual"
        await fleet.poll(dev)
        store.save()
        return web.json_response(public_device(fleet, dev))

    @r.patch("/api/devices/{id}")
    async def patch(request):
        dev = dev_or_404(request)
        data = await body(request)
        if "flag" in data:
            if data["flag"] not in FLAGS:
                raise web.HTTPBadRequest(text="flag must be '', winter or skip")
            dev["flag"] = data["flag"]
        if "tags" in data:
            dev["tags"] = [str(t)[:30] for t in data["tags"]][:10]
        if "password_override" in data:
            pw = str(data["password_override"])
            if pw and (";" in pw or pw != pw.strip() or len(pw) > 32):
                raise web.HTTPBadRequest(text="password: max 32 chars, no ';', no outer spaces")
            dev["password_override"] = pw
            dev["auth"] = "unknown"
        store.save()
        fleet.changed(dev)
        return web.json_response(public_device(fleet, dev))

    @r.delete("/api/devices/{id}")
    async def delete(request):
        dev = dev_or_404(request)
        store.devices.pop(dev["id"], None)
        store.pending = [p for p in store.pending if p["device"] != dev["id"]]
        store.save()
        if bridge:
            await bridge.forget(dev["id"])
        return web.json_response({"deleted": dev["id"]})

    @r.post("/api/devices/{id}/refresh")
    async def refresh(request):
        dev = dev_or_404(request)
        await fleet.poll(dev)
        store.save()
        return web.json_response(public_device(fleet, dev))

    @r.post("/api/devices/{id}/power")
    async def power(request):
        dev = dev_or_404(request)
        data = await body(request)
        try:
            res = await fleet.power(dev, str(data.get("output", "POWER")), str(data.get("action", "TOGGLE")))
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc))
        except TasmotaError as exc:
            raise web.HTTPBadGateway(text=str(exc))
        return web.json_response(res)

    @r.post("/api/devices/{id}/console")
    async def console(request):
        dev = dev_or_404(request)
        command = str((await body(request)).get("command", "")).strip()
        if not command:
            raise web.HTTPBadRequest(text="empty command")
        try:
            return web.json_response(await fleet.console(dev, command))
        except TasmotaError as exc:
            raise web.HTTPBadGateway(text=str(exc))

    @r.get("/api/devices/{id}/rules")
    async def rules(request):
        dev = dev_or_404(request)
        out: dict[str, Any] = {}
        try:
            for i in (1, 2, 3):
                out[f"Rule{i}"] = (await fleet.cmd(dev, f"Rule{i}")).get(f"Rule{i}")
            t = await fleet.cmd(dev, "Timers")
            for k in ("Timers1", "Timers2", "Timers3", "Timers4"):
                out.update(t.get(k, {}))
            out["Timers"] = t.get("Timers")
        except TasmotaError as exc:
            raise web.HTTPBadGateway(text=str(exc))
        return web.json_response(out)

    @r.get("/api/devices/{id}/telemetry")
    async def telemetry(request):
        dev = dev_or_404(request)
        return web.json_response({"sensors": dev["sensors"], "series": store.readings(dev["id"])})

    @r.post("/api/devices/{id}/backup")
    async def backup(request):
        dev = dev_or_404(request)
        ok = await fleet.backup(dev, "manual")
        store.save()
        if not ok:
            raise web.HTTPBadGateway(text=dev["last_backup_error"])
        return web.json_response({"ok": True})

    @r.get("/api/devices/{id}/backups")
    async def backups(request):
        return web.json_response(fleet.list_backups(dev_or_404(request)))

    @r.get("/api/devices/{id}/backups/{file}")
    async def backup_file(request):
        dev = dev_or_404(request)
        name = request.match_info["file"]
        if not re.fullmatch(r"[\w.\-]+\.dmp", name):
            raise web.HTTPBadRequest(text="bad file name")
        path = fleet.backup_path(dev) / name
        if not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @r.post("/api/devices/{id}/update")
    async def update(request):
        dev = dev_or_404(request)
        if not fleet.update_available(dev):
            raise web.HTTPBadRequest(text="no update available")
        _bg(fleet.update(dev, manual=True))
        return web.json_response({"started": True})

    @r.post("/api/backup_all")
    async def backup_all(request):
        _bg(fleet.backup_all())
        return web.json_response({"started": True})

    @r.post("/api/update_run")
    async def update_run(request):
        _bg(fleet.auto_update_run(ignore_window=True))
        return web.json_response({"started": True})

    @r.post("/api/release/refresh")
    async def release_refresh(request):
        await fleet.refresh_release(force=True)
        return web.json_response({"ok": True})

    @r.post("/api/pending")
    async def stage(request):
        data = await body(request)
        try:
            added = fleet.stage(list(data.get("devices") or []), list(data.get("commands") or []))
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc))
        return web.json_response(added)

    @r.delete("/api/pending/{pid}")
    async def unstage(request):
        pid = request.match_info["pid"]
        store.pending = [p for p in store.pending if p["id"] != pid]
        store.save()
        return web.json_response({"ok": True})

    @r.delete("/api/pending")
    async def clear(request):
        which = request.query.get("status", "")
        store.pending = [p for p in store.pending if which and p["status"] != which]
        store.save()
        return web.json_response({"ok": True})

    @r.post("/api/pending/run")
    async def run_pending(request):
        if fleet.batch_lock.locked():
            raise web.HTTPConflict(text="batch already running")
        _bg(fleet.run_pending())
        return web.json_response({"started": True})

    @r.get("/api/settings")
    async def get_settings(request):
        o = fleet.o
        values = {k: getattr(o, k) for k in EDITABLE if k != "web_password"}
        values["password_set"] = bool(o.web_password)
        values["known_networks"] = fleet.known_networks()
        return web.json_response(values)

    @r.put("/api/settings")
    async def put_settings(request):
        data = await body(request)
        if data.get("web_password") in (None, ""):
            data.pop("web_password", None)  # empty field = keep the current password
        try:
            clean = validate_settings(data)
        except (ValueError, TypeError) as exc:
            raise web.HTTPBadRequest(text=f"invalid setting: {exc}")
        path = store.dir / "settings.json"
        try:
            saved = json.loads(path.read_text()) if path.exists() else {}
        except ValueError:
            saved = {}
        saved.update(clean)
        path.write_text(json.dumps(saved, indent=1))
        for k, v in clean.items():
            setattr(fleet.o, k, v)
        fleet.log("info", "settings changed: " + ", ".join(sorted(k for k in clean if k != "web_password"))
                  + (" (web password)" if "web_password" in clean else ""))
        return web.json_response({"ok": True})

    @r.get("/api/folders")
    async def folders(request):
        """Sub folders below /share and /media, for picking the backup target."""
        base = request.query.get("path", "")
        roots = [Path(p) for p in os.environ.get("TF_FOLDER_ROOTS", "/share:/media").split(":")]
        if not base:
            return web.json_response({"path": "", "folders": [str(r) for r in roots if r.is_dir()]})
        p = Path(base)
        if ".." in p.parts or not any(p == r or r in p.parents for r in roots):
            raise web.HTTPBadRequest(text="outside /share and /media")
        try:
            subs = sorted(str(c) for c in p.iterdir() if c.is_dir() and not c.name.startswith("."))
        except OSError:
            subs = []
        return web.json_response({"path": str(p), "folders": subs})

    @r.get("/api/suggestions")
    async def suggestions(request):
        cfg = await fleet.ha.config()
        return web.json_response(ha_suggestions(cfg))

    @r.get("/")
    async def index(request):
        return web.FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    app.add_routes(r)
    app.router.add_static("/static/", WEB_DIR, append_version=True)
    return app


# Tasmota TimeStd/TimeDst for common zones (hemisphere, week, month, day, hour, offset min)
_TZ_RULES = {
    "CET": ("0,0,10,1,3,60", "0,0,3,1,2,120"),
    "WET": ("0,0,10,1,2,0", "0,0,3,1,1,60"),
    "EET": ("0,0,10,1,4,120", "0,0,3,1,3,180"),
}
_TZ_ZONE = {
    "Europe/Berlin": "CET", "Europe/Vienna": "CET", "Europe/Zurich": "CET", "Europe/Paris": "CET",
    "Europe/Amsterdam": "CET", "Europe/Brussels": "CET", "Europe/Rome": "CET", "Europe/Madrid": "CET",
    "Europe/Luxembourg": "CET", "Europe/Copenhagen": "CET", "Europe/Oslo": "CET",
    "Europe/Stockholm": "CET", "Europe/Prague": "CET", "Europe/Warsaw": "CET",
    "Europe/Budapest": "CET", "Europe/London": "WET", "Europe/Dublin": "WET",
    "Europe/Lisbon": "WET", "Europe/Helsinki": "EET", "Europe/Athens": "EET",
}


def ha_suggestions(cfg: dict) -> dict[str, Any]:
    """Settings suggested from Home Assistant's own configuration."""
    out: list[dict[str, str]] = []
    tz = cfg.get("time_zone") or ""
    zone = _TZ_ZONE.get(tz)
    if zone:
        std, dst = _TZ_RULES[zone]
        out += [{"command": "TimeStd", "value": std}, {"command": "TimeDst", "value": dst},
                {"command": "Timezone", "value": "99"}]
    if cfg.get("latitude") is not None:
        out += [{"command": "Latitude", "value": f"{cfg['latitude']:.4f}"},
                {"command": "Longitude", "value": f"{cfg['longitude']:.4f}"}]
    unit = (cfg.get("unit_system") or {}).get("temperature", "")
    if unit:
        out.append({"command": "SetOption8", "value": "1" if "F" in unit else "0"})
    return {"time_zone": tz, "commands": out}
