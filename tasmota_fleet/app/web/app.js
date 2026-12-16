"use strict";
// Tasmota Fleet UI - plain JS, talks to the app's API through Home Assistant ingress.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let S = { devices: [], pending: [], options: {} };
const sel = new Set();
let sortKey = "name", sortDir = 1, current = null, chip = "all";
let view = localStorage.getItem("tf_view") || "cards";

async function api(path, opts = {}) {
  const r = await fetch(path.replace(/^\//, ""), {
    method: opts.method || "GET",
    headers: opts.body ? { "Content-Type": "application/json" } : {},
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const text = await r.text();
  if (!r.ok) throw new Error(text || r.statusText);
  return text ? JSON.parse(text) : {};
}
function toast(msg, err = false) {
  const el = $("#toast"); el.textContent = msg; el.className = "toast" + (err ? " err" : ""); el.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (el.hidden = true), err ? 6000 : 2500);
}
const guard = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message, true); } };
const fmtTime = (ts) => ts ? new Date(ts * 1000).toLocaleString(LANG, { dateStyle: "short", timeStyle: "short" }) : t("never");
function ago(ts) {
  if (!ts) return t("never");
  const s = Date.now() / 1000 - ts;
  const rtf = new Intl.RelativeTimeFormat(LANG, { numeric: "auto" });
  if (s < 60) return t("now");
  if (s < 3600) return rtf.format(-Math.round(s / 60), "minute");
  if (s < 86400) return rtf.format(-Math.round(s / 3600), "hour");
  return rtf.format(-Math.round(s / 86400), "day");
}
const webUrl = (d) => `http://${d.ip}/`;

// ---------- small building blocks ----------
function spark(points, w = 54, h = 16) {
  if (!points || points.length < 2) return "";
  const vs = points.map((p) => p[1]), min = Math.min(...vs), max = Math.max(...vs), span = max - min || 1;
  const d = points.map((p, i) => `${((i / (points.length - 1)) * w).toFixed(1)},${(h - 1 - ((p[1] - min) / span) * (h - 2)).toFixed(1)}`).join(" ");
  return `<svg class="spark" width="${w}" height="${h}"><polyline fill="none" stroke="currentColor" stroke-width="1.6" points="${d}"/></svg>`;
}
function bars(rssi) {
  if (rssi == null) return "";
  const n = rssi >= 80 ? 4 : rssi >= 60 ? 3 : rssi >= 40 ? 2 : rssi > 0 ? 1 : 0;
  return `<span class="bars" title="${esc(rssi)} %">${[4, 7, 10, 12].map((h, i) => `<i style="height:${h}px" class="${i < n ? "on" : ""}"></i>`).join("")}</span>`;
}
const UNITS = { Temperature: "°", Humidity: "%", DewPoint: "°", Pressure: " hPa", Power: " W", Voltage: " V", Current: " A", Today: " kWh", Total: " kWh", Illuminance: " lx", Distance: " cm" };
function readings(d, max = 4) {
  const keys = Object.keys(d.sensors || {}).filter((k) => !/Id$|^ESP32|Uptime|Factor|Period|Yesterday|ReactivePower|ApparentPower/.test(k)).slice(0, max);
  return keys.map((k) => { const short = k.split(".").pop(); return `<span class="read" title="${esc(k)}"><span class="k">${esc(short)}</span><b>${esc(d.sensors[k])}${UNITS[short] || ""}</b></span>`; }).join("");
}
function toggles(d) {
  return Object.entries(d.power || {}).map(([k, v]) =>
    `<button class="toggle ${v === "ON" ? "on" : ""}" data-power="${esc(k)}" data-id="${esc(d.id)}" ${d.online ? "" : "disabled"}><span class="knob"></span>${esc(k === "POWER" ? "Power" : k.replace("POWER", "Power "))}</button>`).join("");
}
function statusDot(d) {
  if (d.busy) return `<span class="dot busy" title="${esc(d.busy)}"></span>`;
  return `<span class="dot ${d.online ? "ok" : d.flag ? "" : "err"}" title="${t(d.online ? "online" : "offline")}"></span>`;
}
function pwBadge(d) {
  const cls = { ok: "ok", open: "warn", wrong: "err" }[d.auth] || "";
  return `<span class="badge ${cls}">${icon(d.auth === "ok" ? "lock" : "unlock", 12)} ${t("pw_" + (d.auth || "unknown"))}</span>`;
}

// ---------- rendering ----------
function render() {
  const rel = S.release;
  $("#status").innerHTML = [
    `<span><span class="dot ${S.mqtt ? "ok" : "err"}" style="width:8px;height:8px"></span> ${t(S.mqtt ? "mqtt_on" : "mqtt_off")}</span>`,
    `<span>v${esc(S.version)}</span>`,
  ].join("");
  $("#btn-scan").disabled = !!S.scan_running;
  const open = S.pending.filter((p) => p.status !== "ok").length;
  $("#pending-count").textContent = open || "";
  renderTiles(rel); renderChips(); renderDevices(); renderPending();
}

function renderTiles(rel) {
  const ds = S.devices, on = ds.filter((d) => d.online).length;
  const ups = ds.filter((d) => d.update).length, nopw = ds.filter((d) => d.auth === "open").length;
  const lastB = Math.max(0, ...ds.map((d) => d.last_backup || 0));
  const relAge = rel ? Math.round((Date.now() / 1000 - rel.published) / 86400) : null;
  $("#tiles").innerHTML = `
    <div class="tile ok" data-filter="online"><div class="lbl">${t("t_online")}</div><div class="val">${on}<span class="mut" style="font-size:16px"> / ${ds.length}</span></div><div class="sub">${ds.length - on} ${t("offline")}</div></div>
    <div class="tile ${ups ? "hot" : ""}" data-filter="update"><div class="lbl">${t("t_updates")}</div><div class="val">${ups}</div><div class="sub">${S.options.ota_auto ? t("opt_ota") + " " + t("on") : t("opt_ota") + " " + t("off")}</div></div>
    <div class="tile ${nopw ? "warn" : "ok"}" data-filter="nopw"><div class="lbl">${t("t_nopw")}</div><div class="val">${nopw}</div><div class="sub">${t("opt_password")}: ${t(S.options.enforce_password ? "on" : "off")}</div></div>
    <div class="tile"><div class="lbl">${t("t_backup")}</div><div class="val" style="font-size:20px">${ago(lastB)}</div><div class="sub">${esc(S.options.backup_dir || "")}</div></div>
    <div class="tile"><div class="lbl">${t("t_release")}</div><div class="val" style="font-size:22px">${rel ? esc(rel.version) : "–"}</div><div class="sub">${rel ? `${relAge} ${t("days")} ${t("rel_age")}` : ""}</div></div>`;
}

const FILTERS = {
  all: () => true, online: (d) => d.online, offline: (d) => !d.online, update: (d) => d.update,
  winter: (d) => d.flag === "winter", nopw: (d) => d.auth === "open",
};
function renderChips() {
  $("#chips").innerHTML = Object.keys(FILTERS).map((k) => {
    const n = S.devices.filter(FILTERS[k]).length;
    return `<button class="chip ${chip === k ? "active" : ""}" data-chip="${k}">${t("f_" + k)}<span class="n">${n}</span></button>`;
  }).join("");
}

function filtered() {
  const q = $("#filter").value.toLowerCase();
  const list = S.devices.filter(FILTERS[chip] || FILTERS.all).filter((d) => !q ||
    [d.name, d.ip, d.hostname, d.topic, d.ha_area, d.fw, ...(d.tags || [])].join(" ").toLowerCase().includes(q));
  const key = { name: (d) => (d.name || d.ip).toLowerCase(), ip: (d) => (d.ip || "").split(".").map((n) => n.padStart(3, "0")).join("."),
    state: (d) => (d.online ? 0 : 1), fw: (d) => d.fw, wifi: (d) => d.rssi ?? -1, backup: (d) => d.last_backup }[sortKey] || ((d) => d.name);
  return list.sort((a, b) => (key(a) > key(b) ? 1 : key(a) < key(b) ? -1 : 0) * sortDir);
}

function renderDevices() {
  const rows = filtered();
  $("#cards").hidden = view !== "cards"; $("#table-wrap").hidden = view !== "table";
  $("#view-cards").classList.toggle("active", view === "cards"); $("#view-table").classList.toggle("active", view === "table");
  $("#empty").hidden = S.devices.length > 0; $("#empty").textContent = t("none_found");
  if (view === "cards") renderCards(rows); else renderTable(rows);
  $("#selbar").hidden = !sel.size;
  $("#sel-info").textContent = `${sel.size} ${t("selected")}`;
}

function nameLink(d) {
  return `<a href="${esc(webUrl(d))}" target="_blank" rel="noopener" title="${t("open_web")}">${esc(d.name || d.ip)}</a><span class="ext">${icon("ext", 14)}</span>`;
}

function renderCards(rows) {
  $("#cards").innerHTML = rows.map((d) => `
    <div class="card ${d.online ? "" : "off"} ${sel.has(d.id) ? "sel" : ""}">
      <div class="head">
        <input type="checkbox" data-sel="${esc(d.id)}" ${sel.has(d.id) ? "checked" : ""}>
        ${statusDot(d)}
        <div class="name">${nameLink(d)}</div>
        <button class="icon-btn" data-open="${esc(d.id)}" title="${t("details")}">${icon("gear")}</button>
      </div>
      <div class="meta"><span class="ip">${esc(d.ip || "–")}</span>${bars(d.rssi)}
        <span>${esc(d.fw || "–")}</span>${d.update ? `<span class="badge hot">${icon("up", 12)} ${esc(S.release.version)}</span>` : ""}
        ${d.busy ? `<span class="badge acc">${t(d.busy === "update" ? "updating" : d.busy === "backup" ? "backing_up" : "pending")}</span>` : ""}</div>
      ${readings(d) ? `<div class="reads">${readings(d)}</div>` : ""}
      ${toggles(d) ? `<div class="switches">${toggles(d)}</div>` : ""}
      <div class="foot">
        <span class="badge ${d.last_backup ? "" : "warn"}" title="${t("backup")}">${icon("save", 12)} ${ago(d.last_backup)}</span>${d.last_backup_error ? `<span class="badge err" title="${esc(d.last_backup_error)}">!</span>` : ""}
        ${pwBadge(d)}
        ${d.flag ? `<span class="badge">${d.flag === "winter" ? icon("snow", 12) : ""} ${esc(t(d.flag))}</span>` : ""}
        ${d.ha_area ? `<span class="badge">${icon("home", 12)} ${esc(d.ha_area)}</span>` : ""}
        ${(d.tags || []).map((x) => `<span class="badge acc">${esc(x)}</span>`).join("")}
      </div>
    </div>`).join("");
}

function renderTable(rows) {
  const cols = [["", ""], ["name", t("name")], ["ip", t("ip")], ["state", t("state")], ["fw", t("fw")], ["wifi", t("wifi")],
    ["", t("readings")], ["", t("switches")], ["backup", t("backup")], ["", t("password")], ["", ""]];
  $("#devices thead").innerHTML = "<tr>" + cols.map(([k, l], i) => i === 0
    ? `<th><input type="checkbox" id="sel-all"></th>`
    : `<th data-sort="${k}">${esc(l)}${sortKey === k && k ? (sortDir > 0 ? " ▲" : " ▼") : ""}</th>`).join("") + "</tr>";
  $("#devices tbody").innerHTML = rows.map((d) => `<tr class="${d.online ? "" : "off"}">
      <td><input type="checkbox" data-sel="${esc(d.id)}" ${sel.has(d.id) ? "checked" : ""}></td>
      <td><a class="devlink" href="${esc(webUrl(d))}" target="_blank" rel="noopener">${esc(d.name || d.ip)} ${icon("ext", 12)}</a>${d.flag ? ` <span class="badge">${esc(t(d.flag))}</span>` : ""}</td>
      <td class="mut">${esc(d.ip)}</td><td>${statusDot(d)}</td>
      <td>${esc(d.fw || "–")} ${d.update ? `<span class="badge hot">→ ${esc(S.release.version)}</span>` : ""}</td>
      <td>${bars(d.rssi)}</td><td>${readings(d, 3)}</td><td><div class="switches">${toggles(d)}</div></td>
      <td>${ago(d.last_backup)}</td><td>${pwBadge(d)}</td>
      <td><button class="icon-btn" data-open="${esc(d.id)}" title="${t("details")}">${icon("gear")}</button></td></tr>`).join("");
}

function devName(id) { const d = S.devices.find((x) => x.id === id); return d ? d.name || d.ip : id; }

function renderPending() {
  $("#pending thead").innerHTML = `<tr><th>${t("device")}</th><th>${t("command")}</th><th>${t("old")}</th><th>${t("value")}</th><th>${t("result")}</th><th></th></tr>`;
  $("#pending tbody").innerHTML = S.pending.map((p) => `<tr>
    <td>${esc(devName(p.device))}</td><td><code>${esc(p.command)}</code></td>
    <td class="mut">${p.old == null ? "" : esc(typeof p.old === "object" ? JSON.stringify(p.old) : p.old)}</td>
    <td><code>${esc(p.value)}</code></td>
    <td><span class="badge ${p.status === "ok" ? "ok" : p.status === "failed" ? "err" : ""}">${esc(p.status)}</span> <span class="mut">${esc(p.error)}</span></td>
    <td><button class="icon-btn" data-unstage="${esc(p.id)}">✕</button></td></tr>`).join("") ||
    `<tr><td colspan="6" class="empty">–</td></tr>`;
}

async function renderLog() {
  const evs = await api("api/events");
  $("#log").innerHTML = evs.map((e) => `<li class="${esc(e.level)}"><time>${fmtTime(e.ts)}</time><span>${e.device ? `<b>${esc(devName(e.device))}</b> ` : ""}${esc(e.text)}</span></li>`).join("");
}

// ---------- settings ----------
const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
async function renderSettings() {
  const s = await api("api/settings");
  $("#settings-form").innerHTML = `
  <div class="panel"><h2>${icon("save")} ${t("s_backup")}</h2>
    <label class="inline"><input type="checkbox" name="backup_enabled" ${s.backup_enabled ? "checked" : ""}> ${t("opt_backup")}</label>
    <div class="row"><label>${t("backup_dir")}<input name="backup_dir" value="${esc(s.backup_dir)}"></label><button type="button" id="btn-browse" class="ghost">${icon("folder")} ${t("browse")}</button></div>
    <div class="row"><label>${t("backup_time")}<input name="backup_time" type="time" value="${esc(s.backup_time)}"></label><label>${t("backup_keep")}<input name="backup_keep" type="number" min="1" max="100" value="${esc(s.backup_keep)}"></label></div>
    <p class="hint">${t("backup_hint")}</p></div>
  <div class="panel"><h2>${icon("update")} ${t("s_updates")}</h2>
    <label class="inline"><input type="checkbox" name="ota_auto" ${s.ota_auto ? "checked" : ""}> ${t("opt_ota")}</label>
    <label>${t("ota_days")}<div class="days">${DAYS.map((d) => `<label><input type="checkbox" name="ota_days" value="${d}" ${s.ota_days.includes(d) ? "checked" : ""}>${t(d)}</label>`).join("")}</div></label>
    <div class="row"><label>${t("window")}<input name="ota_window_start" type="time" value="${esc(s.ota_window_start)}"></label><label>&nbsp;<input name="ota_window_end" type="time" value="${esc(s.ota_window_end)}"></label></div>
    <label>${t("min_age_h")}<input name="ota_min_age_h" type="number" min="0" max="720" value="${esc(s.ota_min_age_h)}"></label>
    <label>${t("stop_entity")}<input name="ota_stop_entity" placeholder="input_boolean.…" value="${esc(s.ota_stop_entity)}"></label></div>
  <div class="panel"><h2>${icon("lock")} ${t("s_password")}</h2>
    <label>${t("web_password")}<input name="web_password" type="password" autocomplete="new-password" placeholder="${s.password_set ? "•••••••• – " + t("pw_keep") : ""}"></label>
    <label class="inline"><input type="checkbox" name="enforce_password" ${s.enforce_password ? "checked" : ""}> ${t("enforce")}</label></div>
  <div class="panel"><h2>${icon("radar")} ${t("s_network")}</h2>
    <label>${t("scan_networks")}<input name="scan_networks" value="${esc(s.scan_networks.join(", "))}" placeholder="${esc(s.known_networks.join(", "))}"></label>
    <p class="hint">${t("known_nets")}${s.known_networks.length ? ": " + esc(s.known_networks.join(", ")) : ""}</p>
    <div class="row"><label>${t("poll")}<input name="poll_interval_min" type="number" min="1" max="60" value="${esc(s.poll_interval_min)}"></label>
    <label>${t("notify_h")}<input name="notify_offline_h" type="number" min="0" max="720" value="${esc(s.notify_offline_h)}"></label></div></div>
  <div class="savebar"><span class="hint">${t("settings_note")}</span><button type="submit" class="primary">${icon("save")} ${t("save_settings")}</button></div>`;
  $("#btn-browse").onclick = guard(() => openFolder(""));
}
function collectSettings() {
  const f = $("#settings-form"), v = (n) => f.elements[n].value;
  const body = {
    backup_enabled: f.elements.backup_enabled.checked, backup_dir: v("backup_dir"), backup_time: v("backup_time"), backup_keep: +v("backup_keep"),
    ota_auto: f.elements.ota_auto.checked, ota_days: $$('input[name="ota_days"]:checked', f).map((x) => x.value),
    ota_window_start: v("ota_window_start"), ota_window_end: v("ota_window_end"), ota_min_age_h: +v("ota_min_age_h"), ota_stop_entity: v("ota_stop_entity"),
    enforce_password: f.elements.enforce_password.checked,
    scan_networks: v("scan_networks").split(",").map((x) => x.trim()).filter(Boolean),
    poll_interval_min: +v("poll_interval_min"), notify_offline_h: +v("notify_offline_h"),
  };
  if (v("web_password")) body.web_password = v("web_password");
  return body;
}
async function openFolder(path) {
  const r = await api("api/folders" + (path ? `?path=${encodeURIComponent(path)}` : ""));
  $("#folder-path").textContent = r.path || "/";
  const up = r.path && !["/share", "/media"].includes(r.path) ? `<li data-folder="${esc(r.path.replace(/\/[^/]+$/, ""))}">${icon("up")} ..</li>` : r.path ? `<li data-folder="">${icon("up")} ..</li>` : "";
  $("#folder-list").innerHTML = up + r.folders.map((f) => `<li data-folder="${esc(f)}">${icon("folder")} ${esc(f.split("/").pop() || f)}</li>`).join("");
  $("#dlg-folder").dataset.path = r.path;
  if (!$("#dlg-folder").open) $("#dlg-folder").showModal();
}

// ---------- device detail ----------
async function openDevice(id) {
  current = id;
  const d = S.devices.find((x) => x.id === id); if (!d) return;
  const [backups, tel, evs] = await Promise.all([api(`api/devices/${id}/backups`), api(`api/devices/${id}/telemetry`), api(`api/events?device=${id}`)]);
  const kv = [["ip", d.ip], ["mac", d.mac], ["hostname", d.hostname], ["topic", d.topic], ["module", d.module], ["hardware", d.hardware],
    ["fw", d.fw], ["ota_url", d.ota_url], ["uptime", d.uptime ? Math.round(d.uptime / 3600) + " h" : ""], ["source", d.source], ["area", d.ha_area],
    ["last_update", d.last_update ? `${d.last_update.from} → ${d.last_update.to}: ${d.last_update.result} (${fmtTime(d.last_update.ts)})` : ""]];
  const series = Object.entries(tel.series || {}).map(([k, pts]) => `<span class="read"><span class="k">${esc(k)}</span><b>${esc(tel.sensors[k] ?? "")}</b>${spark(pts, 80, 20)}</span>`).join("");
  $("#device-body").innerHTML = `
    <h2>${statusDot(d)} ${esc(d.name || d.ip)} ${d.update ? `<span class="badge hot">${icon("up", 12)} ${esc(S.release.version)}</span>` : ""}</h2>
    <div class="rowbtns">
      <a class="btn primary" href="${esc(webUrl(d))}" target="_blank" rel="noopener">${icon("ext")} ${t("open_web")}</a>
      <button data-act="refresh" class="ghost">${icon("update")} ${t("refresh")}</button>
      <button data-act="backup" class="ghost" ${d.online ? "" : "disabled"}>${icon("save")} ${t("backup_now")}</button>
      <button data-act="update" class="${d.update ? "primary" : "ghost"}" ${d.update && d.online ? "" : "disabled"}>${icon("up")} ${t("update_now")}</button>
      ${d.ha_device_id ? `<a class="btn ghost" target="_top" href="/config/devices/device/${esc(d.ha_device_id)}">${icon("home")} ${t("open_ha")}</a>` : ""}
      <span class="spacer"></span><button data-act="delete" class="ghost">${t("remove")}</button>
    </div>
    <h3>${t("device")}</h3><div class="kv">${kv.filter(([, v]) => v).map(([k, v]) => `<div>${t(k)}</div><div>${esc(v)}</div>`).join("")}</div>
    ${toggles(d) ? `<h3>${t("switches")}</h3><div class="switches">${toggles(d)}</div>` : ""}
    ${series ? `<h3>${t("readings")}</h3><div class="reads">${series}</div>` : ""}
    <h3>${t("settings")}</h3>
    <div class="grid">
      <label>${t("flag")}<select id="d-flag">${["", "winter", "skip"].map((f) => `<option value="${f}" ${d.flag === f ? "selected" : ""}>${t(f || "normal")}</option>`).join("")}</select></label>
      <label>${t("tags")}<input id="d-tags" value="${esc((d.tags || []).join(", "))}"></label>
      <label>${t("password_override")}<input id="d-pw" type="password" autocomplete="new-password" placeholder="${d.has_password_override ? "••••••" : ""}"></label>
    </div><button data-act="save" class="ghost">${t("save")}</button>
    <h3>${t("console")}</h3>
    <div class="toolbar"><input id="d-cmd" style="flex:1" placeholder="Status 8"><button data-act="send" class="ghost">${t("send")}</button></div>
    <pre id="d-out" hidden></pre>
    <h3>${t("rules")} / ${t("timers")}</h3><button data-act="rules" class="ghost">${t("load_rules")}</button><pre id="d-rules" hidden></pre>
    <h3>${t("backups")}</h3>
    ${backups.length ? `<div class="table-wrap"><table>${backups.map((b) => `<tr><td>${fmtTime(b.ts)}</td><td class="mut">${esc(b.file)}</td><td>${b.size} B</td>
      <td><a class="link" href="api/devices/${esc(id)}/backups/${encodeURIComponent(b.file)}">${t("download")}</a></td></tr>`).join("")}</table></div>` : `<p class="mut">${t("never")}</p>`}
    <h3>${t("events")}</h3><ul class="log">${evs.slice(0, 30).map((e) => `<li class="${esc(e.level)}"><time>${fmtTime(e.ts)}</time><span>${esc(e.text)}</span></li>`).join("")}</ul>`;
  const dlg = $("#dlg-device"); if (!dlg.open) dlg.showModal();
}

const deviceActions = {
  refresh: async (id) => { await api(`api/devices/${id}/refresh`, { method: "POST" }); await load(); openDevice(id); },
  backup: async (id) => { await api(`api/devices/${id}/backup`, { method: "POST" }); toast("✓"); await load(); openDevice(id); },
  update: async (id) => { if (!confirm(t("confirm_update"))) return; await api(`api/devices/${id}/update`, { method: "POST" }); toast(t("started")); $("#dlg-device").close(); load(); },
  delete: async (id) => { if (!confirm(t("confirm_delete"))) return; await api(`api/devices/${id}`, { method: "DELETE" }); $("#dlg-device").close(); sel.delete(id); load(); },
  save: async (id) => {
    const body = { flag: $("#d-flag").value, tags: $("#d-tags").value.split(",").map((s) => s.trim()).filter(Boolean) };
    if ($("#d-pw").value) body.password_override = $("#d-pw").value;
    await api(`api/devices/${id}`, { method: "PATCH", body }); toast(t("saved")); await load(); openDevice(id);
  },
  send: async (id) => {
    const out = $("#d-out"); out.hidden = false;
    out.textContent = JSON.stringify(await api(`api/devices/${id}/console`, { method: "POST", body: { command: $("#d-cmd").value } }), null, 1);
  },
  rules: async (id) => { const out = $("#d-rules"); out.hidden = false; out.textContent = JSON.stringify(await api(`api/devices/${id}/rules`), null, 1); },
};

// ---------- batch dialog ----------
const PRESETS = [
  ["PowerOnState", [["", "–"], ["0", "0 off"], ["1", "1 on"], ["2", "2 toggle"], ["3", "3 last state"], ["4", "4 on, locked"], ["5", "5 inverted PulseTime"]]],
  ["LedState", [["", "–"], ["0", "0 off"], ["1", "1 power"], ["2", "2 MQTT sub"], ["3", "3 power+sub"], ["4", "4 MQTT pub"], ["8", "8 network"]]],
  ["SetOption31", [["", "–"], ["0", "0 blink LED on Wi-Fi/MQTT loss"], ["1", "1 don't blink"]]],
  ["Sleep", "50"], ["TelePeriod", "300"], ["NtpServer1", "pool.ntp.org"],
  ["LogHost", "192.168.1.10"], ["LogPort", "514"], ["SysLog", "2"],
  ["MqttHost", ""], ["MqttPort", "1883"], ["MqttUser", ""],
  ["Hostname", "{{name}}"], ["FriendlyName1", "{{name}}"], ["Latitude", ""], ["Longitude", ""],
  ["TimeStd", ""], ["TimeDst", ""], ["Timezone", "99"],
];
function buildBatchForm() {
  $("#preset-fields").innerHTML = PRESETS.map(([cmd, p]) => Array.isArray(p)
    ? `<label>${cmd}<select data-cmd="${cmd}">${p.map(([v, l]) => `<option value="${v}">${esc(l)}</option>`).join("")}</select></label>`
    : `<label>${cmd}<input data-cmd="${cmd}" placeholder="${esc(p)}"></label>`).join("");
  $("#rule-fields").innerHTML = [1, 2, 3].map((i) => `<label>Rule${i}<textarea rows="3" data-rule="Rule${i}" placeholder="ON System#Boot DO … ENDON"></textarea></label>`).join("");
  $("#free-commands").value = ""; $("#timer-commands").value = "";
}
function collectBatch() {
  const cmds = [];
  $$("[data-cmd]", $("#dlg-batch")).forEach((el) => { if (el.value.trim() !== "") cmds.push({ command: el.dataset.cmd, value: el.value.trim() }); });
  const lines = (txt) => txt.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => { const i = l.search(/\s/); return i < 0 ? { command: l, value: "" } : { command: l.slice(0, i), value: l.slice(i + 1).trim() }; });
  cmds.push(...lines($("#free-commands").value), ...lines($("#timer-commands").value));
  $$("[data-rule]").forEach((el) => { if (el.value.trim()) { cmds.push({ command: el.dataset.rule, value: el.value.trim() }); if (!/^(off|0|"")$/i.test(el.value.trim())) cmds.push({ command: el.dataset.rule, value: "1" }); } });
  return cmds;
}

// ---------- data & events ----------
async function load() { S = await api("api/state"); for (const id of [...sel]) if (!S.devices.some((d) => d.id === id)) sel.delete(id); render(); }

function showTab(name) {
  $$(".tab").forEach((x) => x.classList.toggle("active", x.dataset.tab === name));
  $$("main > section").forEach((s) => (s.hidden = s.id !== "tab-" + name));
  if (name === "log") guard(renderLog)();
  if (name === "settings") guard(renderSettings)();
}

function bind() {
  $$("[data-t]").forEach((el) => (el.textContent = t(el.dataset.t)));
  $$("i[data-icon]").forEach((el) => (el.outerHTML = icon(el.dataset.icon)));
  $("#filter").placeholder = t("filter");
  $("#filter").oninput = renderDevices;
  $$(".tab").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));
  $$(".subtab").forEach((b) => (b.onclick = () => {
    $$(".subtab").forEach((x) => x.classList.toggle("active", x === b));
    $$(".sub").forEach((s) => (s.hidden = s.id !== b.dataset.sub));
  }));
  $("#view-cards").onclick = () => { view = "cards"; localStorage.setItem("tf_view", view); renderDevices(); };
  $("#view-table").onclick = () => { view = "table"; localStorage.setItem("tf_view", view); renderDevices(); };
  document.addEventListener("click", guard(async (ev) => {
    const el = ev.target.closest("[data-power],[data-open],[data-sort],[data-act],[data-unstage],[data-chip],[data-filter],[data-folder]");
    if (!el) return;
    if (el.dataset.power) { await api(`api/devices/${el.dataset.id}/power`, { method: "POST", body: { output: el.dataset.power } }); await load(); if ($("#dlg-device").open && current) openDevice(current); }
    else if (el.dataset.open) await openDevice(el.dataset.open);
    else if (el.dataset.chip) { chip = el.dataset.chip; renderChips(); renderDevices(); }
    else if (el.dataset.filter) { chip = el.dataset.filter; showTab("devices"); renderChips(); renderDevices(); }
    else if (el.dataset.folder !== undefined && el.closest("#folder-list")) await openFolder(el.dataset.folder);
    else if (el.dataset.sort) { sortDir = sortKey === el.dataset.sort ? -sortDir : 1; sortKey = el.dataset.sort; renderDevices(); }
    else if (el.dataset.act) await deviceActions[el.dataset.act](current);
    else if (el.dataset.unstage) { await api(`api/pending/${el.dataset.unstage}`, { method: "DELETE" }); await load(); }
  }));
  document.addEventListener("change", (ev) => {
    const el = ev.target;
    if (el.id === "sel-all") { filtered().forEach((d) => (el.checked ? sel.add(d.id) : sel.delete(d.id))); renderDevices(); }
    else if (el.dataset.sel) { el.checked ? sel.add(el.dataset.sel) : sel.delete(el.dataset.sel); renderDevices(); }
  });
  $("#btn-sel-none").onclick = () => { sel.clear(); renderDevices(); };
  $("#btn-edit").onclick = () => { buildBatchForm(); $("#batch-count").textContent = sel.size; $("#dlg-batch").showModal(); };
  $("#dlg-batch").addEventListener("close", guard(async () => {
    if ($("#dlg-batch").returnValue !== "stage") return;
    const commands = collectBatch(); if (!commands.length) return;
    const added = await api("api/pending", { method: "POST", body: { devices: [...sel], commands } });
    toast(`${added.length} ${t("staged")}`); await load();
  }));
  $("#btn-suggest").onclick = guard(async () => {
    const s = await api("api/suggestions");
    s.commands.forEach((c) => { const el = $(`[data-cmd="${c.command}"]`); if (el) el.value = c.value; else $("#free-commands").value += `\n${c.command} ${c.value}`; });
    toast(s.time_zone || "✓");
  });
  $("#settings-form").addEventListener("submit", guard(async (ev) => {
    ev.preventDefault();
    await api("api/settings", { method: "PUT", body: collectSettings() });
    toast(t("saved")); await load(); renderSettings();
  }));
  $("#folder-cancel").onclick = () => $("#dlg-folder").close();
  $("#folder-ok").onclick = () => {
    const base = $("#dlg-folder").dataset.path; if (!base) return;
    const sub = $("#folder-sub").value.trim().replace(/^\/+|\/+$/g, "");
    $("#settings-form").elements.backup_dir.value = sub ? `${base}/${sub}` : base;
    $("#dlg-folder").close();
  };
  $("#btn-run").onclick = guard(async () => { await api("api/pending/run", { method: "POST" }); toast(t("started")); });
  $("#btn-clear-ok").onclick = guard(async () => { await api("api/pending?status=ok", { method: "DELETE" }); await load(); });
  $("#btn-clear-all").onclick = guard(async () => { await api("api/pending", { method: "DELETE" }); await load(); });
  $("#btn-backup-all").onclick = guard(async () => { await api("api/backup_all", { method: "POST" }); toast(t("started")); });
  $("#btn-update-run").onclick = guard(async () => { if (!confirm(t("confirm_run"))) return; await api("api/update_run", { method: "POST" }); toast(t("started")); });
  $("#btn-scan").onclick = guard(async () => { await api("api/scan", { method: "POST", body: {} }); toast(t("started")); load(); });
  $("#btn-add").onclick = () => $("#dlg-add").showModal();
  $("#dlg-add").addEventListener("close", guard(async () => {
    const v = $("#dlg-add").returnValue;
    if (v === "add" && $("#add-ip").value) { await api("api/devices", { method: "POST", body: { ip: $("#add-ip").value.trim() } }); await load(); }
    if (v === "scan") { const n = $("#scan-net").value.trim(); await api("api/scan", { method: "POST", body: n ? { networks: [n] } : {} }); toast(t("started")); }
  }));
}

bind();
guard(load)();
if (["pending", "log", "settings"].includes(location.hash.slice(1))) showTab(location.hash.slice(1));
setInterval(() => { if (!document.hidden && !$("dialog[open]")) guard(load)(); }, 5000);
