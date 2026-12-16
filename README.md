<p align="center"><img src="docs/logo.png" alt="Tasmota Fleet" width="500"></p>

# Tasmota Fleet for Home Assistant

A Home Assistant app (add-on) that looks after all Tasmota devices on your network: discovery, overview, switching, live readings, checked batch configuration, rules and timers, nightly configuration backups, rule-based firmware updates with Home Assistant update entities, and a web password on every device.

[![Add this repository to your Home Assistant instance.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fopen-is-all%2Ftasmota-fleet)

> **Early software.** Test with one or two devices you can easily recover before you enable automatic updates or batch changes on all devices.

## Features

- **Discovery** through Tasmota MQTT discovery and HTTP network scan, or by IP
- **Overview** with status, firmware, Wi-Fi, readings with one-hour chart, switch buttons, backup and password state, filters and tags
- **Batch changes** that are staged first, then written device by device and read back to verify; restart-type settings go last
- **Presets, free commands with placeholders, rules and timers**, suggestions from Home Assistant (time zone, location, unit)
- **Nightly backups** of each device's configuration to `/share` or a NAS mounted there, with rotation
- **Firmware updates** under your rules: minimum release age, weekdays and time window, stop switch entity, backup first, version check after the upgrade
- **Update entities in Home Assistant** (Settings → Updates), reachability sensors, backup buttons
- **Web password** enforced on every device, with per-device overrides
- **Winter mode** for seasonal devices: no offline alarms
- **Console** per device, event log, English and German UI

See [tasmota_fleet/DOCS.md](tasmota_fleet/DOCS.md) for the full documentation.

## Installation

1. In Home Assistant open **Settings → Apps → App store → ⋮ → Repositories**.
2. Add `https://github.com/open-is-all/tasmota-fleet`.
3. Install **Tasmota Fleet**, set your options and open **Tasmota** from the sidebar.

Supported architectures: amd64 and aarch64. The image is built on install.

## Development

```bash
cd tasmota_fleet
pip install -r requirements.txt pytest pytest-asyncio
python -m pytest            # tests run against a simulated Tasmota device
cd app && TF_DEV=1 TF_DATA_DIR=../.data python -m tasmota_fleet   # UI on http://localhost:8099
```

Code layout: `app/tasmota_fleet` (Python, aiohttp + aiomqtt), `app/web` (plain HTML/JS UI), `tests`.

This project is an independent implementation and is not affiliated with the Tasmota project.

## License

MIT
