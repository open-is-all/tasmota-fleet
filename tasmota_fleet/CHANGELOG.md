# Changelog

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
