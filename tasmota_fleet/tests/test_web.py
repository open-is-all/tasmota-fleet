import os

from aiohttp.test_utils import TestClient, TestServer

from tasmota_fleet.web import create_app, ha_suggestions

from test_fleet import env  # noqa: F401  (fixture)


async def test_api_roundtrip(env, monkeypatch):
    f, dev, sim, _ = env
    monkeypatch.setenv("TF_DEV", "1")
    async with TestClient(TestServer(create_app(f))) as c:
        r = await c.post("/api/devices", json={"ip": "not-an-ip"})
        assert r.status == 400
        r = await c.post(f"/api/devices/{dev['id']}/refresh")
        assert r.status == 200
        dev_id = (await r.json())["id"]
        st = await (await c.get("/api/state")).json()
        assert st["devices"][0]["update"] is True and "password_override" not in st["devices"][0]
        r = await c.post(f"/api/devices/{dev_id}/power", json={"output": "POWER"})
        assert (await r.json())["POWER"] == "ON"
        r = await c.patch(f"/api/devices/{dev_id}", json={"flag": "winter", "password_override": "a;b"})
        assert r.status == 400
        r = await c.post(f"/api/devices/{dev_id}/backup")
        assert r.status == 200
        files = await (await c.get(f"/api/devices/{dev_id}/backups")).json()
        r = await c.get(f"/api/devices/{dev_id}/backups/{files[0]['file']}")
        assert r.status == 200 and len(await r.read()) == 4096
        r = await c.get(f"/api/devices/{dev_id}/backups/..%2Fx.dmp")
        assert r.status in (400, 404)
        r = await c.get("/")
        assert r.status == 200 and "Tasmota Fleet" in await r.text()
        r = await c.get("/static/app.js")
        assert r.status == 200


async def test_ingress_only(env, monkeypatch):
    f, *_ = env
    monkeypatch.delenv("TF_DEV", raising=False)
    async with TestClient(TestServer(create_app(f), host="127.0.0.1")) as c:
        assert (await c.get("/api/state")).status == 200  # localhost allowed


def test_suggestions():
    s = ha_suggestions({"time_zone": "Europe/Berlin", "latitude": 50.1, "longitude": 8.6,
                        "unit_system": {"temperature": "°C"}})
    cmds = {c["command"]: c["value"] for c in s["commands"]}
    assert cmds["Timezone"] == "99" and cmds["TimeDst"] == "0,0,3,1,2,120" and cmds["SetOption8"] == "0"
