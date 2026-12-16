<p align="center"><img src="docs/logo.png" alt="Tasmota Fleet" width="500"></p>

<p align="center">
  <b>Your Tasmota devices, looked after from Home Assistant.</b><br>
  Find them, see them, switch them, configure many at once, back them up every night and keep their firmware current under your own rules.
</p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fopen-is-all%2Ftasmota-fleet"><img src="https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg" alt="Add this repository to your Home Assistant instance"></a>
</p>

> **Early software.** Test with one or two devices you can easily recover before you enable automatic updates or batch changes on all devices.

![Device overview](docs/screenshot-devices.png)

## Why

Most Tasmota installations grow to a dozen or more plugs, sensors and lights. Keeping them consistent, backed up and up to date by hand is tedious. Tasmota Fleet is a Home Assistant app (add-on) that does it for you and shows everything in the sidebar, with update entities that appear in **Settings → Updates** like any other update.

## Features

**Overview**
- Discovery through Tasmota's MQTT discovery and HTTP network scan, or by IP
- Tiles for devices online, available updates, devices without password, last backup and current Tasmota release; click a tile to filter
- Device cards (or a sortable table) with status, firmware, Wi-Fi signal, readings, switches, backup and password state, area and tags
- Click a device name to open its own web UI; the gear opens details, console, rules and timers, readings with a one-hour chart, backups and the device's event log
- Button to the official Tasmota web installer for flashing new devices

**Batch changes**
- Select devices, stage changes, then run them in one batch: every value is read before and after and verified
- Settings that restart a device are sent last as one Backlog, the app waits until the device is back
- Presets for common settings, free commands with placeholders (`{{name}}`, `{{mac6}}`, `{{area}}` …), rules and timers
- Suggestions from Home Assistant: time zone rules, location, temperature unit

**Backups**
- Nightly configuration backup of every online device (`.dmp`, same as *Backup configuration* in Tasmota) with rotation
- Backup folder below `/share` or `/media` with a folder picker, so a NAS added in **Settings → System → Storage** works
- Extra backup right before every firmware update; download any backup from the app

**Firmware updates**
- Latest Tasmota release from GitHub, shown per device and as Home Assistant update entities
- Automatic updates only on chosen weekdays, inside a time window, when the release has a minimum age, and while a stop switch entity is off
- Per device: backup, switch a development OTA URL to the release URL, upgrade, verify the version, set the web password again
- Devices with custom OTA URLs or firmware older than 12 are skipped and logged

**Security and monitoring**
- One web password enforced on every device without one, per-device overrides, devices with a different password are flagged
- Reachability sensors, offline notifications after a set time, *Winter break* mode for seasonal devices, *Never update* mode
- Runs only through Home Assistant ingress; no port is opened to the network

**Home Assistant entities** (MQTT discovery, attached to the existing Tasmota device by MAC)
- `update` firmware entity with install button, `binary_sensor` reachable, `sensor` last backup, `button` back up
- Hub device with devices online, updates available, back up all, scan network

## Installation

1. Click the button above, or open **Settings → Apps → App store → ⋮ → Repositories** and add `https://github.com/open-is-all/tasmota-fleet`.
2. Install **Tasmota Fleet** (the image is built on your system, this takes a few minutes) and start it.
3. Open **Tasmota** in the sidebar. With the Mosquitto app installed, your devices appear by themselves.
4. In the app's **Settings** tab, choose the backup folder, set the web password and your update rules.

Supported architectures: amd64 and aarch64.

![Settings](docs/screenshot-settings.png)

## Documentation

The full user documentation is in [tasmota_fleet/DOCS.md](tasmota_fleet/DOCS.md) and in the app's **Documentation** tab. Changes per version: [tasmota_fleet/CHANGELOG.md](tasmota_fleet/CHANGELOG.md).

## Kurz auf Deutsch

Tasmota Fleet ist eine Home-Assistant-App, die alle Tasmota-Geräte im Netz verwaltet: finden, Übersicht, schalten, Sammeländerungen mit Prüfung, Regeln und Timer, nächtliche Konfigurationssicherung (auch aufs NAS), Firmware-Updates nach eigenen Regeln (Wochentage, Zeitfenster, Mindestalter, Stopp-Schalter) mit Update-Entitäten in HA und ein Web-Passwort auf jedem Gerät. Die Oberfläche gibt es auf Deutsch und Englisch.

## Development

```bash
cd tasmota_fleet
pip install -r requirements.txt pytest pytest-asyncio
python -m pytest            # tests run against a simulated Tasmota device
cd app && TF_DEV=1 TF_DATA_DIR=../.data python -m tasmota_fleet   # UI on http://localhost:8099
```

Layout: `tasmota_fleet/app/tasmota_fleet` (Python, aiohttp + aiomqtt), `tasmota_fleet/app/web` (plain HTML/JS UI, no build step), `tasmota_fleet/tests`. CI runs tests, the Home Assistant app linter and image builds for amd64 and arm64 on every push.

This project is an independent implementation and is not affiliated with the Tasmota project.

## License

[MIT](LICENSE)
