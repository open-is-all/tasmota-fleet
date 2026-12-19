"""The fleet: polling, passwords, backups, OTA updates and batch changes."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import aiohttp

from .config import Options
from .ha import HomeAssistant
from .store import Store, flatten_sensors
from .tasmota import AuthRequired, TasmotaClient, TasmotaError
from .versions import (Release, auto_update_reason, in_window, is_older, parse_version,
                       release_ota_url, version_str)

_LOG = logging.getLogger(__name__)
ADMIN = "admin"  # Tasmota's web user name is fixed
BACKUP_SPACING_S = 20  # seconds between config downloads in a backup run
RELEASE_API = "https://api.github.com/repos/arendst/Tasmota/releases/latest"
RESTART_CMDS = {
    "module", "template", "gpio", "mqtthost", "mqttport", "mqttuser", "mqttpassword",
    "mqttclient", "topic", "grouptopic", "fulltopic", "hostname", "ssid1", "ssid2",
    "password1", "password2", "ipaddress1", "ipaddress2", "ipaddress3", "ipaddress4",
    "restart", "reset",
}
NO_VERIFY = {"backlog", "restart", "reset", "upgrade", "webpassword", "mqttpassword",
             "password1", "password2", "power", "power1", "power2", "power3", "power4"}
MAX_SCAN_HOSTS = 1024


class Fleet:
    def __init__(self, opts: Options, store: Store, session: aiohttp.ClientSession, ha: HomeAssistant):
        self.o = opts
        self.store = store
        self.http = session
        self.dev = TasmotaClient(session)
        self.ha = ha
        self.release: Release | None = None
        self.release_checked = 0.0
        self.update_lock = asyncio.Lock()
        self.batch_lock = asyncio.Lock()
        self.busy: dict[str, str] = {}          # device id -> "update" / "backup" / "batch"
        self.listeners: list[Callable[[dict], None]] = []  # called on device change
        self.scan_running = False

    # --- helpers -----------------------------------------------------------------
    def log(self, level: str, text: str, dev: dict | None = None) -> None:
        name = (dev or {}).get("name") or (dev or {}).get("ip") or ""
        self.store.event(level, text, (dev or {}).get("id", ""))
        getattr(_LOG, "warning" if level == "warn" else level, _LOG.info)(
            "%s%s", f"[{name}] " if name else "", text)

    def changed(self, dev: dict) -> None:
        for fn in self.listeners:
            try:
                fn(dev)
            except Exception:  # noqa: BLE001 - a listener must never break the fleet
                _LOG.exception("listener failed")

    def password_for(self, dev: dict) -> str:
        return dev.get("password_override") or self.o.web_password

    async def cmd(self, dev: dict, command: str) -> dict:
        return await self.dev.cmd(dev["ip"], command, ADMIN, self.password_for(dev))

    # --- polling -----------------------------------------------------------------
    async def poll(self, dev: dict) -> bool:
        if not dev["ip"]:
            return False
        try:
            st = await self.cmd(dev, "Status 0")
        except AuthRequired:
            dev["auth"] = "wrong"
            self._mark_online(dev, True)
            self.changed(dev)
            return True
        except TasmotaError:
            self._mark_online(dev, False)
            self.changed(dev)
            return False
        self.apply_status(dev, st)
        self.store.rekey(dev)
        self._mark_online(dev, True)
        if dev["auth"] in ("unknown", "wrong"):
            dev["auth"] = "ok" if self.password_for(dev) else "open"
        if self.o.enforce_password:
            await self.ensure_password(dev)
        self.changed(dev)
        return True

    def apply_status(self, dev: dict, st: dict) -> None:
        s = st.get("Status", {})
        fwr = st.get("StatusFWR", {})
        net = st.get("StatusNET", {})
        sts = st.get("StatusSTS", {})
        prm = st.get("StatusPRM", {})
        name = s.get("DeviceName") or (s.get("FriendlyName") or [""])[0]
        dev.update({k: v for k, v in {
            "name": name, "topic": s.get("Topic"), "fw": version_str(fwr.get("Version")),
            "hardware": fwr.get("Hardware"), "hostname": net.get("Hostname"),
            "ota_url": prm.get("OtaUrl"), "uptime": sts.get("UptimeSec"),
            "rssi": (sts.get("Wifi") or {}).get("RSSI"),
        }.items() if v not in (None, "")})
        mac = re.sub(r"[^0-9a-f]", "", (net.get("Mac") or "").lower())
        if mac and not dev["mac"]:
            dev["mac"] = mac
        self.apply_state(dev, sts)
        sns = st.get("StatusSNS")
        if isinstance(sns, dict):
            self.apply_sensors(dev, sns)

    def apply_state(self, dev: dict, sts: dict) -> None:
        power = {k: v for k, v in sts.items() if re.fullmatch(r"POWER\d*", k)}
        if power:
            dev["power"] = power
        if "Wifi" in sts:
            dev["rssi"] = sts["Wifi"].get("RSSI", dev["rssi"])

    def apply_sensors(self, dev: dict, sns: dict) -> None:
        values = flatten_sensors(sns)
        dev["sensors"] = values
        for k, v in values.items():
            self.store.add_reading(dev["id"], k, v)

    def _mark_online(self, dev: dict, online: bool) -> None:
        now = time.time()
        if online:
            if not dev["online"] and dev["offline_since"]:
                self.log("info", "online again", dev)
            dev.update(online=True, last_seen=now, offline_since=0, notified_offline=0)
        else:
            if dev["online"] or not dev["offline_since"]:
                dev["offline_since"] = now
                level = "info" if dev["flag"] in ("winter", "skip") else "warn"
                self.log(level, "offline" + (f" ({dev['flag']})" if dev["flag"] else ""), dev)
            dev["online"] = False

    async def poll_all(self) -> None:
        sem = asyncio.Semaphore(8)

        async def one(d):
            async with sem:
                if d["id"] not in self.busy:
                    await self.poll(d)

        await asyncio.gather(*(one(d) for d in list(self.store.devices.values())))
        self.store.save()

    # --- discovery ---------------------------------------------------------------
    def on_discovery(self, cfg: dict) -> dict | None:
        """Tasmota native MQTT discovery payload (tasmota/discovery/<mac>/config)."""
        ip, mac = cfg.get("ip"), cfg.get("mac")
        if not ip or not mac:
            return None
        known = self.store.find(mac=mac) is not None
        dev = self.store.upsert(mac=mac, ip=ip, name=cfg.get("dn"), hostname=cfg.get("hn"),
                                topic=cfg.get("t"), fulltopic=cfg.get("ft"), module=cfg.get("md"),
                                fw=version_str(cfg.get("sw")))
        if not dev["source"]:
            dev["source"] = "mqtt"
        if not known:
            self.log("info", f"found via MQTT ({ip})", dev)
        return dev

    async def scan(self, networks: list[str] | None = None) -> int:
        if self.scan_running:
            return 0
        self.scan_running = True
        found = 0
        try:
            hosts: list[str] = []
            networks = networks or self.o.scan_networks or self.known_networks()
            for net in networks:
                try:
                    hosts += [str(h) for h in ipaddress.ip_network(net, strict=False).hosts()]
                except ValueError:
                    self.log("warn", f"scan: invalid network {net!r}")
            hosts = hosts[:MAX_SCAN_HOSTS]
            if not hosts:
                self.log("warn", "scan: no network set and no known devices - add a network in the settings")
                return 0
            self.log("info", f"scan started: {', '.join(networks)} ({len(hosts)} addresses)")
            sem = asyncio.Semaphore(48)
            quick = TasmotaClient(self.http, timeout=2.5)

            async def probe(ip: str):
                nonlocal found
                async with sem:
                    pw = self.o.web_password
                    try:
                        st = await quick.cmd(ip, "Status 0", ADMIN, pw)
                    except AuthRequired:
                        st = None
                    except TasmotaError:
                        return
                    if st is not None and "StatusFWR" not in st:
                        return
                    known = self.store.find(ip=ip)
                    dev = known or self.store.upsert(ip=ip)
                    if st is None:
                        dev["auth"] = "wrong"
                        dev["online"], dev["last_seen"] = True, time.time()
                    else:
                        self.apply_status(dev, st)
                        mac = dev["mac"]
                        dev = self.store.upsert(mac=mac, ip=ip)
                        dev["online"], dev["last_seen"] = True, time.time()
                    if not dev["source"]:
                        dev["source"] = "scan"
                    if not known:
                        found += 1
                        self.log("info", f"found via scan ({ip})", dev)
                    self.changed(dev)

            await asyncio.gather(*(probe(h) for h in hosts))
            self.log("info", f"scan finished: {found} new device(s)")
            self.store.save()
        finally:
            self.scan_running = False
        return found

    def known_networks(self) -> list[str]:
        """The /24 networks of all known devices (used when no scan network is set)."""
        nets = set()
        for d in self.store.devices.values():
            try:
                nets.add(str(ipaddress.ip_network(f"{d['ip'].split(':')[0]}/24", strict=False)))
            except ValueError:
                continue
        return sorted(nets)

    # --- password ----------------------------------------------------------------
    async def ensure_password(self, dev: dict) -> None:
        pw = self.password_for(dev)
        if not pw or not dev["ip"]:
            return
        try:
            if not await self.dev.is_open(dev["ip"]):
                # protected: check that it is our password
                try:
                    await self.cmd(dev, "Status 2")
                    dev["auth"] = "ok"
                except AuthRequired:
                    if dev["auth"] != "wrong":
                        self.log("warn", "has a different web password", dev)
                    dev["auth"] = "wrong"
                return
            await self.dev.cmd(dev["ip"], f"WebPassword {pw}")
            await asyncio.sleep(2)
            if await self.dev.is_open(dev["ip"]):
                self.log("error", "could not set web password", dev)
                dev["auth"] = "open"
            else:
                self.log("info", "web password set", dev)
                dev["auth"] = "ok"
        except TasmotaError:
            pass

    # --- backups -----------------------------------------------------------------
    def backup_path(self, dev: dict) -> Path:
        safe = re.sub(r"[^\w.\-]+", "_", dev["name"] or dev["id"])
        return Path(self.o.backup_dir) / safe

    async def backup(self, dev: dict, reason: str = "") -> bool:
        if not dev["ip"]:
            return False
        try:
            data = await self.dev.download_config(dev["ip"], ADMIN, self.password_for(dev))
        except TasmotaError as exc:
            dev["last_backup_error"] = str(exc)
            self.log("error", f"backup failed: {exc}", dev)
            self.changed(dev)
            return False
        folder = self.backup_path(dev)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        suffix = f"-{reason}" if reason else ""
        target = folder / f"{folder.name}-{stamp}-v{dev['fw'] or 'x'}{suffix}.dmp"
        tmp = target.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
        self.rotate(folder)
        dev["last_backup"], dev["last_backup_error"] = time.time(), ""
        self.log("info", f"backup saved ({len(data)} bytes){' ' + reason if reason else ''}", dev)
        self.changed(dev)
        return True

    def rotate(self, folder: Path) -> None:
        files = sorted(folder.glob("*.dmp"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[max(self.o.backup_keep, 1):]:
            old.unlink(missing_ok=True)

    def list_backups(self, dev: dict) -> list[dict]:
        folder = self.backup_path(dev)
        if not folder.exists():
            return []
        files = sorted(folder.glob("*.dmp"), key=lambda p: p.stat().st_mtime, reverse=True)
        return [{"file": f.name, "size": f.stat().st_size, "ts": f.stat().st_mtime} for f in files]

    async def backup_all(self) -> tuple[int, int]:
        ok = bad = 0
        first = True
        for dev in list(self.store.devices.values()):
            if not dev["online"] or dev["id"] in self.busy:
                continue
            if not first:
                # /dl needs HTTP Basic auth; spacing the downloads keeps IDS/IPS
                # brute-force rules (several Basic logins per minute) quiet.
                await asyncio.sleep(BACKUP_SPACING_S)
            first = False
            self.busy[dev["id"]] = "backup"
            try:
                if await self.backup(dev):
                    ok += 1
                else:
                    bad += 1
            finally:
                self.busy.pop(dev["id"], None)
        self.log("info" if not bad else "warn", f"backup run: {ok} ok, {bad} failed")
        self.store.save()
        return ok, bad

    # --- releases & updates ------------------------------------------------------
    async def refresh_release(self, force: bool = False) -> Release | None:
        if not force and self.release and time.time() - self.release_checked < 6 * 3600:
            return self.release
        try:
            async with self.http.get(RELEASE_API, headers={"User-Agent": "tasmota-fleet",
                                                           "Accept": "application/vnd.github+json"},
                                     timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status != 200:
                    raise TasmotaError(f"GitHub HTTP {r.status}")
                j = await r.json()
            pub = datetime.fromisoformat(j["published_at"].replace("Z", "+00:00"))
            notes = re.sub(r"\s+", " ", j.get("body") or "")[:240]
            new = Release(version_str(j["tag_name"]), pub, j.get("html_url", ""), notes)
            if not self.release or new.version != self.release.version:
                self.log("info", f"latest Tasmota release: {new.version} "
                                 f"(published {pub:%Y-%m-%d %H:%M} UTC)")
            self.release, self.release_checked = new, time.time()
        except (aiohttp.ClientError, TimeoutError, OSError, KeyError, ValueError, TasmotaError) as exc:
            self.log("warn", f"release check failed: {exc}")
            self.release_checked = time.time() - 6 * 3600 + 900  # retry in 15 min
        return self.release

    def update_available(self, dev: dict) -> bool:
        return bool(self.release and is_older(dev["fw"], self.release.version))

    async def stop_switch_on(self) -> str | None:
        """None if updates may run, else the reason."""
        ent = self.o.ota_stop_entity
        if not ent:
            return None
        state = await self.ha.state(ent)
        if state == "off":
            return None
        return f"stop switch {ent} is {state or 'unavailable'}"

    async def update(self, dev: dict, *, manual: bool = False) -> bool:
        """Back up, switch dev OtaUrl to release, upgrade, verify, re-check password."""
        async with self.update_lock:
            rel = await self.refresh_release()
            if rel is None:
                self.log("error", "update skipped: latest release unknown", dev)
                return False
            blocked = await self.stop_switch_on()
            if blocked:
                self.log("warn", f"update blocked: {blocked}", dev)
                if manual:
                    await self.ha.notify("Tasmota Fleet", f"Update for {dev['name']} blocked: {blocked}",
                                         "tasmota_fleet_blocked")
                return False
            if not is_older(dev["fw"], rel.version):
                return True
            v = parse_version(dev["fw"])
            if v and v[0] < 12:
                self.log("error", f"update skipped: firmware {dev['fw']} needs Tasmota's migration "
                                  "path, update this device by hand", dev)
                return False
            self.busy[dev["id"]] = "update"
            self.changed(dev)
            old = dev["fw"]
            result = "failed"
            try:
                if not await self.backup(dev, "pre-update"):
                    self.log("error", "update skipped: backup before update failed", dev)
                    return False
                url = (await self.cmd(dev, "OtaUrl")).get("OtaUrl", "")
                new_url = release_ota_url(url)
                if not new_url:
                    self.log("error", f"update skipped: unknown OtaUrl {url!r} (custom build?)", dev)
                    return False
                if new_url != url:
                    await self.cmd(dev, f"OtaUrl {new_url}")
                    self.log("info", f"OtaUrl set to {new_url}", dev)
                self.log("info", f"update started: {old} -> {rel.version}", dev)
                await self.cmd(dev, "Upgrade 1")
                got = ""
                for _ in range(40):  # ~7 min; ESP8266 two-step (minimal) upgrades take a while
                    await asyncio.sleep(10)
                    try:
                        got = version_str((await self.cmd(dev, "Status 2")).get("StatusFWR", {}).get("Version"))
                    except TasmotaError:
                        continue
                    if not is_older(got, rel.version):
                        break
                if got and not is_older(got, rel.version):
                    dev["fw"] = got
                    result = "ok"
                    self.log("info", f"update ok: now {got}", dev)
                else:
                    self.log("error", f"update failed: version after upgrade {got or 'offline'} "
                                      f"(was {old})", dev)
                    await self.ha.notify("Tasmota Fleet", f"Update of {dev['name']} failed "
                                         f"(version {got or 'offline'}, was {old}).",
                                         f"tasmota_fleet_update_{dev['id']}")
                if self.o.enforce_password:
                    await self.ensure_password(dev)
                return result == "ok"
            except TasmotaError as exc:
                self.log("error", f"update failed: {exc}", dev)
                return False
            finally:
                dev["last_update"] = {"ts": time.time(), "from": old, "to": rel.version, "result": result}
                self.busy.pop(dev["id"], None)
                self.store.save()
                self.changed(dev)

    async def auto_update_run(self, *, ignore_window: bool = False) -> dict[str, int]:
        """Update every device the policy allows. Called by the scheduler or by hand."""
        now = datetime.now(timezone.utc)
        if not ignore_window and not in_window(datetime.now(), self.o.ota_days,
                                                self.o.ota_window_start, self.o.ota_window_end):
            return {}
        blocked = await self.stop_switch_on()
        if blocked:
            if ignore_window:
                self.log("warn", f"update run skipped: {blocked}")
            return {}
        rel = await self.refresh_release(force=time.time() - self.release_checked > 3600)
        counts: dict[str, int] = {}
        for dev in list(self.store.devices.values()):
            await self.poll(dev)
            reason = auto_update_reason(installed=dev["fw"], release=rel, now=now,
                                        min_age_h=self.o.ota_min_age_h, flag=dev["flag"],
                                        online=dev["online"])
            if reason == "too_new":
                self.log("info", f"update run: release {rel.version} is younger than "
                                 f"{self.o.ota_min_age_h} h, waiting")
                return {"too_new": 1}
            if reason:
                counts[reason] = counts.get(reason, 0) + 1
                continue
            ok = await self.update(dev)
            key = "updated" if ok else "failed"
            counts[key] = counts.get(key, 0) + 1
        self.log("info", "update run finished: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
        return counts

    # --- control -----------------------------------------------------------------
    async def power(self, dev: dict, output: str, action: str = "TOGGLE") -> dict:
        if not re.fullmatch(r"POWER\d*", output) or action.upper() not in ("ON", "OFF", "TOGGLE"):
            raise ValueError("bad power command")
        res = await self.cmd(dev, f"{output} {action.upper()}")
        dev["power"].update({k: v for k, v in res.items() if k.startswith("POWER")})
        self.changed(dev)
        return res

    async def console(self, dev: dict, command: str) -> dict:
        res = await self.cmd(dev, command)
        self.log("info", f"console: {command.split(' ')[0]}", dev)
        return res

    # --- staged batch changes ----------------------------------------------------
    @staticmethod
    def fill(template: str, dev: dict) -> str:
        mac = dev.get("mac") or ""
        values = {"name": dev.get("name") or "", "ip": dev.get("ip") or "", "mac": mac,
                  "mac6": mac[-6:], "topic": dev.get("topic") or "",
                  "hostname": dev.get("hostname") or "", "area": dev.get("ha_area") or ""}
        return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: values.get(m.group(1), m.group(0)), template)

    def stage(self, device_ids: list[str], commands: list[dict]) -> list[dict]:
        added = []
        for dev_id in device_ids:
            dev = self.store.devices.get(dev_id)
            if not dev:
                continue
            for c in commands:
                cmd = (c.get("command") or "").strip()
                if not re.fullmatch(r"[A-Za-z][\w]*", cmd):
                    raise ValueError(f"invalid command {cmd!r}")
                value = self.fill(str(c.get("value") or ""), dev)
                # replace an older pending change (from an earlier staging) of the same command
                fresh = {a["id"] for a in added}
                self.store.pending = [p for p in self.store.pending
                                      if p["id"] in fresh or not (
                                          p["device"] == dev_id and p["command"].lower() == cmd.lower()
                                          and p["status"] != "ok")]
                item = {"id": uuid.uuid4().hex[:10], "device": dev_id, "command": cmd, "value": value,
                        "status": "pending", "error": "", "old": None, "ts": time.time()}
                self.store.pending.append(item)
                added.append(item)
        self.store.save()
        return added

    async def run_pending(self) -> dict[str, int]:
        async with self.batch_lock:
            by_dev: dict[str, list[dict]] = {}
            for p in self.store.pending:
                if p["status"] in ("pending", "failed"):
                    by_dev.setdefault(p["device"], []).append(p)
            counts = {"ok": 0, "failed": 0}
            for dev_id, items in by_dev.items():
                dev = self.store.devices.get(dev_id)
                if not dev:
                    continue
                self.busy[dev_id] = "batch"
                try:
                    await self._run_device(dev, items, counts)
                finally:
                    self.busy.pop(dev_id, None)
                    self.store.save()
                    self.changed(dev)
            self.log("info", f"batch run: {counts['ok']} ok, {counts['failed']} failed")
            return counts

    async def _run_device(self, dev: dict, items: list[dict], counts: dict[str, int]) -> None:
        normal = [p for p in items if p["command"].lower() not in RESTART_CMDS]
        restart = [p for p in items if p["command"].lower() in RESTART_CMDS]
        for p in normal:
            await self._apply_one(dev, p, counts)
        if not restart:
            return
        for p in restart:  # remember old values before the device restarts
            try:
                p["old"] = _value_of(await self.cmd(dev, p["command"]), p["command"])
            except TasmotaError:
                pass
        backlog = "; ".join(f"{p['command']} {p['value']}".strip() for p in restart)
        try:
            await self.cmd(dev, f"Backlog {backlog}")
        except TasmotaError as exc:
            for p in restart:
                _fail(p, str(exc), counts)
            return
        back = False
        for _ in range(18):  # up to 3 minutes
            await asyncio.sleep(10)
            try:
                await self.cmd(dev, "Status 2")
                back = True
                break
            except TasmotaError:
                continue
        for p in restart:
            if not back:
                _fail(p, "device did not come back after restart", counts)
                continue
            await self._verify(dev, p, counts)

    async def _apply_one(self, dev: dict, p: dict, counts: dict[str, int]) -> None:
        try:
            if p["command"].lower() not in NO_VERIFY:
                p["old"] = _value_of(await self.cmd(dev, p["command"]), p["command"])
            await self.cmd(dev, f"{p['command']} {p['value']}".strip())
        except TasmotaError as exc:
            _fail(p, str(exc), counts)
            return
        await self._verify(dev, p, counts)

    async def _verify(self, dev: dict, p: dict, counts: dict[str, int]) -> None:
        if p["command"].lower() in NO_VERIFY or not p["value"]:
            p.update(status="ok", error="")
            counts["ok"] += 1
            return
        try:
            now = _value_of(await self.cmd(dev, p["command"]), p["command"])
        except TasmotaError as exc:
            _fail(p, f"read back failed: {exc}", counts)
            return
        if same_value(p["command"], p["value"], now):
            p.update(status="ok", error="")
            counts["ok"] += 1
        else:
            _fail(p, f"read back {now!r}", counts)


def _fail(p: dict, msg: str, counts: dict[str, int]) -> None:
    p.update(status="failed", error=msg)
    counts["failed"] += 1


def _value_of(res: dict, command: str) -> Any:
    for k, v in res.items():
        if k.lower() == command.lower():
            return v
    return res if len(res) != 1 else next(iter(res.values()))


def same_value(command: str, wanted: str, got: Any) -> bool:
    """Loose comparison of a written value and what the device reports back."""
    if isinstance(got, dict):
        if "Rules" in got:  # Rule<x> answers with a dict
            w = wanted.strip()
            if w.upper() in ("ON", "OFF", "1", "0"):
                return _norm(got.get("State")) == _norm(w)
            return " ".join(str(got["Rules"]).split()).lower() == " ".join(w.split()).lower()
        return True  # e.g. Timer dicts: accept, the device parsed it
    return _norm(got) == _norm(wanted)


def _norm(v: Any) -> str:
    s = " ".join(str(v).split()).strip('"').upper()
    return {"ON": "1", "OFF": "0", "TRUE": "1", "FALSE": "0"}.get(s, s)
