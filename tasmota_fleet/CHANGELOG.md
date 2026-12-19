# Changelog

## 0.2.2

- Fix: commands send the web password only as `/cm` parameters, no longer also as an HTTP Basic `admin` login. The Basic login, repeated for every device at each poll, made IDS/IPS systems (e.g. UniFi, rule "ET SCAN Tomcat Auth Brute Force attempt (admin)", sid 2008453) report a brute-force scan
- Nightly backups wait 20 seconds between devices, because the config download still needs a Basic login

## 0.2.1

- The app now sends its own User-Agent (`TasmotaFleet/<version>`) to the devices. The default `Python aiohttp` User-Agent made IDS/IPS systems such as UniFi report every poll as "Scanning Activity"

## 0.2.0

- New look: dark design in the app colours, overview tiles (online, updates, without password, last backup, release), device cards with switches, readings and badges; table view still available
- Click a device name to open its own web UI; details and settings behind the gear button
- Button to the Tasmota web installer
- Settings page in the app: backup folder with folder picker (/share and /media, so NAS storage from Settings → System → Storage works), backup time and count, update days, window, minimum age, stop switch, web password, scan networks, poll interval, offline notification
- `media` folder mapped, for network storage with usage *Media*
- Scan without configured networks now scans the /24 networks of the known devices
- Fix: the first nightly backup ran before any device was known and then skipped the day
- Fix: devices found by scan now get their MAC as id, like MQTT-discovered ones

## 0.1.1

- New icon and logo for the app store and the sidebar UI

## 0.1.0

First version.

- Device discovery via Tasmota MQTT discovery and HTTP network scan, manual add by IP
- Device table with status, firmware, Wi-Fi, readings (1 h sparkline), switches, backup and password state
- Staged batch changes with read-back verification; restart-type settings are sent last as one Backlog
- Presets for common settings, free commands with placeholders, rules and timers, suggestions from Home Assistant
- Nightly configuration backups (`/dl`) to `/share` (or a network share mounted there), rotation per device
- Firmware updates: release age, weekday and time window, stop switch entity, backup first, dev → release OTA URL, version check after upgrade
- Web password: enforce one global password (plus per-device override), report devices with a different one
- Home Assistant entities via MQTT discovery: firmware update, reachability, last backup, backup button, hub sensors
- Offline notifications (optional), winter/skip modes per device
