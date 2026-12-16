"""A tiny stand-in for a Tasmota device's HTTP API (enough for the tests)."""

from __future__ import annotations

import json

from aiohttp import web


class FakeTasmota:
    def __init__(self, version="15.4.0.2", ota="http://ota.tasmota.com/tasmota/tasmota.bin.gz"):
        self.version = version
        self.target = "16.0.0"
        self.password = ""
        self.ota = ota
        self.values = {"PowerOnState": 3, "Sleep": 50, "Hostname": "fake-%04d"}
        self.rules = {f"Rule{i}": {"State": "OFF", "Once": "OFF", "StopOnError": "OFF",
                                   "Length": 0, "Free": 511, "Rules": ""} for i in (1, 2, 3)}
        self.power = "OFF"
        self.commands: list[str] = []

    def _authed(self, request) -> bool:
        if not self.password:
            return True
        q = request.query
        if q.get("password") == self.password:
            return True
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Basic "):
            import base64
            return base64.b64decode(auth[6:]).decode().split(":", 1)[1] == self.password
        return False

    def status(self):
        return {
            "Status": {"DeviceName": "Fake", "FriendlyName": ["Fake"], "Topic": "fake", "Power": 0},
            "StatusFWR": {"Version": f"{self.version}(release-tasmota)", "Hardware": "ESP8266EX"},
            "StatusNET": {"Hostname": "fake", "IPAddress": "127.0.0.1", "Mac": "AA:BB:CC:DD:EE:FF"},
            "StatusPRM": {"OtaUrl": self.ota},
            "StatusSTS": {"POWER": self.power, "Wifi": {"RSSI": 70}, "UptimeSec": 100},
            "StatusSNS": {"Time": "x", "AM2301": {"Temperature": 21.5, "Humidity": 40}},
        }

    def run(self, cmnd: str):
        self.commands.append(cmnd)
        name, _, arg = cmnd.partition(" ")
        low = name.lower()
        if low == "status":
            st = self.status()
            return st if arg == "0" else {"StatusFWR": st["StatusFWR"]}
        if low == "webpassword":
            self.password = arg
            return {"WebPassword": "****"}
        if low == "otaurl":
            if arg:
                self.ota = arg
            return {"OtaUrl": self.ota}
        if low == "upgrade":
            if "/release/" in self.ota:
                self.version = self.target
            return {"Upgrade": "Version 16.0.0 from " + self.ota}
        if low == "power":
            self.power = {"ON": "ON", "OFF": "OFF"}.get(arg.upper(), "OFF" if self.power == "ON" else "ON")
            return {"POWER": self.power}
        if low.startswith("rule"):
            r = self.rules[name.capitalize()]
            if arg in ("1", "ON"):
                r["State"] = "ON"
            elif arg in ("0", "OFF"):
                r["State"] = "OFF"
            elif arg:
                r["Rules"] = arg
            return {name.capitalize(): r}
        if low == "backlog":
            for part in arg.split(";"):
                self.run(part.strip())
            return {}
        key = next((k for k in self.values if k.lower() == low), name)
        if arg:
            self.values[key] = int(arg) if arg.isdigit() else arg
        return {key: self.values.get(key, "")}

    def app(self) -> web.Application:
        async def cm(request):
            if not self._authed(request):
                return web.Response(text='{"WARNING":"Need user=<username>&password=<password>"}')
            return web.Response(text=json.dumps(self.run(request.query.get("cmnd", ""))))

        async def dl(request):
            if not self._authed(request):
                return web.Response(status=401)
            return web.Response(body=b"\x00\x01" * 2048, content_type="application/octet-stream")

        app = web.Application()
        app.router.add_get("/cm", cm)
        app.router.add_get("/dl", dl)
        return app
