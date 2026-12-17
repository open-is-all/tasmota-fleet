"""Entry point: python -m tasmota_fleet"""

from __future__ import annotations

import asyncio
import logging
import os
import signal

import aiohttp
from aiohttp import web

from . import __version__, scheduler
from .config import DATA_DIR, Options, password_problem
from .fleet import Fleet
from .ha import HomeAssistant
from .mqtt import MqttBridge
from .store import Store
from .web import create_app

_LOG = logging.getLogger("tasmota_fleet")


async def main() -> None:
    opts = Options.load()
    logging.basicConfig(level=getattr(logging, opts.log_level.upper(), logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    _LOG.info("Tasmota Fleet %s starting", __version__)
    problem = password_problem(opts.web_password)
    if problem:
        _LOG.error("%s - password enforcement disabled", problem)
        opts.enforce_password = False
    if opts.enforce_password and not opts.web_password:
        _LOG.warning("enforce_password is on but web_password is empty - nothing to enforce")
        opts.enforce_password = False

    store = Store(DATA_DIR)
    # Own User-Agent: the default "Python/x aiohttp/y" trips IDS scanner signatures
    # (e.g. UniFi IDS "Scanning Activity") on every poll of the Tasmota devices.
    headers = {"User-Agent": f"TasmotaFleet/{__version__}"}
    async with aiohttp.ClientSession(headers=headers) as session:
        ha = HomeAssistant(session)
        fleet = Fleet(opts, store, session, ha)

        mqtt_settings = None
        if opts.mqtt_host:
            mqtt_settings = {"host": opts.mqtt_host, "port": opts.mqtt_port,
                             "username": opts.mqtt_user, "password": opts.mqtt_password}
        else:
            mqtt_settings = await ha.mqtt_service()
        bridge = MqttBridge(fleet, mqtt_settings) if mqtt_settings else None
        if not bridge:
            _LOG.warning("no MQTT broker found - discovery by network scan only, no HA entities")

        app = create_app(fleet, bridge)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("TF_PORT", "8099"))).start()

        tasks = [asyncio.create_task(scheduler.run(fleet))]
        if bridge:
            tasks.append(asyncio.create_task(bridge.run()))
        if opts.scan_networks and not store.devices:
            tasks.append(asyncio.create_task(fleet.scan()))

        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        await stop.wait()
        _LOG.info("stopping")
        for t in tasks:
            t.cancel()
        store.save()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
