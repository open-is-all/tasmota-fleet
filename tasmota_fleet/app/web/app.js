"use strict";
// Tasmota Fleet UI - plain JS, talks to the app's API through Home Assistant ingress.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let S = { devices: [], pending: [], options: {} };
const sel = new Set();
let sortKey = "name", sortDir = 1, current = null;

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
const ageH = (ts) => Math.round((Date.now() / 1000 - ts) / 3600);

// ---------- rendering ----------
function render() {
  const rel = S.release, opt = S.options;
  const ups = S.devices.filter((d) => d.update).length;
  const online = S.devices.filter((d) => d.online).length;
  $("#status").innerHTML = [
    `<span class="dot ${S.mqtt ? "ok" : "warn"}"></span>${t(S.mqtt ? "mqtt_on" : "mqtt_off")}`,
    `${online}/${S.devices.length} ${t("online")}`,
    rel ? `${t("release")} <b>${esc(rel.version)}</b> (${ageH(rel.published)} ${t("ago_h")})` : "",
    ups ? `<span class="badge acc">${ups} ${t("updates_avail")}</span>` : "",
  ].filter(Boolean).join(" · ");
  $("#btn-scan").disabled = !!S.scan_running;
  const open = S.pending.filter((p) => p.status !== "ok").length;
  $("#pending-count").textContent = open || "";
  renderDevices(); renderPending(); renderSettings(opt);
}

function filtered() {
  const q = $("#filter").value.toLowerCase(), f = $("#filter-flag").value;
  let list = S.devices.filter((d) => {
    if (f && f !== "*" && d.flag !== (f === "-" ? "" : f)) return false;
    if (!q) return true;
    return [d.name, d.ip, d.hostname, d.topic, d.ha_area, ...(d.tags || [])].join(" ").toLowerCase().includes(q);
  });
  const key = { name: (d) => (d.name || d.ip).toLowerCase(), ip: (d) => d.ip.split(".").map((n) => n.padStart(3, "0")).join("."),
    state: (d) => (d.online ? 0 : 1), fw: (d) => d.fw, wifi: (d) => d.rssi ?? -1, backup: (d) => d.last_backup }[sortKey] || ((d) => d.name);
  return list.sort((a, b) => (key(a) > key(b) ? 1 : key(a) < key(b) ? -1 : 0) * sortDir);
}

function spark(points) {
  if (!points || points.length < 2) return "";
  const vs = points.map((p) => p[1]), min = Math.min(...vs), max = Math.max(...vs), span = max - min || 1;
  const w = 50, h = 14, d = points.map((p, i) => `${(i / (points.length - 1)) * w},${h - ((p[1] - min) / span) * h}`).join(" ");
  return `<svg class="spark" width="${w}" height="${h}"><polyline fill="none" stroke="currentColor" stroke-width="1.2" points="${d}"/></svg>`;
}

function readingsCell(d) {
  const keys = Object.keys(d.sensors || {}).filter((k) => !/Id$|^ESP32|Uptime/.test(k)).slice(0, 3);
  return keys.map((k) => `<span class="read" title="${esc(k)}">${esc(k.split(".").pop())} <b>${esc(d.sensors[k])}</b></span>`).join("");
}

function renderDevices() {
  const cols = [["", ""], ["name", t("name")], ["ip", t("ip")], ["state", t("state")], ["fw", t("fw")], ["wifi", t("wifi")],
    ["", t("readings")], ["", t("switches")], ["backup", t("backup")], ["", t("password")]];
  $("#devices thead").innerHTML = "<tr>" + cols.map(([k, l], i) => i === 0
    ? `<th><input type="checkbox" id="sel-all"></th>`
    : `<th data-sort="${k}">${esc(l)}${sortKey === k ? (sortDir > 0 ? " ▲" : " ▼") : ""}</th>`).join("") + "</tr>";
  const rows = filtered();
  $("#devices tbody").innerHTML = rows.map((d) => {
    const st = d.busy ? `<span class="badge acc">${t(d.busy === "update" ? "updating" : d.busy === "backup" ? "backing_up" : "pending")}</span>`
      : `<span class="dot ${d.online ? "ok" : d.flag ? "" : "err"}"></span>${t(d.online ? "online" : "offline")}`;
    const flag = d.flag ? ` <span class="badge">${esc(t(d.flag))}</span>` : "";
    const tags = (d.tags || []).map((x) => ` <span class="badge">${esc(x)}</span>`).join("");
    const fw = `${esc(d.fw || "–")}${d.update ? ` <span class="badge acc">→ ${esc(S.release.version)}</span>` : ""}`;
    const sw = Object.entries(d.power || {}).map(([k, v]) =>
      `<button class="small ${v === "ON" ? "on" : ""}" data-power="${esc(k)}" data-id="${esc(d.id)}" ${d.online ? "" : "disabled"}>${esc(k.replace("POWER", "") || "1")}</button>`).join(" ");
    const bk = d.last_backup_error ? `<span class="badge err" title="${esc(d.last_backup_error)}">!</span> ` : "";
    const pw = { ok: "ok", open: "warn", wrong: "err" }[d.auth] || "";
    return `<tr class="${d.online ? "" : "off"}">
      <td><input type="checkbox" data-sel="${esc(d.id)}" ${sel.has(d.id) ? "checked" : ""}></td>
      <td><a class="link" data-open="${esc(d.id)}">${esc(d.name || d.ip)}</a>${flag}${tags}${d.ha_area ? ` <span class="mut">${esc(d.ha_area)}</span>` : ""}</td>
      <td>${esc(d.ip)}</td><td>${st}</td><td>${fw}</td>
      <td>${d.rssi != null ? esc(d.rssi) + " %" : "–"}</td>
      <td>${readingsCell(d)}</td><td>${sw}</td>
      <td>${bk}${d.last_backup ? fmtTime(d.last_backup) : t("never")}</td>
      <td><span class="badge ${pw}">${t("pw_" + (d.auth || "unknown"))}</span></td></tr>`;
  }).join("");
  $("#sel-info").textContent = sel.size ? `${sel.size} ✓` : "";
  $("#btn-edit").disabled = !sel.size;
}

function devName(id) { const d = S.devices.find((x) => x.id === id); return d ? d.name || d.ip : id; }

function renderPending() {
  $("#pending thead").innerHTML = `<tr><th>${t("device")}</th><th>${t("command")}</th><th>${t("old")}</th><th>${t("value")}</th><th>${t("result")}</th><th></th></tr>`;
  $("#pending tbody").innerHTML = S.pending.map((p) => `<tr>
    <td>${esc(devName(p.device))}</td><td><code>${esc(p.command)}</code></td>
    <td class="mut">${p.old == null ? "" : esc(typeof p.old === "object" ? JSON.stringify(p.old) : p.old)}</td>
    <td><code>${esc(p.value)}</code></td>
    <td><span class="badge ${p.status === "ok" ? "ok" : p.status === "failed" ? "err" : ""}">${esc(p.status)}</span> <span class="mut">${esc(p.error)}</span></td>
    <td><button class="small" data-unstage="${esc(p.id)}">✕</button></td></tr>`).join("");
}

function renderSettings(o) {
  const yn = (b) => `<span class="badge ${b ? "ok" : ""}">${t(b ? "on" : "off")}</span>`;
  $("#settings").innerHTML = `<div class="kv">
    <div>${t("opt_password")}</div><div>${yn(o.enforce_password && o.password_set)}</div>
    <div>${t("opt_backup")}</div><div>${yn(o.backup_enabled)} ${esc(o.backup_time)} → ${esc(o.backup_dir)} (${esc(o.backup_keep)} ${t("keep")})</div>
    <div>${t("opt_ota")}</div><div>${yn(o.ota_auto)} ${esc((o.ota_days || []).join(", "))} ${esc(o.ota_window)}, ${t("min_age")} ${esc(o.ota_min_age_h)} h</div>
    <div>${t("opt_stop")}</div><div><code>${esc(o.ota_stop_entity || "–")}</code></div>
    <div>${t("opt_scan")}</div><div>${esc((o.scan_networks || []).join(", ") || "–")}</div>
    </div><p class="hint">${t("settings_note")} · v${esc(S.version)}</p>`;
}

async function renderLog() {
  const evs = await api("api/events");
  $("#log").innerHTML = evs.map((e) => `<li class="${esc(e.level)}"><time>${fmtTime(e.ts)}</time>${e.device ? `<b>${esc(devName(e.device))}</b> ` : ""}${esc(e.text)}</li>`).join("");
}

// ---------- device detail ----------
async function openDevice(id) {
  current = id;
  const d = S.devices.find((x) => x.id === id); if (!d) return;
  const [backups, tel, evs] = await Promise.all([api(`api/devices/${id}/backups`), api(`api/devices/${id}/telemetry`), api(`api/events?device=${id}`)]);
  const kv = [["ip", d.ip], ["mac", d.mac], ["hostname", d.hostname], ["topic", d.topic], ["module", d.module], ["hardware", d.hardware],
    ["fw", d.fw], ["ota_url", d.ota_url], ["uptime", d.uptime ? Math.round(d.uptime / 3600) + " h" : ""], ["source", d.source], ["area", d.ha_area],
    ["last_update", d.last_update ? `${d.last_update.from} → ${d.last_update.to}: ${d.last_update.result} (${fmtTime(d.last_update.ts)})` : ""]];
  const series = Object.entries(tel.series || {}).map(([k, pts]) => `<div class="read">${esc(k)} <b>${esc(tel.sensors[k] ?? "")}</b> ${spark(pts)}</div>`).join("<br>");
  $("#device-body").innerHTML = `
    <h2>${esc(d.name || d.ip)} <span class="dot ${d.online ? "ok" : "err"}"></span></h2>
    <div class="rowbtns">
      <button data-act="refresh">${t("refresh")}</button>
      <button data-act="backup" ${d.online ? "" : "disabled"}>${t("backup_now")}</button>
      <button data-act="update" class="${d.update ? "primary" : ""}" ${d.update && d.online ? "" : "disabled"}>${t("update_now")}</button>
      ${d.ha_device_id ? `<a class="link" target="_top" href="/config/devices/device/${esc(d.ha_device_id)}"><button>${t("open_ha")}</button></a>` : ""}
      <a class="link" target="_blank" href="http://${esc(d.ip)}/"><button>Web UI</button></a>
      <span class="spacer"></span><button data-act="delete">${t("remove")}</button>
    </div>
    <h3>${t("device")}</h3><div class="kv">${kv.filter(([, v]) => v).map(([k, v]) => `<div>${t(k)}</div><div>${esc(v)}</div>`).join("")}</div>
    <h3>${t("settings")}</h3>
    <div class="grid">
      <label>${t("flag")}<select id="d-flag">${["", "winter", "skip"].map((f) => `<option value="${f}" ${d.flag === f ? "selected" : ""}>${t(f || "normal")}</option>`).join("")}</select></label>
      <label>${t("tags")}<input id="d-tags" value="${esc((d.tags || []).join(", "))}"></label>
      <label>${t("password_override")}<input id="d-pw" type="password" placeholder="${d.has_password_override ? "••••••" : ""}"></label>
    </div><button data-act="save">${t("save")}</button>
    ${series ? `<h3>${t("readings")}</h3><div>${series}</div>` : ""}
    <h3>${t("console")}</h3>
    <div class="toolbar"><input id="d-cmd" style="flex:1" placeholder="Status 8"><button data-act="send">${t("send")}</button></div>
    <pre id="d-out" hidden></pre>
    <h3>${t("rules")} / ${t("timers")}</h3><button data-act="rules">${t("load_rules")}</button><pre id="d-rules" hidden></pre>
    <h3>${t("backups")}</h3>
    ${backups.length ? `<table>${backups.map((b) => `<tr><td>${fmtTime(b.ts)}</td><td>${esc(b.file)}</td><td>${b.size} B</td>
      <td><a class="link" href="api/devices/${esc(id)}/backups/${encodeURIComponent(b.file)}">${t("download")}</a></td></tr>`).join("")}</table>` : `<p class="mut">${t("never")}</p>`}
    <h3>${t("events")}</h3><ul class="log">${evs.slice(0, 30).map((e) => `<li class="${esc(e.level)}"><time>${fmtTime(e.ts)}</time>${esc(e.text)}</li>`).join("")}</ul>`;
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
    await api(`api/devices/${id}`, { method: "PATCH", body }); toast("✓"); await load(); openDevice(id);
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

function bind() {
  $$("[data-t]").forEach((el) => (el.textContent = t(el.dataset.t)));
  $("#filter").placeholder = t("filter");
  $("#filter-flag").innerHTML = [["*", t("all")], ["-", t("normal")], ["winter", t("winter")], ["skip", t("skip")]].map(([v, l]) => `<option value="${v}">${esc(l)}</option>`).join("");
  $("#filter").oninput = renderDevices; $("#filter-flag").onchange = renderDevices;
  $$(".tab").forEach((b) => (b.onclick = () => {
    $$(".tab").forEach((x) => x.classList.toggle("active", x === b));
    $$("main > section").forEach((s) => (s.hidden = s.id !== "tab-" + b.dataset.tab));
    if (b.dataset.tab === "log") guard(renderLog)();
  }));
  $$(".subtab").forEach((b) => (b.onclick = () => {
    $$(".subtab").forEach((x) => x.classList.toggle("active", x === b));
    $$(".sub").forEach((s) => (s.hidden = s.id !== b.dataset.sub));
  }));
  document.addEventListener("click", guard(async (ev) => {
    const el = ev.target.closest("[data-power],[data-open],[data-sort],[data-act],[data-unstage]");
    if (!el) return;
    if (el.dataset.power) { await api(`api/devices/${el.dataset.id}/power`, { method: "POST", body: { output: el.dataset.power } }); await load(); }
    else if (el.dataset.open) await openDevice(el.dataset.open);
    else if (el.dataset.sort !== undefined && el.dataset.sort) { sortDir = sortKey === el.dataset.sort ? -sortDir : 1; sortKey = el.dataset.sort; renderDevices(); }
    else if (el.dataset.act) await deviceActions[el.dataset.act](current);
    else if (el.dataset.unstage) { await api(`api/pending/${el.dataset.unstage}`, { method: "DELETE" }); await load(); }
  }));
  document.addEventListener("change", (ev) => {
    const el = ev.target;
    if (el.id === "sel-all") { filtered().forEach((d) => (el.checked ? sel.add(d.id) : sel.delete(d.id))); renderDevices(); }
    else if (el.dataset.sel) { el.checked ? sel.add(el.dataset.sel) : sel.delete(el.dataset.sel); renderDevices(); }
  });
  $("#btn-edit").onclick = () => { buildBatchForm(); $("#batch-count").textContent = `(${sel.size})`; $("#dlg-batch").showModal(); };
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
setInterval(() => { if (!document.hidden && !$("#dlg-batch").open) guard(load)(); }, 5000);
