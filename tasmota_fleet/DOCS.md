# Tasmota Fleet

Manage all Tasmota devices on your network from the Home Assistant sidebar: find them, see their state, back up their configuration every night, keep their firmware current under rules you set, make sure every device has a web password, and change settings on many devices in one checked batch run.

## Getting started

1. Install the app and open **Configuration**. Set at least a **web password** if your devices have one. Add your Tasmota network under **Networks to scan** if your devices do not use MQTT.
2. Start the app and open **Tasmota** in the sidebar.
3. Devices appear by themselves through Tasmota's MQTT discovery (needs the Mosquitto app or another broker, and `SetOption19 0`, which is Tasmota's default). Use **Scan network** or **Add device** for the others.

The app runs only through Home Assistant ingress. Its port is not reachable from your network.

## Devices

Devices are shown as cards (or as a table, switch at the top right). Click a device's name to open its own web UI in a new tab. The gear button opens the details. The tiles at the top count online devices, available updates and devices without a password; click a tile to filter.

The **Web installer** button opens the official Tasmota web installer for flashing new devices over USB (needs Chrome or Edge on the computer the device is plugged into).

The table shows name, IP, status, firmware (with the newest release when an update is available), Wi-Fi signal, up to three sensor readings, one button per relay or light output, the last backup and the password state. Click a name to open the device: details, mode, own password, live readings with a one-hour chart, console, rules and timers, backups for download, and the device's event log.

**Modes** per device:

| Mode | Meaning |
| --- | --- |
| Normal | Monitored and updated. |
| Winter break | Offline is expected (garden, pool, seasonal lights): no offline warning or notification. Updated when it is online. |
| Never update | Monitored, backed up, never updated. |

## Batch changes

Select devices and click **Edit selection**. Nothing is written yet: every change goes to **Pending** first, with the value it will write. Start the batch run there.

- Common settings (PowerOnState, LED, sleep, telemetry period, syslog, NTP, MQTT, host name, location, time zone), free commands, rules and timers.
- Placeholders: `{{name}}`, `{{ip}}`, `{{mac}}`, `{{mac6}}` (last 6 hex digits of the MAC), `{{topic}}`, `{{hostname}}`, `{{area}}` (Home Assistant area).
- **Suggest from Home Assistant** fills in time zone rules (common European zones), latitude, longitude and temperature unit from your Home Assistant settings.
- During the run, the app reads every value before and after and compares it. Settings that restart the device (MQTT, host name, Wi-Fi, module, template …) are sent last, as one Backlog per device, and checked after the device is back. Failed changes stay in the list with their error.

Be careful with MQTT settings: a wrong broker or topic disconnects the device from Home Assistant.

## Backups

Every day at **Backup time**, the app downloads each online device's configuration (`/dl`, the same file as *Backup configuration* in Tasmota's web UI) into **Backup folder**/`<device name>/`. It keeps **Backups to keep** files per device. A backup is also made right before every firmware update and can be started by hand.

To keep backups on a NAS, add a network storage in **Settings → System → Storage** with usage *Share* (or *Media*), then pick it in the app's **Settings → Backup folder → Browse**. It appears as `/share/<name>` (or `/media/<name>`).

To restore, use *Restore configuration* in the device's own web UI with the downloaded `.dmp` file.

## Firmware updates

The app checks the latest Tasmota release on GitHub every six hours. Each device gets an **update entity** in Home Assistant, so new firmware appears under **Settings → Updates**, and you can install it there or from the app.

With **Automatic updates** on, the app installs updates only when all of these are true:

- the release is at least **Minimum release age** hours old,
- today is one of the **Update days** and the time is inside the **update window**,
- the **Stop switch entity** (if set) is `off`,
- the device is online and not in *Never update* mode.

For each device, one after the other: back up the configuration, switch a development OTA URL to the matching release URL, run `Upgrade 1`, wait up to seven minutes for the new version, check the version, and set the web password again if needed. Devices with a custom OTA URL (own builds) and devices older than Tasmota 12 (which need Tasmota's migration path) are skipped and logged.

Manual updates from Home Assistant or from the app skip the age and window rules but still respect the stop switch and always back up first.

## Web password

Tasmota's web user is always `admin`. With **Enforce web password** on, the app sets **Web password** on every device that has none, at every poll and after every update. Devices with a different password show *different* in the table and in the log; give such a device its own password in its detail view, or reset it on the device.

The password is stored only in the app configuration. Home Assistant's Tasmota integration uses MQTT and is not affected.

## Home Assistant entities

With **Home Assistant entities** on, the app creates through MQTT discovery, attached to the existing Tasmota device by its MAC address:

- `update.*_firmware` – installed and latest version, install button
- `binary_sensor.*_reachable` – reachable over HTTP
- `sensor.*_last_config_backup` – time of the last backup
- `button.*_back_up_config`

and one **Tasmota Fleet** device with *Devices online*, *Updates available*, *Back up all devices* and *Scan network*. Use them in automations and dashboards.

## Settings

The **Settings** tab of the app holds the everyday settings: backup folder (with a folder picker for `/share` and `/media`), backup time and count, update days, time window, minimum release age, stop switch, web password and scan networks. Values saved there win over the same options in the app's **Configuration** tab.

## Firewalls and IDS/IPS

The app polls every device over plain HTTP on port 80 (`/cm`) and identifies itself with the User-Agent `TasmotaFleet/<version>`. The web password is sent as `/cm` parameters, not as an HTTP Basic login, so polls do not look like a password brute-force attempt. Only the nightly backup (`/dl`) uses a Basic login, with 20 seconds between devices. If your IDS/IPS still flags the app, suppress the rule for the Home Assistant host as the source only.

## Options

All options are explained in the **Configuration** tab. MQTT is found automatically when you use the Mosquitto app; fill in the MQTT options only for another broker.
