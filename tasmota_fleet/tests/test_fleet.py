import asyncio
import time
from datetime import datetime, timedelta, timezone

import aiohttp
import pytest
from aiohttp.test_utils import TestServer

from tasmota_fleet import fleet as fleet_mod
from tasmota_fleet.config import Options
from tasmota_fleet.fleet import Fleet
from tasmota_fleet.store import Store
from tasmota_fleet.versions import Release

from fake_tasmota import FakeTasmota


class FakeHA:
    available = False

    def __init__(self, stop="off"):
        self.stop = stop
        self.notes = []

    async def state(self, entity):
        return self.stop

    async def notify(self, *a, **k):
        self.notes.append(a)


@pytest.fixture
async def env(tmp_path, monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(fleet_mod.asyncio, "sleep", lambda s: real_sleep(0))
    dev_sim = FakeTasmota()
    server = TestServer(dev_sim.app())
    await server.start_server()
    opts = Options(web_password="geheim123", enforce_password=True, backup_dir=str(tmp_path / "bk"),
                   backup_keep=2, ota_stop_entity="input_boolean.stop")
    store = Store(tmp_path / "data")
    async with aiohttp.ClientSession() as session:
        ha = FakeHA()
        f = Fleet(opts, store, session, ha)
        f.release = Release("16.0.0", datetime.now(timezone.utc) - timedelta(hours=72), "u")
        f.release_checked = time.time()
        dev = store.upsert(ip=f"127.0.0.1:{server.port}")
        yield f, dev, dev_sim, ha
    await server.close()


async def test_poll_sets_password_and_reads_status(env):
    f, dev, sim, _ = env
    assert await f.poll(dev)
    assert sim.password == "geheim123"
    assert dev["auth"] == "ok" and dev["fw"] == "15.4.0.2" and dev["mac"] == "aabbccddeeff"
    assert dev["power"] == {"POWER": "OFF"} and dev["sensors"]["AM2301.Temperature"] == 21.5
    assert f.update_available(dev)


async def test_wrong_password_is_reported(env):
    f, dev, sim, _ = env
    sim.password = "other"
    await f.poll(dev)
    assert dev["auth"] == "wrong" and sim.password == "other"


async def test_backup_and_rotation(env, tmp_path):
    f, dev, _, _ = env
    await f.poll(dev)
    for i in range(3):
        assert await f.backup(dev, f"t{i}")
    files = f.list_backups(dev)
    assert len(files) == 2 and all(x["size"] == 4096 for x in files)


async def test_update_flow(env):
    f, dev, sim, _ = env
    await f.poll(dev)
    assert await f.update(dev)
    assert sim.ota == "http://ota.tasmota.com/tasmota/release/tasmota.bin.gz"
    assert dev["fw"] == "16.0.0" and dev["last_update"]["result"] == "ok"
    assert any("pre-update" in b["file"] for b in f.list_backups(dev))


async def test_update_blocked_by_stop_switch(env):
    f, dev, sim, ha = env
    await f.poll(dev)
    ha.stop = "on"
    assert not await f.update(dev, manual=True)
    assert sim.version == "15.4.0.2" and ha.notes


async def test_update_refuses_custom_ota(env):
    f, dev, sim, _ = env
    sim.ota = "http://10.0.0.1/custom.bin"
    await f.poll(dev)
    assert not await f.update(dev)
    assert "Upgrade 1" not in sim.commands


async def test_auto_run_respects_age(env):
    f, dev, sim, _ = env
    await f.poll(dev)
    f.release = Release("16.0.0", datetime.now(timezone.utc) - timedelta(hours=5), "u")
    counts = await f.auto_update_run(ignore_window=True)
    assert counts == {"too_new": 1} and sim.version == "15.4.0.2"


async def test_batch_with_verify_and_restart(env):
    f, dev, sim, _ = env
    await f.poll(dev)
    f.stage([dev["id"]], [{"command": "PowerOnState", "value": "1"},
                          {"command": "Hostname", "value": "tas-{{mac6}}"},
                          {"command": "Rule1", "value": "ON Power1#State DO Publish x ENDON"},
                          {"command": "Rule1", "value": "1"}])
    counts = await f.run_pending()
    assert counts == {"ok": 4, "failed": 0}
    assert sim.values["PowerOnState"] == 1 and sim.values["Hostname"] == "tas-ddeeff"
    assert sim.rules["Rule1"]["State"] == "ON" and "Publish" in sim.rules["Rule1"]["Rules"]
    # restart-type commands go last, as a Backlog
    assert sim.commands.index("Backlog Hostname tas-ddeeff") > sim.commands.index("PowerOnState 1")


async def test_bad_command_rejected(env):
    f, dev, _, _ = env
    with pytest.raises(ValueError):
        f.stage([dev["id"]], [{"command": "Power;Reset", "value": ""}])
