"use strict";
// Sony Remote: one page, hash routes #/ (home), #/gallery, #/cleanup, #/remote, #/settings.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const view = $("#view");
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const WORKSPACE = { home: null, gallery: "gallery", cleanup: "gallery", remote: "remote", stopmotion: "stopmotion" };   // settings keeps what is open
const TITLE = { gallery: "Gallery", remote: "Remote", stopmotion: "Stop motion" };
const CAMERA_WORKSPACES = ["remote", "stopmotion"];          // they share one camera session
const modeWorkspace = ws => ws === "stopmotion" ? "remote" : ws; // Stop motion uses the Remote's Camera modes
const TRANSPORT = { usb: "USB", wifi: "Wi‑Fi" };

const ICONS = {
  gear: '<circle cx="12" cy="12" r="3.2"/><circle cx="12" cy="12" r="6.8"/><path d="M12 2.5v2.7M12 18.8v2.7M2.5 12h2.7M18.8 12h2.7M5.3 5.3l1.9 1.9M16.8 16.8l1.9 1.9M5.3 18.7l1.9-1.9M16.8 7.2l1.9-1.9"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.8"/><path d="M21 16l-5-5-9 9"/>',
  camera: '<path d="M4 8h3l2-3h6l2 3h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/><circle cx="12" cy="13" r="3.5"/>',
  film: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/>',
  play: '<path d="M8 5.5v13l10.5-6.5z" fill="currentColor"/>',
  pause: '<path d="M8.5 5.5v13M15.5 5.5v13" stroke-width="3"/>',
  first: '<path d="M6 5.5v13"/><path d="M18 5.5v13L8.5 12z" fill="currentColor"/>',
  last: '<path d="M18 5.5v13"/><path d="M6 5.5v13L15.5 12z" fill="currentColor"/>',
  prev: '<path d="M15 5l-7 7 7 7"/>',
  next: '<path d="M9 5l7 7-7 7"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  trash: '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l1 13h9l1-13M10 11v5.5M14 11v5.5"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
};
const icon = name => `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;

let status = null;        // last /api/status
let current = null;       // active view: { stop(), onStatus(s) }
let currentHash = null;

async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({ error: `${r.status} ${r.statusText}` }));
  if (data && data.error) throw new Error(data.error);
  return data;
}

function toast(msg, bad = false, ms = 0) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = bad ? "bad" : "";
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), ms || (bad ? 7000 : 3500));
}

function ask(html, buttons) {
  const d = $("#dialog");
  $(".body", d).innerHTML = html;
  $("menu", d).innerHTML = buttons.map(b => `<button value="${esc(b.value)}" class="${b.cls || ""}">${esc(b.label)}</button>`).join("");
  d.returnValue = "";
  d.showModal();
  return new Promise(res => d.addEventListener("close", () => res(d.returnValue), { once: true }));
}
const confirmDlg = (html, ok, cls = "") =>
  ask(html, [{ label: "Cancel", value: "", cls: "ghost" }, { label: ok, value: "ok", cls }]).then(v => v === "ok");

// a path with the home folder written as ~ (Settings expands it again when saving)
function tilde(path) {
  const home = status?.home;
  return path && home && (path === home || path.startsWith(home + "/")) ? "~" + path.slice(home.length) : path;
}

function fmtBytes(n) {
  if (n == null) return "?";
  if (n >= 1e9) return (n / 1e9).toFixed(2) + " GB";
  if (n >= 1e6) return (n / 1e6).toFixed(1) + " MB";
  return Math.max(1, Math.round(n / 1e3)) + " kB";
}
const fmtDuration = s => s == null ? "" : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
const openWorkspace = () => status ? (status.gallery ? "gallery" : status.remote ? "remote" : status.stopmotion ? "stopmotion" : null) : null;

function lightbox(src, caption) {
  const lb = $("#lightbox");
  $("img", lb).src = src;
  $(".caption", lb).textContent = caption || "";
  lb.hidden = false;
}
$("#lightbox").onclick = () => { $("#lightbox").hidden = true; $("#lightbox img").src = ""; };
document.addEventListener("keydown", e => { if (e.key === "Escape") $("#lightbox").click(); });

// ---------------------------------------------------------------- status, job bar, quit

const dismissed = new Set();

function cameraText(c) {
  const parts = Object.entries(c || {}).filter(([, m]) => m).map(([t, m]) => `${TRANSPORT[t]} · ${m.label}`);
  return parts.length ? "Camera: " + parts.join(", ") : "No camera found";
}

function renderJob(j) {
  const bar = $("#jobbar");
  const active = j.running || j.queued > 0;
  if (j.kind === "idle" || (!active && (!j.finished_at || dismissed.has(j.finished_at)))) { bar.hidden = true; return; }
  bar.hidden = false;
  let text, pct = j.bytes_total ? j.bytes_done / j.bytes_total : (j.total ? j.done / j.total : 0);
  if (j.kind === "import") {
    if (active) text = `Importing ${Math.min(j.done + j.failed + 1, j.total)} of ${j.total}: ${j.current || "…"} · ${fmtBytes(j.bytes_done)} of ${fmtBytes(j.bytes_total)}`;
    else if (j.stopped) text = `Import stopped after ${j.done} files: ${j.stopped}`;
    else text = `Import finished: ${j.done} files imported` + (j.failed ? `, ${j.failed} failed` : "")
      + (j.skipped ? `, ${j.skipped} already imported` : "");
  } else {
    const what = j.origin === "gallery" ? "Deletion" : "Cleanup";
    if (active) text = j.phase === "verifying" ? `Checking the PC copies: ${j.current || ""}` : `Deleting from the camera: ${j.current || ""}`;
    else if (j.stopped) text = `${what} stopped: ${j.stopped}`;
    else text = `${what} finished: ${plural(j.result?.deleted_shots ?? 0, "Shot")} deleted, ${fmtBytes(j.result?.freed)} freed`
      + (j.result?.skipped?.length ? `, ${j.result.skipped.length} kept` : "");
  }
  if (j.errors?.length && !active) text += ` (${j.errors[j.errors.length - 1]})`;
  $(".text", bar).textContent = text;
  $(".fill", bar).style.width = `${Math.round((active ? pct : 1) * 100)}%`;
  bar.className = active ? "" : (j.stopped || j.failed ? "failed" : "done");
  $("#job-cancel").hidden = !(active && j.kind === "import");
  $("#job-dismiss").hidden = active;
}
$("#job-cancel").onclick = async () => {
  if (await confirmDlg("Stop the Import? Files already imported stay on the PC.", "Stop Import")) await api("/api/gallery/cancel", {});
};
$("#job-dismiss").onclick = () => { dismissed.add(status.job.finished_at); $("#jobbar").hidden = true; };

async function poll() {
  try {
    status = await api("/api/status");
    $("#camera-line").textContent = cameraText(status.camera);
    renderJob(status.job);
    current?.onStatus?.(status);
  } catch (e) {
    $("#camera-line").textContent = "Sony Remote is not running";
  }
  setTimeout(poll, 1500);
}

$("#open-folder").onclick = () => api("/api/open-import-folder", {}).catch(e => toast(e.message, true));

$("#quit").onclick = async () => {
  let force = false;
  if (status?.job?.running || status?.job?.queued) {
    if (!await confirmDlg(`${status.job.kind === "cleanup" ? (status.job.origin === "gallery" ? "A deletion" : "A Cleanup") : "An Import"} is still running. Quitting stops it.`, "Stop and quit", "danger")) return;
    force = true;
  }
  try { await api("/api/quit", { force }); } catch (e) { return toast(e.message, true); }
  document.body.innerHTML = `<div class="page"><h1>Sony Remote has quit</h1><p class="muted">You can close this window.</p></div>`;
  window.close();
};

// ---------------------------------------------------------------- routing

async function leaveWorkspace(ws, toHome) {
  try {
    if (ws === "gallery") {
      try {
        await api("/api/gallery/close", {});
      } catch (e) {
        if (!await confirmDlg(`<b>${esc(e.message)}.</b><br>Leaving the Gallery stops it. Files already imported stay on the PC.`, "Stop and leave", "danger")) return false;
        await api("/api/gallery/close", { force: true });
      }
      if (status) status.gallery = null;
    } else if (CAMERA_WORKSPACES.includes(ws)) {
      await api("/api/remote/close", {});
      if (status) status.remote = status.stopmotion = null;
    }
    if (toHome && status?.wifi_switched) {
      const r = await api("/api/wifi/restore", {});
      if (r.restored) toast(`Wi‑Fi back on ${r.restored}`);
    }
  } catch (e) {
    toast(e.message, true);
  }
  return true;
}

async function route() {
  const hash = location.hash || "#/";
  const [path, query] = hash.slice(2).split("?");
  const name = VIEWS[path] ? path : "home";
  const open = openWorkspace();
  const sameCamera = CAMERA_WORKSPACES.includes(open) && CAMERA_WORKSPACES.includes(WORKSPACE[name]);
  if (open && name !== "settings" && WORKSPACE[name] !== open && !sameCamera) {
    if (!await leaveWorkspace(open, name === "home")) { history.replaceState(null, "", currentHash); return; }
  }
  current?.stop?.();
  currentHash = hash;
  $("#where").textContent = "";
  current = VIEWS[name](new URLSearchParams(query || "")) || {};
  if (status) current.onStatus?.(status);
}
window.addEventListener("hashchange", route);

// ---------------------------------------------------------------- connect instructions

function connectView(workspace, r, retry) {
  const other = workspace === "gallery" ? "Remote" : "Gallery";
  const usb = r.needed.find(n => n.transport === "usb");
  const wifi = r.needed.find(n => n.transport === "wifi");
  const wrong = r.wrong.map(w => `<div class="notice">The camera is connected over ${TRANSPORT[w.transport]} in <b>${esc(w.label)}</b> mode,
    which is for the ${other}. For the ${TITLE[workspace]}, switch the camera as shown below.</div>`).join("");
  view.innerHTML = `<div class="page">
    <h1>Connect the camera for the ${TITLE[workspace]}</h1>
    ${wrong || `<div class="notice bad">No camera found. Connect it over USB or Wi‑Fi.</div>`}
    <div class="cards2">
      <div class="box"><h2>Over USB <span class="muted">(recommended)</span></h2><ol>
        <li>On the camera: <b>${esc(usb.menu)}</b>.</li>
        <li>Connect the camera to this PC with its USB cable.</li>
        <li>This page notices the camera by itself.</li></ol>
        <p class="muted">${{ gallery: "Over USB the Gallery also shows RAW files and videos, and can clean up the Memory card.",
                             remote: "Over USB photos are saved full size, RAW included, but there is no live view.",
                             stopmotion: "Over USB Frames are saved full size, RAW included, but there is no live view, so no onion skin." }[workspace]}</p></div>
      <div class="box"><h2>Over Wi‑Fi</h2><ol>
        <li>On the camera: <b>${esc(wifi.menu)}</b>. The camera shows its Wi‑Fi name.</li>
        <li id="wifi-step">Checking this PC's Wi‑Fi…</li></ol>
        <p class="muted">${{ gallery: "Over Wi‑Fi only JPEG photos can be imported: no RAW, no videos, no Cleanup.",
                             remote: "Over Wi‑Fi you get live view and zoom; only reduced Previews reach this PC.",
                             stopmotion: "Over Wi‑Fi you get live view with onion skin; Frames are reduced Previews (the originals stay on the Memory card)." }[workspace]}</p></div>
    </div>
    <p><button id="refresh">Refresh</button> <span class="muted">Checking again every few seconds.</span></p></div>`;
  $("#refresh").onclick = retry;
  api("/api/wifi").then(w => {
    const step = $("#wifi-step");
    if (!step) return;
    if (!w.camera_wifi || !w.saved.includes(w.camera_wifi)) {
      step.innerHTML = `Connect this PC to the camera's Wi‑Fi from the system network menu, then press <b>Refresh</b>.
        <span class="muted">To connect from here next time, choose the Camera Wi‑Fi in <a href="#/settings">Settings</a>.</span>`;
    } else if (w.active === w.camera_wifi) {
      step.innerHTML = `This PC is on the Camera Wi‑Fi <b>${esc(w.camera_wifi)}</b>. Waiting for the camera…`;
    } else {
      step.innerHTML = `<button id="wifi-connect">Connect to ${esc(w.camera_wifi)}</button>
        <div class="muted">This PC leaves ${esc(w.active || "its network")} and goes back to it when you return to the start screen.
        ${w.other_internet ? "" : "<b>No internet while connected</b> (no cable or USB tethering)."}</div>`;
      $("#wifi-connect").onclick = async e => {
        e.target.disabled = true;
        e.target.textContent = "Connecting…";
        try { await api("/api/wifi/connect", {}); toast(`Connected to ${w.camera_wifi}`); setTimeout(retry, 3000); }
        catch (err) { toast(err.message, true); e.target.disabled = false; e.target.textContent = `Connect to ${w.camera_wifi}`; }
      };
    }
  }).catch(e => { const s = $("#wifi-step"); if (s) s.textContent = e.message; });
}

function cameraReadyFor(workspace, s) {
  return Object.values(s.camera || {}).some(m => m && m.workspace === modeWorkspace(workspace));
}

// ---------------------------------------------------------------- home

function homeView() {
  view.innerHTML = `<div class="page"><div class="tiles">
    <a class="tile" href="#/gallery"><div class="big">${icon("image")}</div><h2>Gallery</h2>
      <div class="muted">See the Shots on the Memory card by day, import them to this PC and clean up old ones.</div>
      <div class="state" id="st-gallery"></div></a>
    <a class="tile" href="#/remote"><div class="big">${icon("camera")}</div><h2>Remote</h2>
      <div class="muted">Shoot from this PC, with live view over Wi‑Fi or full‑size files over USB.</div>
      <div class="state" id="st-remote"></div></a>
    <a class="tile" href="#/stopmotion"><div class="big">${icon("film")}</div><h2>Stop motion</h2>
      <div class="muted">Take Frames one by one and play them back to check the movement, with onion skin over Wi‑Fi.</div>
      <div class="state" id="st-stopmotion"></div></a>
  </div></div>`;
  return {
    onStatus(s) {
      const found = Object.entries(s.camera || {}).filter(([, m]) => m);
      for (const ws of ["gallery", "remote", "stopmotion"]) {
        const ready = found.find(([, m]) => m.workspace === modeWorkspace(ws));
        const el = $(`#st-${ws}`);
        if (!el) continue;
        if (ready) el.innerHTML = `<span class="dot ok"></span>Ready over ${TRANSPORT[ready[0]]} (${esc(ready[1].label)})`;
        else if (found.length) el.innerHTML = `<span class="dot warn"></span>Camera in ${esc(found[0][1].label)}: switch it to use the ${TITLE[ws]}`;
        else el.innerHTML = `<span class="dot"></span>Camera not found: instructions inside`;
      }
    },
  };
}

// ---------------------------------------------------------------- shot tiles, day blocks, viewer (Gallery and Cleanup)

const ROW_KEY = "sony-remote.row-height";
function setRowHeight(h) {
  localStorage.setItem(ROW_KEY, h);
  document.documentElement.style.setProperty("--row", `${h}px`);
}
const rowHeight = () => +localStorage.getItem(ROW_KEY) || 220;
setRowHeight(rowHeight());

const ratios = new Map();          // shapes learned from loaded previews, by Shot id
const thumbUrl = s => `/api/gallery/thumb?id=${encodeURIComponent(s.id)}&v=${encodeURIComponent(s.v)}`;
const longDate = d => new Date(d + "T12:00").toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

// a preview whose shape differs from the guess re-shapes its tile
document.addEventListener("load", e => {
  const img = e.target;
  const tile = img instanceof HTMLImageElement && img.parentElement?.classList.contains("shot") ? img.parentElement : null;
  if (!tile || !img.naturalHeight) return;
  const r = img.naturalWidth / img.naturalHeight;
  ratios.set(tile.dataset.id, r);
  if (Math.abs(r - parseFloat(tile.style.getPropertyValue("--r"))) > 0.02) tile.style.setProperty("--r", r.toFixed(4));
}, true);

function shotBadges(s) {
  const b = [];
  if (s.raw_only) b.push(`<span class="badge raw" title="RAW only: no JPEG for this Shot">RAW</span>`);
  if (s.kind === "video") b.push(`<span class="badge">${icon("play")}${fmtDuration(s.duration)}</span>`);
  if (s.copy === "missing") b.push(`<span class="badge warn" title="Imported, but the PC copy is missing. Use Import again.">! missing</span>`);
  else if (s.copy === "changed") b.push(`<span class="badge warn" title="Imported, but the PC copy has changed. Use Import again.">! changed</span>`);
  else if (s.state === "imported") b.push(`<span class="badge ok" title="Imported">${icon("check")}</span>`);
  else if (s.state === "partly") b.push(`<span class="badge part" title="Partly imported: the RAW file is not on the PC">½</span>`);
  return b.join("");
}

function shotTile(s, selected, locked = false) {
  const r = ratios.get(s.id) || s.ratio || 1.5;
  return `<div class="shot ${selected ? "sel" : ""} ${locked ? "locked" : ""}" data-id="${esc(s.id)}" style="--r:${(+r).toFixed(4)}">
    <img loading="lazy" decoding="async" src="${thumbUrl(s)}" alt="">
    <span class="check" title="Select">${icon("check")}</span>
    <div class="badges">${shotBadges(s)}</div>
    ${s.why ? `<div class="why">${esc(s.why)}</div>` : `<div class="cap"><span>${esc(s.name)}</span><span>${esc(s.time.slice(11, 16))}</span></div>`}
  </div>`;
}

function dayHead(day, count, withSelect = true) {
  return `<h3 class="dayhead"><span>${longDate(day)}</span><span class="muted">${count}</span>
    ${withSelect ? `<button class="ghost small" data-selday="${day}">Select day</button>` : ""}</h3>`;
}

// shift+click from the last clicked Shot selects the range in between
function toggleSelection(st, ordered, id, shift, selectable = () => true) {
  const ids = ordered.map(s => s.id);
  if (shift && st.anchor && ids.includes(st.anchor) && ids.includes(id)) {
    const [a, b] = [ids.indexOf(st.anchor), ids.indexOf(id)].sort((x, y) => x - y);
    ids.slice(a, b + 1).filter(selectable).forEach(i => st.sel.add(i));
  } else {
    st.sel.has(id) ? st.sel.delete(id) : st.sel.add(id);
  }
  st.anchor = id;
}

function paintSelection(root, sel) {
  $$(".shot", root).forEach(t => t.classList.toggle("sel", sel.has(t.dataset.id)));
  root.classList.toggle("selecting", sel.size > 0);
}

// full-screen viewer: arrows, mouse wheel, Space selects, Enter plays a video, Esc closes
const viewer = { list: [], i: 0, opts: {}, loader: null, wheelAt: 0 };

function openViewer(list, index, opts) {
  Object.assign(viewer, { list, i: index, opts });
  $("#viewer").hidden = false;
  showViewer();
}

function showViewer() {
  const s = viewer.list[viewer.i];
  if (!s) return closeViewer();
  const img = $("#viewer .main");
  if (viewer.loader) { viewer.loader.src = ""; viewer.loader = null; }
  img.src = thumbUrl(s);                                         // already in the browser cache from the grid
  $("#viewer .info").innerHTML = `<b>${esc(s.name)}</b> <span class="muted">${esc(s.time)} · ${viewer.i + 1} of ${viewer.list.length}</span>
    <span class="vbadges">${shotBadges(s)}</span>${s.why ? `<span class="muted">${esc(s.why)}</span>` : ""}`;
  $("#v-play").hidden = s.kind !== "video";
  $("#v-delete").hidden = !viewer.opts.remove;
  const canSelect = viewer.opts.selectable ? viewer.opts.selectable(s) : true;
  $("#v-select").hidden = !viewer.opts.toggle || !canSelect;
  $("#v-select").textContent = viewer.opts.isSelected?.(s.id) ? "Selected" : "Select";
  $("#v-select").classList.toggle("on", !!viewer.opts.isSelected?.(s.id));
  $("#viewer .prev").disabled = viewer.i === 0;
  $("#viewer .next").disabled = viewer.i === viewer.list.length - 1;
  if (s.original && viewer.opts.original) {                        // then the full-size JPEG, once read
    const full = new Image();
    viewer.loader = full;
    full.onload = () => { if (viewer.loader === full) { img.src = full.src; viewer.loader = null; } };
    full.src = `/api/gallery/original?id=${encodeURIComponent(s.id)}&v=${encodeURIComponent(s.v)}`;
  }
  for (const j of [viewer.i + 1, viewer.i - 1]) if (viewer.list[j]) new Image().src = thumbUrl(viewer.list[j]);
}

function stepViewer(d) {
  const i = viewer.i + d;
  if (i >= 0 && i < viewer.list.length) { viewer.i = i; showViewer(); }
}

function closeViewer() {
  if (viewer.loader) { viewer.loader.src = ""; viewer.loader = null; }
  $("#viewer").hidden = true;
  $("#viewer .main").src = "";
  const s = viewer.list[viewer.i];
  viewer.opts.onClose?.(s);
}

function viewerToggle() {
  const s = viewer.list[viewer.i];
  if (!s || !viewer.opts.toggle || (viewer.opts.selectable && !viewer.opts.selectable(s))) return;
  viewer.opts.toggle(s.id);
  showViewer();
}

$("#viewer .prev").onclick = () => stepViewer(-1);
$("#viewer .next").onclick = () => stepViewer(1);
$("#v-close").onclick = closeViewer;
$("#v-select").onclick = viewerToggle;
$("#v-delete").onclick = () => viewer.opts.remove?.(viewer.list[viewer.i]);
$("#v-play").onclick = () => viewer.opts.play?.(viewer.list[viewer.i]);
$("#viewer").addEventListener("wheel", e => {
  e.preventDefault();
  if (Date.now() - viewer.wheelAt < 180 || Math.abs(e.deltaY) < 4) return;
  viewer.wheelAt = Date.now();
  stepViewer(e.deltaY > 0 ? 1 : -1);
}, { passive: false });
document.addEventListener("keydown", e => {
  if ($("#viewer").hidden) return;
  const k = e.key;
  if (k === "ArrowRight" || k === "ArrowDown" || k === "PageDown") stepViewer(1);
  else if (k === "ArrowLeft" || k === "ArrowUp" || k === "PageUp") stepViewer(-1);
  else if (k === "Home") { viewer.i = 0; showViewer(); }
  else if (k === "End") { viewer.i = viewer.list.length - 1; showViewer(); }
  else if (k === "Escape") closeViewer();
  else if (k === " ") viewerToggle();
  else if (k === "Delete" && viewer.opts.remove && !$("#dialog").open) viewer.opts.remove(viewer.list[viewer.i]);
  else if (k === "Enter" && viewer.list[viewer.i]?.kind === "video") viewer.opts.play?.(viewer.list[viewer.i]);
  else return;
  e.preventDefault();
});

// Ask before deleting Shots from the Memory card, warning about any Shot that is not Backed up.
// Returns what to send to /api/gallery/delete, or null when the user cancels.
async function confirmDelete(ids) {
  let shots;
  try { shots = (await api("/api/gallery/delete-check", { ids })).shots; }
  catch (e) { toast(e.message, true); return null; }
  if (!shots.length) return null;
  const risky = shots.filter(s => !s.backed_up), safe = shots.filter(s => s.backed_up), one = shots.length === 1;
  const first = shots[0].day, last = shots[shots.length - 1].day;
  const byWhy = {};
  risky.forEach(s => (byWhy[s.why] ??= []).push(s.name));
  const names = list => list.slice(0, 6).map(esc).join(", ") + (list.length > 6 ? ` and ${list.length - 6} more` : "");
  const html = `<h2 style="margin-top:0">Delete ${one ? esc(shots[0].name) : plural(shots.length, "Shot")} from the camera?</h2>
    <table><tr><td>Shots</td><td><b>${shots.length}</b></td></tr>
      <tr><td>Files</td><td><b>${shots.reduce((t, s) => t + s.files, 0)}</b></td></tr>
      <tr><td>Size</td><td><b>${fmtBytes(shots.reduce((t, s) => t + s.size, 0))}</b></td></tr>
      <tr><td>Taken</td><td><b>${first}</b>${last !== first ? ` to <b>${last}</b>` : ""}</td></tr></table>
    ${risky.length ? `<div class="notice bad"><b>${one ? "This Shot is not Backed up." : risky.length === shots.length
        ? "None of these Shots is Backed up." : `${risky.length} of these Shots ${risky.length === 1 ? "is" : "are"} not Backed up.`}</b>
      ${risky.length === 1 ? "It exists" : "They exist"} only on the Memory card: once deleted, ${risky.length === 1 ? "it is" : "they are"} lost for good.
      <ul style="margin:6px 0 0">${Object.entries(byWhy).map(([why, list]) => `<li>${esc(why)}: ${names(list)}</li>`).join("")}</ul></div>` : ""}
    <p class="muted">${safe.length ? "The PC copies of the Backed up Shots are checked again before deleting. " : ""}This cannot be undone.</p>`;
  const buttons = [{ label: "Cancel", value: "", cls: "ghost" }];
  if (risky.length && safe.length) buttons.push({ label: `Delete only the ${safe.length} Backed up`, value: "safe", cls: "ghost" });
  buttons.push({ label: !risky.length ? "Delete from camera" : one ? "Delete anyway" : `Delete all ${shots.length} anyway`, value: "all", cls: "danger" });
  const v = await ask(html, buttons);
  if (v === "safe") return { ids: safe.map(s => s.id), not_backed_up: [] };
  if (v === "all") return { ids: shots.map(s => s.id), not_backed_up: risky.map(s => s.id) };
  return null;
}

const playVideo = s => api("/api/gallery/open-video", { id: s.id }).then(() => toast(`Opening ${s.name} in the video player`)).catch(e => toast(e.message, true));

// ---------------------------------------------------------------- Gallery: every day in one scrolling timeline

function galleryView(params) {
  const st = { info: null, days: [], blocks: new Map(), byId: new Map(), sel: new Set(), anchor: null,
               kind: "all", state: "all", waiting: false, stopped: false, jobKey: null, observer: null, statesBusy: false };
  view.innerHTML = `<div class="page"><p class="muted">Looking for the camera…</p></div>`;

  async function open() {
    let r;
    try { r = await api("/api/gallery/open", {}); }
    catch (e) { if (!st.stopped) view.innerHTML = `<div class="page"><div class="notice bad">${esc(e.message)}</div><button onclick="route()">Try again</button></div>`; return; }
    if (st.stopped) return;
    if (!r.ok) { st.waiting = true; connectView("gallery", r, open); return; }
    st.waiting = false;
    st.info = r;
    if (status) status.gallery = r.transport;
    build();
    loadDays();
  }

  const matches = s => (st.kind === "all" || s.kind === st.kind) && (st.state === "all" || s.state === st.state);
  // every loaded Shot that passes the filters, in timeline order (newest day first, oldest Shot first within a day)
  const ordered = () => st.days.flatMap(d => (st.blocks.get(d.day)?.shots || []).filter(matches));

  function build() {
    const { caps, transport, label } = st.info;
    $("#where").textContent = `Gallery · ${TRANSPORT[transport]} (${label})`;
    view.innerHTML = `<div class="gallery">
      <nav class="sidebar"><div id="days"><p class="muted" style="padding:0 14px">Reading the Memory card…</p></div>
        <div class="sidefoot">
          <button id="cleanup" class="ghost small" ${caps.delete ? "" : "disabled"}
            title="${caps.delete ? "Delete old Backed up Shots from the camera" : "Cleanup needs the camera over USB (Mass Storage)"}">Cleanup…</button>
          ${transport === "usb" ? `<button id="eject" class="ghost small" title="Unmount the Memory card so the camera can be unplugged">Eject</button>` : ""}
          <input type="range" id="size" min="120" max="460" step="10" value="${rowHeight()}" title="Tile size">
        </div></nav>
      <section class="content">
        <div class="toolbar">
          <div class="seg" id="f-kind" ${caps.video ? "" : "hidden"}>
            <button data-kind="all" class="on">All</button><button data-kind="photo">Photos</button><button data-kind="video">Videos</button></div>
          <select id="f-state"><option value="all">Any import state</option><option value="not">Not imported</option>
            <option value="partly">Partly imported</option><option value="imported">Imported</option></select>
          <span class="group"><button class="ghost small" data-sel="all">Select all</button>
            <button class="ghost small" data-sel="not">Select not imported</button></span>
          <span class="spacer"></span>
          <label title="${caps.raw ? "Import the RAW file of each Shot too" : "RAW files cannot be read over Wi‑Fi: connect by USB"}">
            <input type="checkbox" id="raw" ${caps.raw && st.info.import_raw ? "checked" : ""} ${caps.raw ? "" : "disabled"}> Also import RAW files</label>
          <span id="selinfo" class="muted"></span><button class="ghost small iconbutton" data-sel="none" id="sel-none" hidden
            title="Clear the selection" aria-label="Clear the selection">${icon("close")}</button>
          <button id="delete" class="ghost iconbutton" disabled aria-label="Delete"
            title="${caps.delete ? "Delete the selected Shots from the camera (Delete key)" : "Deleting needs the camera over USB (Mass Storage)"}">${icon("trash")}</button>
          <button id="again" class="ghost" hidden title="Import again the selected Shots whose PC copy is missing or changed">Import again</button>
          <button id="import" disabled>Import</button>
        </div>
        <div id="folder-warn"></div>
        <div class="timeline" id="timeline"></div>
      </section></div>`;
    $$("#f-kind button").forEach(b => b.onclick = () => {
      st.kind = b.dataset.kind;
      $$("#f-kind button").forEach(x => x.classList.toggle("on", x === b));
      renderAll();
    });
    $("#f-state").onchange = e => { st.state = e.target.value; renderAll(); };
    $$("[data-sel]").forEach(b => b.onclick = () => selectAll(b.dataset.sel));
    $("#size").oninput = e => setRowHeight(+e.target.value);
    $("#raw").onchange = updateButtons;
    $("#import").onclick = () => doImport(false);
    $("#again").onclick = () => doImport(true);
    $("#delete").onclick = () => doDelete([...st.sel]);
    $("#cleanup").onclick = () => (location.hash = "#/cleanup");
    if ($("#eject")) $("#eject").onclick = eject;

    const tl = $("#timeline");
    tl.onclick = e => {
      const dayBtn = e.target.closest("[data-selday]");
      if (dayBtn) return toggleDay(dayBtn.dataset.selday);
      const tile = e.target.closest(".shot");
      if (!tile) return;
      const id = tile.dataset.id;
      if (e.target.closest(".check") || e.ctrlKey || e.metaKey || e.shiftKey || st.sel.size) {
        toggleSelection(st, ordered(), id, e.shiftKey);
        selectionChanged();
      } else {
        const list = ordered();
        openViewer(list, list.findIndex(s => s.id === id), viewerOptions());
      }
    };
    tl.ondblclick = e => {                     // in selection mode a double click still opens the viewer
      const tile = e.target.closest(".shot");
      if (!tile || !st.sel.size) return;
      const list = ordered();
      openViewer(list, list.findIndex(s => s.id === tile.dataset.id), viewerOptions());
    };
    let pending = false;
    tl.onscroll = () => { if (!pending) { pending = true; requestAnimationFrame(() => { pending = false; syncSidebar(); }); } };
  }

  const viewerOptions = () => ({
    original: st.info.caps.original, isSelected: id => st.sel.has(id), play: playVideo,
    remove: st.info.caps.delete ? s => doDelete([s.id], true) : null,
    toggle: id => { st.sel.has(id) ? st.sel.delete(id) : st.sel.add(id); selectionChanged(); },
    onClose: s => { const t = s && $(`.shot[data-id="${CSS.escape(s.id)}"]`); if (t) t.scrollIntoView({ block: "nearest" }); },
  });

  async function loadDays() {
    try { st.days = (await api("/api/gallery/days")).days; }
    catch (e) { $("#days").innerHTML = `<p class="notice bad">${esc(e.message)}</p>`; return; }
    if (st.stopped) return;
    const years = {};
    for (const d of st.days) { const [y, m] = d.day.split("-"); ((years[y] ??= {})[m] ??= []).push(d); }
    const monthName = m => new Date(2000, +m - 1, 1).toLocaleString(undefined, { month: "long" });
    const dayName = d => new Date(d + "T12:00").toLocaleString(undefined, { weekday: "short", day: "numeric" });
    $("#days").innerHTML = st.days.length ? Object.keys(years).sort().reverse().map(y => `<details open><summary>${y}</summary>
      ${Object.keys(years[y]).sort().reverse().map(m => `<details class="month" open><summary>${monthName(m)}</summary>
        ${years[y][m].map(d => `<div class="day" data-day="${d.day}" title="${plural(d.photos, "photo")}, ${plural(d.videos, "video")}">
          <span>${dayName(d.day)}</span><span class="n">${d.photos + d.videos}</span></div>`).join("")}</details>`).join("")}</details>`).join("")
      : `<p class="muted" style="padding:0 14px">The Memory card is empty.</p>`;
    $$("#days .day").forEach(el => el.onclick = () => jumpTo(el.dataset.day));

    const tl = $("#timeline");
    tl.innerHTML = st.days.length ? st.days.map(d => `<section class="dayblock" data-day="${d.day}">
        ${dayHead(d.day, [d.photos && plural(d.photos, "photo"), d.videos && plural(d.videos, "video")].filter(Boolean).join(", "))}
        <div class="rows" style="min-height:${estimate(d.photos + d.videos)}px"></div></section>`).join("")
      : `<div class="empty">No Shots on the Memory card.</div>`;
    for (const d of st.days) st.blocks.set(d.day, { info: d, shots: null, loading: null });
    st.observer = new IntersectionObserver(entries => entries.forEach(e => e.isIntersecting && loadBlock(e.target.dataset.day)),
                                           { root: tl, rootMargin: "1500px 0px" });
    $$(".dayblock", tl).forEach(el => st.observer.observe(el));
    const start = params.get("day");
    if (start && st.blocks.has(start)) jumpTo(start);
    syncSidebar();
  }

  function estimate(n) {
    const width = Math.max(300, ($("#timeline")?.clientWidth || 1000) - 28);
    const perRow = Math.max(1, Math.floor(width / (rowHeight() * 1.3)));
    return Math.ceil(n / perRow) * (rowHeight() + 4);
  }

  function loadBlock(day) {
    const b = st.blocks.get(day);
    if (!b || b.shots || b.loading) return b?.loading;
    b.loading = api(`/api/gallery/day?day=${day}`).then(r => {
      if (st.stopped) return;
      b.shots = r.shots;
      r.shots.forEach(s => st.byId.set(s.id, s));
      renderBlock(day);
      updateButtons();
    }).catch(e => {
      b.loading = null;
      const rows = $(`.dayblock[data-day="${day}"] .rows`);
      if (rows) rows.innerHTML = `<div class="empty">${esc(e.message)}</div>`;
    });
    return b.loading;
  }

  function renderBlock(day) {
    const b = st.blocks.get(day);
    const el = $(`.dayblock[data-day="${day}"]`);
    if (!b || !el) return;
    const rows = $(".rows", el);
    if (!b.shots) {                                        // not read yet: hide only when the counts already say so
      el.hidden = (st.kind === "video" && !b.info.videos) || (st.kind === "photo" && !b.info.photos);
      return;
    }
    const shots = b.shots.filter(matches);
    el.hidden = !shots.length;
    rows.style.minHeight = "";
    rows.innerHTML = shots.map(s => shotTile(s, st.sel.has(s.id))).join("");
  }

  function renderAll() {
    for (const day of st.blocks.keys()) renderBlock(day);
    selectionChanged();
    syncSidebar();
  }

  function jumpTo(day) {
    const el = $(`.dayblock[data-day="${day}"]`);
    if (!el) return;
    if (el.hidden) { toast("No Shots on that day match the filters."); return; }
    el.scrollIntoView({ block: "start" });
    loadBlock(day);
  }

  // highlight, in the sidebar, the day at the top of the timeline
  function syncSidebar() {
    const tl = $("#timeline");
    if (!tl) return;
    const top = tl.scrollTop + 60;
    const block = $$(".dayblock", tl).find(el => !el.hidden && el.offsetTop + el.offsetHeight > top);
    const day = block?.dataset.day;
    $$("#days .day").forEach(el => {
      const on = el.dataset.day === day;
      if (on && !el.classList.contains("on")) el.scrollIntoView({ block: "nearest" });
      el.classList.toggle("on", on);
      el.classList.toggle("hidden-day", !!$(`.dayblock[data-day="${el.dataset.day}"]`)?.hidden);
    });
  }

  function toggleDay(day) {
    const shots = (st.blocks.get(day)?.shots || []).filter(matches);
    const all = shots.length && shots.every(s => st.sel.has(s.id));
    shots.forEach(s => all ? st.sel.delete(s.id) : st.sel.add(s.id));
    selectionChanged();
  }

  async function selectAll(which) {
    if (which === "none") { st.sel.clear(); return selectionChanged(); }
    const missing = st.days.filter(d => !st.blocks.get(d.day).shots);
    if (missing.length) {
      toast(`Reading ${plural(missing.length, "day")} from the camera…`);
      for (const d of missing) { await loadBlock(d.day); if (st.stopped) return; }
    }
    ordered().filter(s => which === "all" || s.state !== "imported").forEach(s => st.sel.add(s.id));
    selectionChanged();
  }

  function selectionChanged() {
    const tl = $("#timeline");
    if (!tl) return;
    paintSelection(tl, st.sel);
    $$("[data-selday]", tl).forEach(btn => {
      const shots = (st.blocks.get(btn.dataset.selday)?.shots || []).filter(matches);
      btn.textContent = shots.length && shots.every(s => st.sel.has(s.id)) ? "Deselect day" : "Select day";
    });
    updateButtons();
  }

  function updateButtons() {
    if (!$("#import")) return;
    const chosen = [...st.sel].map(id => st.byId.get(id)).filter(Boolean);
    const blocked = status && !status.import_folder_available;
    const size = chosen.reduce((t, s) => t + Object.entries(s.files)
      .filter(([k]) => k !== "RAW" || $("#raw").checked || s.raw_only).reduce((a, [, f]) => a + (f.size || 0), 0), 0);
    $("#selinfo").textContent = chosen.length ? `${chosen.length} selected · ${fmtBytes(size)}` : "";
    $("#sel-none").hidden = !chosen.length;
    $("#import").disabled = !chosen.length || blocked;
    $("#again").hidden = !chosen.some(s => s.copy === "missing" || s.copy === "changed");
    $("#again").disabled = blocked;
    $("#delete").disabled = !chosen.length || !st.info.caps.delete || !!status?.job?.running;
    if (st.info.caps.delete) $("#cleanup").disabled = blocked;
  }

  async function doImport(again) {
    try {
      const r = await api("/api/gallery/import", { ids: [...st.sel], include_raw: $("#raw").checked, again });
      if (!r.added) toast(again ? "Nothing to import again in the selection." : "Everything selected is already imported.");
      else toast(`${plural(r.added, "file")} added to the Import` + (r.skipped ? `, ${r.skipped} already imported` : ""));
      st.sel.clear();
      selectionChanged();
    } catch (e) { toast(e.message, true); }
  }

  async function doDelete(ids, fromViewer = false) {
    if (status?.job?.running) return toast("Wait for the running job to finish.", true);
    const req = await confirmDelete(ids);
    if (!req || !req.ids.length) return;
    try { await api("/api/gallery/delete", req); }
    catch (e) { return toast(e.message, true); }
    st.watchDelete = true;
    req.ids.forEach(id => st.sel.delete(id));
    selectionChanged();
    toast(`Deleting ${plural(req.ids.length, "Shot")} from the camera…`);
    if (fromViewer) {                              // the viewer moves on to the next Shot
      const gone = new Set(req.ids);
      const cur = viewer.list[viewer.i];
      viewer.list = viewer.list.filter(s => !gone.has(s.id));
      viewer.i = Math.min(viewer.i, viewer.list.length - 1);
      if (cur && gone.has(cur.id)) $(`.shot[data-id="${CSS.escape(cur.id)}"]`)?.classList.add("deleting");
      viewer.list.length ? showViewer() : closeViewer();
    } else req.ids.forEach(id => $(`.shot[data-id="${CSS.escape(id)}"]`)?.classList.add("deleting"));
  }

  // after a deletion, read the Memory card again and keep the timeline where it was
  async function reload() {
    const tl = $("#timeline");
    const block = tl && $$(".dayblock", tl).find(el => !el.hidden && el.offsetTop + el.offsetHeight > tl.scrollTop + 60);
    const day = block?.dataset.day, offset = block ? tl.scrollTop - block.offsetTop : 0;
    st.observer?.disconnect();
    st.blocks.clear();
    st.byId.clear();
    await loadDays();
    if (st.stopped || !day || !st.blocks.has(day)) return selectionChanged();
    await loadBlock(day);
    const el = $(`.dayblock[data-day="${day}"]`);
    if (el && !el.hidden) $("#timeline").scrollTop = el.offsetTop + Math.max(0, offset);
    selectionChanged();
  }

  // while an Import runs, update the badges of the Shots on screen without redrawing them
  async function refreshStates() {
    if (st.statesBusy || !st.byId.size) return;
    st.statesBusy = true;
    try {
      const states = await api("/api/gallery/states", { ids: [...st.byId.keys()] });
      for (const [id, state] of Object.entries(states)) {
        const s = st.byId.get(id);
        if (!s) continue;
        Object.assign(s, state);
        const tile = $(`.shot[data-id="${CSS.escape(id)}"] .badges`);
        if (tile) tile.innerHTML = shotBadges(s);
      }
      updateButtons();
    } catch (e) { /* the next status poll tries again */ }
    st.statesBusy = false;
  }

  async function eject() {
    if (status?.job?.running && !await confirmDlg("An Import is running. Ejecting stops it.", "Stop and eject", "danger")) return;
    try {
      await api("/api/gallery/eject", { force: true });
      if (status) status.gallery = null;
      toast("Memory card ejected: you can unplug the camera.");
      location.hash = "#/";
    } catch (e) { toast(e.message, true); }
  }

  const onKey = e => {                             // Delete key: delete the selected Shots
    if (e.key !== "Delete" || !st.sel.size || !$("#viewer").hidden || $("#dialog").open || !st.info?.caps.delete) return;
    if (e.target.closest?.("input, select, textarea")) return;
    e.preventDefault();
    doDelete([...st.sel]);
  };
  document.addEventListener("keydown", onKey);

  open();
  return {
    stop() { st.stopped = true; document.removeEventListener("keydown", onKey); st.observer?.disconnect(); if (!$("#viewer").hidden) closeViewer(); },
    onStatus(s) {
      if (st.waiting && cameraReadyFor("gallery", s)) { st.waiting = false; open(); return; }
      if (!st.info || !$("#timeline")) return;
      $("#folder-warn").innerHTML = s.import_folder_available ? "" :
        `<div class="notice bad" style="margin:10px 14px 0">The Import folder is not available (unplugged disk?). Import and Cleanup are off until it is back. <a href="#/settings">Settings</a></div>`;
      updateButtons();
      const j = s.job;
      if (st.watchDelete && j.kind === "cleanup" && !j.running && !j.queued) {
        st.watchDelete = false;
        const r = j.result || {};
        if (j.stopped || r.skipped?.length) deletionResult(j, "Deletion");
        else toast(`${plural(r.deleted_shots ?? 0, "Shot")} deleted, ${fmtBytes(r.freed)} freed. Before shooting again, run Recover Image DB on the camera.`, false, 8000);
        reload();
      }
      const key = `${s.job.kind}|${s.job.done}|${s.job.running}`;
      if (st.jobKey !== null && key !== st.jobKey) refreshStates();
      st.jobKey = key;
    },
  };
}

// ---------------------------------------------------------------- Cleanup

function deletionResult(j, what) {
  const r = j.result || {};
  return ask(`<h2 style="margin-top:0">${what} ${j.stopped ? "stopped" : "finished"}</h2>
    <p><b>${r.deleted_shots ?? 0}</b> Shots (${r.deleted_files ?? 0} files) deleted, ${fmtBytes(r.freed)} freed.</p>
    ${j.stopped ? `<div class="notice bad">${esc(j.stopped)}</div>` : ""}
    ${(r.skipped || []).length ? `<p>Kept on the camera, because they are no longer Backed up:</p><ul>${r.skipped.map(x => `<li>${esc(x.shot)}: ${esc(x.why)}</li>`).join("")}</ul>` : ""}
    <div class="notice">Before shooting again, run <b>Menu › Setup › Recover Image DB</b> on the camera so its playback list matches the Memory card.</div>`,
    [{ label: "OK", value: "ok" }]);
}

function cleanupView() {
  if (!status?.gallery) { location.hash = "#/gallery"; return {}; }
  const st = { data: null, sel: new Set(), anchor: null, months: null, stopped: false, watching: null };
  $("#where").textContent = "Gallery · Cleanup";
  view.innerHTML = `<div class="content" style="height:100%">
    <div class="toolbar">
      <a href="#/gallery">‹ Gallery</a>
      <span id="range" class="muted"></span>
      <label>Window <input type="number" id="months" min="1" max="120" style="width:64px"> months</label>
      <button class="ghost small" id="sel-backed">Select all Backed up</button>
      <button class="ghost small" id="sel-none">Select none</button>
      <span class="spacer"></span><span id="selinfo" class="muted"></span>
      <button class="danger" id="delete" disabled>Delete from camera…</button>
    </div>
    <div id="explain" style="padding:10px 14px 0"></div>
    <div class="timeline" id="timeline"><div class="empty">Checking which Shots are Backed up…</div></div></div>`;

  const backed = () => st.data.shots.filter(s => s.backed_up);
  const sizeOf = shots => shots.reduce((t, s) => t + Object.values(s.files).reduce((a, f) => a + (f.size || 0), 0), 0);

  async function load() {
    try { st.data = await api(`/api/gallery/cleanup${st.months ? `?months=${st.months}` : ""}`); }
    catch (e) { $("#timeline").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    if (st.stopped) return;
    st.months = st.data.months;
    $("#months").value = st.months;
    const ids = new Set(backed().map(s => s.id));
    st.sel = new Set([...st.sel].filter(i => ids.has(i)));
    $("#range").innerHTML = st.data.start ? `From the oldest Shot, <b>${st.data.start}</b>, to <b>${st.data.end}</b>` : "";
    const n = backed().length;
    $("#explain").innerHTML = `<div class="notice">${st.data.shots.length} of the ${st.data.total_on_card} Shots on the Memory card are in the Cleanup window;
      <b>${n}</b> ${n === 1 ? "is" : "are"} Backed up. Only Backed up Shots can be deleted: every file imported, and its PC copy checked unchanged
      just before deleting. The others are locked, with the reason.</div>`;
    const days = [];
    for (const s of st.data.shots) { if (days.at(-1)?.day !== s.day) days.push({ day: s.day, shots: [] }); days.at(-1).shots.push(s); }
    $("#timeline").innerHTML = days.length ? days.map(d => `<section class="dayblock">
        ${dayHead(d.day, `${plural(d.shots.length, "Shot")}, ${d.shots.filter(s => s.backed_up).length} Backed up`, false)}
        <div class="rows">${d.shots.map(s => shotTile(s, st.sel.has(s.id), !s.backed_up)).join("")}</div></section>`).join("")
      : `<div class="empty">No Shots on the Memory card.</div>`;
    changed();
  }

  function changed() {
    paintSelection($("#timeline"), st.sel);
    const chosen = st.data.shots.filter(s => st.sel.has(s.id));
    $("#selinfo").textContent = chosen.length ? `${plural(chosen.length, "Shot")} selected · ${fmtBytes(sizeOf(chosen))}` : "";
    $("#delete").disabled = !chosen.length || !status?.import_folder_available;
  }

  const selectable = s => s.backed_up;
  const viewerOptions = () => ({
    original: true, selectable, isSelected: id => st.sel.has(id), play: playVideo,
    toggle: id => { st.sel.has(id) ? st.sel.delete(id) : st.sel.add(id); changed(); },
  });
  $("#timeline").onclick = e => {
    const tile = e.target.closest(".shot");
    if (!tile || !st.data) return;
    const s = st.data.shots.find(x => x.id === tile.dataset.id);
    if (e.target.closest(".check") || e.ctrlKey || e.shiftKey || st.sel.size) {
      if (!s.backed_up) return toast(`${s.name} cannot be deleted: ${s.why}`, true);
      toggleSelection(st, st.data.shots, s.id, e.shiftKey, id => st.data.shots.find(x => x.id === id)?.backed_up);
      changed();
    } else {
      openViewer(st.data.shots, st.data.shots.indexOf(s), viewerOptions());
    }
  };
  $("#timeline").ondblclick = e => {
    const tile = e.target.closest(".shot");
    if (tile && st.sel.size) openViewer(st.data.shots, st.data.shots.findIndex(x => x.id === tile.dataset.id), viewerOptions());
  };
  $("#sel-backed").onclick = () => { backed().forEach(s => st.sel.add(s.id)); changed(); };
  $("#sel-none").onclick = () => { st.sel.clear(); changed(); };
  $("#months").onchange = e => { const m = parseInt(e.target.value, 10); if (m >= 1) { st.months = m; load(); } };
  $("#delete").onclick = async () => {
    const chosen = st.data.shots.filter(s => st.sel.has(s.id));
    const files = chosen.reduce((t, s) => t + Object.keys(s.files).length, 0);
    const ok = await confirmDlg(`<h2 style="margin-top:0">Delete from the camera?</h2>
      <table><tr><td>Shots</td><td><b>${chosen.length}</b></td></tr><tr><td>Files</td><td><b>${files}</b></td></tr>
      <tr><td>Size</td><td><b>${fmtBytes(sizeOf(chosen))}</b></td></tr>
      <tr><td>Taken</td><td><b>${chosen[0].day}</b> to <b>${chosen[chosen.length - 1].day}</b></td></tr></table>
      <p class="muted">Every PC copy is checked again first; a Shot whose copy is missing or changed is skipped. This cannot be undone.</p>`,
      "Delete from camera", "danger");
    if (!ok) return;
    try {
      await api("/api/gallery/cleanup", { ids: [...st.sel] });
      st.watching = true;
      st.sel.clear();
    } catch (e) { toast(e.message, true); }
  };

  load();
  return {
    stop() { st.stopped = true; if (!$("#viewer").hidden) closeViewer(); },
    onStatus(s) {
      const j = s.job;
      if (!st.watching || j.kind !== "cleanup" || j.running || j.queued) return;
      st.watching = false;
      deletionResult(j, "Cleanup");
      load();
    },
  };
}

// ---------------------------------------------------------------- camera panel (Remote and Stop motion)

// live view as an MJPEG <img>; if the stream breaks, ask for it again
function attachStream(img, st) {
  img.onerror = () => setTimeout(() => { if (!st.stopped && img.isConnected && img.getAttribute("src")) img.src = `/api/remote/stream?t=${Date.now()}`; }, 2000);
  img.src = `/api/remote/stream?t=${Date.now()}`;
}

function lostCameraText(s) {
  const why = s.transport === "wifi"
    ? "Check that Smart Remote is still open on the camera (it closes when the camera sleeps or the menu is used) and that this PC is on the Camera Wi‑Fi."
    : "Check the USB cable and that the camera is still in PC Remote mode.";
  return `The camera is not answering${s.error ? ` (${esc(s.error)})` : ""}. ${why}`;
}

function bindControls(st) {
  $("#conn").onclick = async e => {
    if (e.target.id !== "reconnect") return;
    e.target.disabled = true;
    try { await api("/api/remote/close", {}); } catch (err) { /* reconnect anyway */ }
    if (status) status.remote = status.stopmotion = null;
    route();
  };
  $("#ctls").onchange = async e => {
    const sel = e.target.closest("select");
    if (!sel) return;
    sel.disabled = true;
    try { await api("/api/remote/set", { key: sel.dataset.key, value: sel.value }); }
    catch (err) { toast(err.message, true); }
    st.sig = null;
  };
}

function renderCameraPanel(s, st) {
  $("#conn").innerHTML = s.connected
    ? `<div class="muted"><span class="dot ok"></span>Connected over ${TRANSPORT[s.transport]}${s.battery != null ? ` · battery ${s.battery}%` : ""}</div>`
    : s.error ? `<div class="notice bad">${lostCameraText(s)}<p style="margin:8px 0 0"><button class="small" id="reconnect">Reconnect</button></p></div>`
              : `<div class="muted">Connecting to the camera…</div>`;
  const sig = JSON.stringify(s.controls);
  if (sig !== st.sig && !$("#ctls select:focus")) {
    st.sig = sig;
    $("#ctls").innerHTML = s.controls.map(c => {
      const known = c.choices.some(o => o.value === c.value);
      const value = c.editable
        ? `<select data-key="${c.key}">${known ? "" : `<option>${esc(c.value ?? "?")}</option>`}${c.choices.map(o =>
            `<option value="${o.value}" ${o.value === c.value ? "selected" : ""}>${esc(o.label)}</option>`).join("")}</select>`
        : `<span class="val">${esc(c.choices.find(o => o.value === c.value)?.label ?? c.value ?? "–")}</span>`;
      return `<div class="ctl"><span class="name">${esc(c.name)}</span>${value}${c.reason ? `<span class="reason">${esc(c.reason)}</span>` : ""}</div>`;
    }).join("");
  }
}

// ---------------------------------------------------------------- Remote

function remoteView() {
  const st = { waiting: false, stopped: false, timer: null, sig: null, liveOn: false, shooting: false };
  view.innerHTML = `<div class="page"><p class="muted">Looking for the camera…</p></div>`;

  async function open() {
    let r;
    try { r = await api("/api/remote/open", {}); }
    catch (e) { if (!st.stopped) view.innerHTML = `<div class="page"><div class="notice bad">${esc(e.message)}</div><button onclick="route()">Try again</button></div>`; return; }
    if (st.stopped) return;
    if (!r.ok) { st.waiting = true; connectView("remote", r, open); return; }
    st.waiting = false;
    if (status) status.remote = r.transport;
    build(r.transport);
    tick();
  }

  function build(transport) {
    $("#where").textContent = `Remote · ${TRANSPORT[transport]}`;
    view.innerHTML = `<div class="remote"><section class="stage">
        <div class="live" id="live"><span class="muted">Connecting…</span></div>
        <div class="controlsrow">
          <button class="ghost" id="zoom-out">− Zoom</button>
          <button class="shutter" id="shoot" title="Shoot (Space)">Shoot</button>
          <button class="ghost" id="zoom-in">Zoom +</button></div>
        <div class="muted" id="zoomnote" style="text-align:center;font-size:12px"></div>
      </section>
      <aside class="side"><div id="conn"></div><h2>Camera settings</h2><div id="ctls"></div>
        <h2>This session</h2><div class="session" id="session"><span class="muted">Nothing shot yet.</span></div></aside></div>`;
    $("#shoot").onclick = shoot;
    for (const dir of ["in", "out"]) {
      const b = $(`#zoom-${dir}`);
      b.onpointerdown = () => api("/api/remote/zoom", { direction: dir, movement: "start" }).catch(e => toast(e.message, true));
      b.onpointerup = b.onpointerleave = e => { if (e.buttons === 0 || e.type === "pointerup") api("/api/remote/zoom", { direction: dir, movement: "stop" }).catch(() => {}); };
    }
    bindControls(st);
    $("#session").onclick = e => {
      const row = e.target.closest("[data-path]");
      if (row) lightbox(`/api/remote/image?path=${encodeURIComponent(row.dataset.path)}`, row.dataset.name);
    };
  }

  async function shoot() {
    if (st.shooting) return;
    st.shooting = true;
    $("#shoot").classList.add("busy");
    $("#shoot").textContent = "…";
    try {
      const r = await api("/api/remote/shoot", {});
      toast(r.files.length ? `Saved ${r.files.map(f => f.name).join(", ")}` : "Shot taken");
    } catch (e) { toast(e.message, true); }
    st.shooting = false;
    if ($("#shoot")) { $("#shoot").classList.remove("busy"); $("#shoot").textContent = "Shoot"; }
  }

  function render(s) {
    renderCameraPanel(s, st);
    const live = $("#live");
    if (s.liveview.available) {
      if (!st.liveOn) { live.innerHTML = `<img alt="Live view"><span class="reason" hidden></span>`; attachStream($("img", live), st); st.liveOn = true; }
      const note = $(".reason", live);
      note.hidden = s.connected && !s.liveview.stalled;
      note.textContent = s.connected ? "Live view paused: the camera is not sending pictures" : "Camera not answering";
    } else {
      const img = s.last_image ? `<img src="/api/remote/image?path=${encodeURIComponent(s.last_image)}" alt="">` : "";
      const html = `${img}<span class="reason">${esc(s.liveview.reason)}${s.last_image ? " · showing the last shot" : ""}</span>`;
      if (live.dataset.html !== html) { live.innerHTML = html; live.dataset.html = html; }
    }
    $("#shoot").disabled = !s.shutter.available && !st.shooting;
    $("#zoom-in").disabled = $("#zoom-out").disabled = !s.zoom.available;
    $("#zoomnote").textContent = s.zoom.available ? (s.zoom.note || "") : (s.zoom.reason || "");
    if (s.shots.length) {
      $("#session").innerHTML = s.shots.slice().reverse().map(f => `<div ${f.kind === "RAW" ? "" : `data-path="${esc(f.path)}" data-name="${esc(f.name)}" style="cursor:zoom-in"`}>
        <span>${esc(f.name)}</span><span class="muted">${f.kind} · ${fmtBytes(f.size)}</span></div>`).join("");
    }
  }

  async function tick() {
    if (st.stopped) return;
    try { const s = await api("/api/remote/state"); if (!st.stopped && $("#ctls")) render(s); }
    catch (e) { if ($("#conn")) $("#conn").innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; }
    st.timer = setTimeout(tick, 1000);
  }

  const onKey = e => { if (e.code === "Space" && $("#shoot") && !e.target.closest("input, select, button")) { e.preventDefault(); shoot(); } };
  document.addEventListener("keydown", onKey);
  open();
  return {
    stop() { st.stopped = true; clearTimeout(st.timer); document.removeEventListener("keydown", onKey); const img = $("#live img"); if (img) img.src = ""; },
    onStatus(s) { if (st.waiting && cameraReadyFor("remote", s)) { st.waiting = false; open(); } },
  };
}

// ---------------------------------------------------------------- Stop motion

const EXPORT_FORMATS = [["mp4", "MP4 (H.264)"], ["mkv", "MKV (H.264, higher quality)"], ["webm", "WebM (VP9)"], ["gif", "GIF (loops, large files)"]];

function stopmotionView() {
  const st = { waiting: false, stopped: false, timer: null, sig: null, transport: null, live: null, shooting: false,
               seq: null, cur: null, playing: null, images: new Map(),
               fps: +localStorage.getItem("sony-remote.sm-fps") || 12, onion: +(localStorage.getItem("sony-remote.sm-onion") ?? 35),
               onionOn: true, loop: true };
  view.innerHTML = `<div class="page"><p class="muted">Looking for the camera…</p></div>`;

  async function open() {
    let r;
    try { r = await api("/api/stopmotion/open", {}); }
    catch (e) { if (!st.stopped) view.innerHTML = `<div class="page"><div class="notice bad">${esc(e.message)}</div><button onclick="route()">Try again</button></div>`; return; }
    if (st.stopped) return;
    if (!r.ok) { st.waiting = true; connectView("stopmotion", r, open); return; }
    st.waiting = false;
    st.transport = r.transport;
    if (status) { status.stopmotion = r.transport; status.remote = null; }
    build();
    tick();
    const seq = await api("/api/stopmotion/state");
    if (st.stopped) return;
    if (seq.folder) setSession(seq); else chooseSession(true);
  }

  // ---- sessions

  async function chooseSession(first) {
    let list;
    try { list = await api("/api/stopmotion/sessions"); } catch (e) { return toast(e.message, true); }
    if (st.stopped) return;
    const others = list.sessions.filter(x => !x.current);
    if (first && !others.length) return newSession("");
    pause();
    const when = t => new Date(t * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
    const pending = ask(`<h2 style="margin-top:0">Stop‑motion session</h2>
      <p class="muted">Continue a previous session or start a new one. Sessions are folders in <code>${esc(list.root)}</code>.</p>
      ${others.length ? `<div class="sessions">${others.slice(0, 40).map(x => `
        <button class="sessionpick" value="continue:${esc(x.name)}">
          <img src="/api/stopmotion/session-thumb?name=${encodeURIComponent(x.name)}&v=${x.last}" alt="" onerror="this.style.visibility='hidden'">
          <span><b>${esc(x.name)}</b><br><span class="muted">${plural(x.frames, "Frame")} · ${when(x.modified)}</span></span>
        </button>`).join("")}</div>` : ""}
      <div class="field"><label for="new-name">New session name <span class="muted">(optional)</span></label>
        <input type="text" id="new-name" placeholder="date and time" style="width:100%"></div>`,
      [{ label: first ? "Back" : "Cancel", value: "", cls: "ghost" }, { label: "New session", value: "new" }]);
    $("#new-name").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); $("#dialog").close("new"); } };
    const choice = await pending;
    if (choice.startsWith("continue:")) {
      try { setSession(await api("/api/stopmotion/continue", { name: choice.slice(9) })); } catch (e) { toast(e.message, true); }
    } else if (choice === "new") {
      newSession($("#new-name").value);
    } else if (first) {
      location.hash = "#/";
    }
  }

  async function newSession(name) {
    try { setSession(await api("/api/stopmotion/new", { name })); toast(`New session: ${st.seq.name}`); }
    catch (e) { toast(e.message, true); if (!st.seq) chooseSession(true); }
  }

  function setSession(seq) {
    st.seq = seq;
    st.images.clear();
    seq.frames.forEach(preload);
    renderStrip();
    renderExport(seq.export);
    showLive();
  }

  // ---- layout

  function build() {
    $("#where").textContent = `Stop motion · ${TRANSPORT[st.transport]}`;
    view.innerHTML = `<div class="remote stopmotion"><section class="stage">
        <div class="live" id="sm-stage">
          <img id="sm-live" alt="" hidden><img id="sm-onion" alt="" hidden><img id="sm-frame" alt="" hidden>
          <span class="reason" id="sm-reason" hidden></span><span class="framelabel" id="sm-label"></span>
        </div>
        <div class="controlsrow wrap">
          <button class="ghost" id="sm-live-btn" title="Back to live view (L)"><span class="livedot"></span>Live</button>
          <span class="seg"><button id="sm-first" title="First Frame (Home)">${icon("first")}</button><button id="sm-prev" title="Previous Frame (←)">${icon("prev")}</button>
            <button id="sm-play" title="Play / pause (P)">${icon("play")}Play</button><button id="sm-next" title="Next Frame (→)">${icon("next")}</button>
            <button id="sm-last" title="Last Frame (End)">${icon("last")}</button></span>
          <button class="shutter" id="shoot" title="Take a Frame (Space)">Frame</button>
          <label class="muted" title="Playback speed">FPS <input type="range" id="sm-fps" min="1" max="30" value="${st.fps}"> <b id="sm-fps-val">${st.fps}</b></label>
          <label class="muted"><input type="checkbox" id="sm-loop" checked> Loop</label>
          <label class="muted" id="sm-onion-ctl" title="The last Frame over the live view (O)">Onion skin
            <input type="range" id="sm-onion-amt" min="0" max="80" value="${st.onion}"></label>
        </div>
        <div class="filmstrip" id="strip"></div>
      </section>
      <aside class="side"><div id="conn"></div>
        <h2>Session</h2><div id="seqinfo" class="muted"></div>
        <p class="btnrow"><button class="ghost small" id="sm-switch">Sessions…</button>
          <button class="ghost small" id="sm-folder">Open folder</button>
          <button class="ghost small" id="sm-remove" disabled title="Move the Frame shown to the session's removed folder (Delete)">Remove Frame</button></p>
        <p><button id="sm-export" disabled>Export video…</button></p>
        <div id="exportinfo"></div>
        <p class="muted keys">Space: take a Frame · ← →: step · P: play · L: live · O: onion skin · Delete: remove Frame</p>
        <h2>Camera settings</h2><div id="ctls"></div></aside></div>`;
    bindControls(st);
    $("#shoot").onclick = shoot;
    $("#sm-live-btn").onclick = () => { pause(); showLive(); };
    $("#sm-first").onclick = () => { pause(); showFrame(0); };
    $("#sm-last").onclick = () => { pause(); showFrame(frames().length - 1); };
    $("#sm-prev").onclick = () => step(-1);
    $("#sm-next").onclick = () => step(1);
    $("#sm-play").onclick = togglePlay;
    $("#sm-fps").oninput = e => {
      st.fps = +e.target.value;
      localStorage.setItem("sony-remote.sm-fps", st.fps);
      $("#sm-fps-val").textContent = st.fps;
      if (st.playing) { pause(); play(); }
      renderInfo();
    };
    $("#sm-loop").onchange = e => { st.loop = e.target.checked; };
    $("#sm-onion-amt").oninput = e => {
      st.onion = +e.target.value;
      st.onionOn = st.onion > 0;
      localStorage.setItem("sony-remote.sm-onion", st.onion);
      if (st.cur === null) showLive();
    };
    $("#sm-switch").onclick = () => chooseSession(false);
    $("#sm-folder").onclick = () => api("/api/stopmotion/open-folder", {}).catch(e => toast(e.message, true));
    $("#sm-remove").onclick = removeFrame;
    $("#sm-export").onclick = exportVideo;
    $("#strip").addEventListener("wheel", e => {        // the mouse wheel scrolls the filmstrip sideways
      if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) { e.preventDefault(); e.currentTarget.scrollLeft += e.deltaY; }
    }, { passive: false });
    $("#strip").addEventListener("load", () => {          // thumbnails get their width when loaded
      if (st.cur === null) $("#strip").scrollLeft = $("#strip").scrollWidth;
    }, true);
    $("#strip").onclick = e => {
      const cell = e.target.closest("[data-i], [data-live]");
      if (!cell) return;
      pause();
      cell.dataset.live !== undefined ? showLive() : showFrame(+cell.dataset.i);
    };
  }

  // ---- Frames and playback

  const frames = () => st.seq?.frames || [];
  const frameUrl = f => `/api/stopmotion/frame?n=${f.n}&v=${encodeURIComponent(st.seq.name)}`;

  function preload(f) {
    if (st.images.has(f.n)) return;
    const im = new Image();
    im.src = frameUrl(f);
    im.decode().catch(() => {});
    st.images.set(f.n, im);
  }

  function renderStrip() {
    const strip = $("#strip");
    if (!strip) return;
    strip.innerHTML = frames().map((f, i) => `<div class="fr ${i === st.cur ? "on" : ""}" data-i="${i}" title="Frame ${f.n}: ${f.files.map(x => x.name).join(", ")}">
        <img src="${frameUrl(f)}" alt="" loading="lazy"><span>${f.n}</span></div>`).join("")
      + `<div class="fr live-cell ${st.cur === null ? "on" : ""}" data-live><span class="livedot"></span>Live</div>`;
    renderInfo();
  }

  function renderInfo() {
    if (!$("#seqinfo") || !st.seq) return;
    const n = frames().length;
    $("#seqinfo").innerHTML = `<b style="color:var(--text)">${esc(st.seq.name)}</b><br>${plural(n, "Frame")}
      · ${(n / st.fps).toFixed(1)} s at ${st.fps} fps<br><code style="font-size:11px">${esc(tilde(st.seq.folder))}</code>`;
    $("#sm-export").disabled = !n || !!st.seq.export?.running;
  }

  function markStrip() {
    $$("#strip .fr").forEach(el => el.classList.toggle("on", el.dataset.live !== undefined ? st.cur === null : +el.dataset.i === st.cur));
    const on = $("#strip .fr.on");
    if (st.cur === null) $("#strip").scrollLeft = $("#strip").scrollWidth;      // live: keep the newest Frames in view
    else if (on) on.scrollIntoView({ block: "nearest", inline: "nearest" });
    $("#sm-remove").disabled = st.cur === null;
  }

  function showFrame(i) {
    const list = frames();
    if (!list.length) return showLive();
    st.cur = Math.max(0, Math.min(i, list.length - 1));
    const f = list[st.cur];
    $("#sm-frame").src = st.images.get(f.n)?.src || frameUrl(f);
    $("#sm-frame").hidden = false;
    $("#sm-live").hidden = $("#sm-onion").hidden = true;
    $("#sm-reason").hidden = true;
    $("#sm-label").textContent = `Frame ${st.cur + 1} of ${list.length}${st.playing ? ` · ${st.fps} fps` : ""}`;
    markStrip();
  }

  function showLive() {
    st.cur = null;
    const last = frames().at(-1);
    const liveview = st.live?.available;
    if (liveview) {
      const live = $("#sm-live");
      if (!live.getAttribute("src")) attachStream(live, st);
      live.hidden = false;
      $("#sm-frame").hidden = true;
      const onion = $("#sm-onion");
      onion.hidden = !last || !st.onionOn;
      if (last) onion.src = frameUrl(last);
      onion.style.opacity = st.onion / 100;
      $("#sm-reason").hidden = true;
      $("#sm-label").textContent = last ? `Live · onion skin of Frame ${frames().length}` : "Live";
    } else {                                 // USB: no live view, show the last Frame
      $("#sm-live").hidden = $("#sm-onion").hidden = true;
      $("#sm-frame").hidden = !last;
      if (last) $("#sm-frame").src = frameUrl(last);
      $("#sm-reason").hidden = false;
      $("#sm-reason").textContent = st.live ? `${st.live.reason}: frame the shot on the camera's screen${last ? " · showing the last Frame" : ""}` : "Connecting…";
      $("#sm-label").textContent = last ? `Last Frame (${frames().length})` : "";
    }
    $("#sm-onion-ctl").classList.toggle("disabled", !liveview);
    $("#sm-onion-amt").disabled = !liveview;
    markStrip();
  }

  function step(d) {
    pause();
    const n = frames().length;
    if (!n) return;
    if (st.cur === null) { if (d < 0) showFrame(n - 1); return; }
    const i = st.cur + d;
    i >= n ? showLive() : showFrame(Math.max(0, i));
  }

  function play() {
    const n = frames().length;
    if (n < 2) return toast("Take at least two Frames to play them.");
    if (st.cur === null || st.cur >= n - 1) st.cur = -1;
    st.playing = setInterval(() => {
      let i = (st.cur ?? -1) + 1;
      if (i >= frames().length) {
        if (!st.loop) { pause(); return; }
        i = 0;
      }
      showFrame(i);
    }, 1000 / st.fps);
    $("#sm-play").innerHTML = `${icon("pause")}Pause`;
  }

  function pause() {
    if (st.playing) { clearInterval(st.playing); st.playing = null; }
    if ($("#sm-play")) $("#sm-play").innerHTML = `${icon("play")}Play`;
  }

  const togglePlay = () => st.playing ? pause() : play();

  async function shoot() {
    if (st.shooting || !st.seq) return;
    pause();
    st.shooting = true;
    $("#shoot").classList.add("busy");
    $("#shoot").textContent = "…";
    try {
      const f = await api("/api/stopmotion/shoot", {});
      st.seq.frames.push(f);
      preload(f);
      renderStrip();
      showLive();
    } catch (e) { toast(e.message, true); }
    st.shooting = false;
    if ($("#shoot")) { $("#shoot").classList.remove("busy"); $("#shoot").textContent = "Frame"; }
  }

  async function removeFrame() {
    if (st.cur === null) return;
    const f = frames()[st.cur];
    if (!await confirmDlg(`Remove Frame ${f.n}? Its files move to the <code>removed</code> folder of the session, so nothing is lost.`, "Remove Frame")) return;
    try {
      const seq = await api("/api/stopmotion/remove", { n: f.n });
      const at = st.cur;
      st.seq = seq;
      renderStrip();
      frames().length ? showFrame(Math.min(at, frames().length - 1)) : showLive();
    } catch (e) { toast(e.message, true); }
  }

  // ---- Export

  async function exportVideo() {
    pause();
    const n = frames().length;
    const last = JSON.parse(localStorage.getItem("sony-remote.sm-export") || "{}");
    const pending = ask(`<h2 style="margin-top:0">Export video</h2>
      <div class="field"><label for="ex-fps">Frame rate</label>
        <input type="number" id="ex-fps" min="1" max="60" value="${st.fps}" style="width:80px"> frames per second
        <div class="help" id="ex-dur"></div></div>
      <div class="field"><label for="ex-format">Format</label><select id="ex-format">${EXPORT_FORMATS.map(([v, l]) =>
        `<option value="${v}" ${v === (last.format || "mp4") ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      <div class="field"><label for="ex-height">Size</label><select id="ex-height">${[[480, "480p"], [720, "720p"], [1080, "1080p"], [2160, "4K (2160p)"]].map(([v, l]) =>
        `<option value="${v}" ${v === (last.height || 1080) ? "selected" : ""}>${l}</option>`).join("")}</select>
        <div class="help">${st.transport === "wifi" ? "Over Wi‑Fi Frames are Previews, so sizes above 1080p add no detail." : "Made from the full‑size photos."}</div></div>
      <p class="muted">${plural(n, "Frame")}, saved in the session folder.</p>`,
      [{ label: "Cancel", value: "", cls: "ghost" }, { label: "Export", value: "ok" }]);
    const dur = () => { const f = +$("#ex-fps").value; $("#ex-dur").textContent = f >= 1 ? `${(n / f).toFixed(1)} seconds long` : ""; };
    $("#ex-fps").oninput = dur;
    dur();
    $("#ex-format").onchange = e => { if (e.target.value === "gif" && +$("#ex-height").value > 720) $("#ex-height").value = "480"; };
    if (await pending !== "ok") return;
    const req = { fps: parseInt($("#ex-fps").value, 10), format: $("#ex-format").value, height: +$("#ex-height").value };
    localStorage.setItem("sony-remote.sm-export", JSON.stringify({ format: req.format, height: req.height }));
    try { st.seq.export = await api("/api/stopmotion/export", req); renderExport(st.seq.export); renderInfo(); }
    catch (e) { toast(e.message, true); }
  }

  function renderExport(x) {
    const box = $("#exportinfo");
    if (!box) return;
    if (!x) { box.innerHTML = ""; return; }
    const name = x.output.split("/").pop();
    if (x.running) {
      box.innerHTML = `<div class="muted">Exporting ${esc(x.format.toUpperCase())}: Frame ${x.done} of ${x.total}</div>
        <div class="bar"><div class="fill" style="width:${Math.round(100 * x.done / x.total)}%"></div></div>`;
    } else if (x.error) {
      box.innerHTML = `<div class="notice bad">Export failed: ${esc(x.error)}</div>`;
    } else {
      box.innerHTML = `<div class="notice good">Saved <b>${esc(name)}</b> (${fmtBytes(x.size)})</div>`;
    }
  }

  // ---- polling

  async function tick() {
    if (st.stopped) return;
    try {
      const s = await api("/api/remote/state");
      if (!st.stopped && $("#ctls")) {
        renderCameraPanel(s, st);
        const was = st.live?.available;
        st.live = s.liveview;
        if (was !== s.liveview.available && st.cur === null) showLive();
        if (s.liveview.available && st.cur === null) {
          const paused = !s.connected || s.liveview.stalled;
          $("#sm-reason").hidden = !paused;
          if (paused) $("#sm-reason").textContent = s.connected ? "Live view paused: the camera is not sending pictures" : "Camera not answering";
        }
        $("#shoot").disabled = (!s.shutter.available || !st.seq) && !st.shooting;
      }
      if (st.seq?.export?.running) {
        const seq = await api("/api/stopmotion/state");
        st.seq.export = seq.export;
        renderExport(seq.export);
        renderInfo();
      }
    } catch (e) { if ($("#conn")) $("#conn").innerHTML = `<div class="notice bad">${esc(e.message)}</div>`; }
    st.timer = setTimeout(tick, 1000);
  }

  const onKey = e => {
    if (!$("#strip") || $("#dialog").open || e.target.closest("input, select, textarea")) return;
    const k = e.key;
    if (k === " ") shoot();
    else if (k === "ArrowLeft") step(-1);
    else if (k === "ArrowRight") step(1);
    else if (k === "Home") { pause(); showFrame(0); }
    else if (k === "End") { pause(); showFrame(frames().length - 1); }
    else if (k === "p" || k === "P") togglePlay();
    else if (k === "l" || k === "L") { pause(); showLive(); }
    else if (k === "o" || k === "O") { st.onionOn = !st.onionOn; if (st.cur === null) showLive(); }
    else if (k === "Delete" || k === "Backspace") removeFrame();
    else return;
    e.preventDefault();
  };
  document.addEventListener("keydown", onKey);
  open();
  return {
    stop() {
      st.stopped = true;
      pause();
      clearTimeout(st.timer);
      document.removeEventListener("keydown", onKey);
      const live = $("#sm-live");
      if (live) live.src = "";
    },
    onStatus(s) { if (st.waiting && cameraReadyFor("stopmotion", s)) { st.waiting = false; open(); } },
  };
}

// ---------------------------------------------------------------- Settings

function settingsView() {
  view.innerHTML = `<div class="page"><h1>Settings</h1><p class="muted">Loading…</p></div>`;
  Promise.all([api("/api/settings"), api("/api/wifi").catch(e => ({ saved: [], error: e.message })),
               api("/api/apps").catch(() => ({ apps: [], missing: [] }))]).then(([cfg, wifi, apps]) => {
    const folder = (key, label, help) => `<div class="field"><label for="${key}">${label}</label>
      <div class="row"><input type="text" id="${key}" value="${esc(tilde(cfg[key]))}"><button class="ghost" data-pick="${key}">Choose…</button></div>
      <div class="help">${help}</div></div>`;
    const appOptions = kind => apps.apps.filter(a => a.kind === kind).map(a =>
      `<option value="${esc(a.id)}" ${a.id === cfg.folder_app ? "selected" : ""}>${esc(a.name)}${a.terminal ? " · in a terminal" : ""}</option>`).join("");
    const files = appOptions("files"), photos = appOptions("photos");
    const missing = apps.missing.length ? ` Photo apps that open a whole folder, not installed: ${apps.missing.map(m =>
      `<b>${esc(m.name)}</b> (${esc(m.why)})`).join(", ")}. Install one with your package manager
      (${apps.missing.map(m => `<code>${esc(m.package)}</code>`).join(", ")}) and it appears here.` : "";
    const options = wifi.saved.map(n => `<option ${n === cfg.camera_wifi ? "selected" : ""}>${esc(n)}</option>`).join("");
    view.innerHTML = `<div class="page"><h1>Settings</h1>
      ${folder("import_folder", "Import folder", "Imported Shots go to <code>Import folder/YYYY/MM/</code>.")}
      ${folder("stopmotion_folder", "Stop‑motion folder", "Each Stop‑motion session gets its own folder: <code>Stop‑motion folder/session name/0001.JPG</code>, with its Exports.")}
      ${folder("remote_folder", "Remote folder", "Shots taken from the Remote: <code>Remote folder/YYYY/MM/</code> over USB, Previews in <code>previews/YYYY/MM/</code> over Wi‑Fi.")}
      <div class="field"><label for="folder_app">Open the Import folder with</label>
        <select id="folder_app"><option value="">System default (${esc(apps.default || "xdg-open")})</option>
          ${files ? `<optgroup label="File managers">${files}</optgroup>` : ""}
          ${photos ? `<optgroup label="Photo apps">${photos}</optgroup>` : ""}</select>
        <div class="help">Used by the Import folder button and by the “Open Import folder” action of the Import notification.${missing}</div></div>
      <div class="field"><label for="camera_wifi">Camera Wi‑Fi</label>
        <select id="camera_wifi"><option value="">None: I connect by myself</option>${options}</select>
        <div class="help">Saved networks on this PC; camera names (ILCE, DIRECT) first. With one chosen, the app can join it for you and
          return to your network afterwards. ${wifi.error ? esc(wifi.error) : "To add the camera's network, connect to it once from the system network menu."}</div></div>
      <div class="field"><label for="cleanup_months">Cleanup window</label>
        <input type="number" id="cleanup_months" min="1" max="120" value="${cfg.cleanup_months}" style="width:80px"> months after the oldest Shot
        <div class="help">The Cleanup shows the Shots from the oldest one on the Memory card to this many months later.</div></div>
      <p><button id="save">Save</button> <span class="muted">Saved in <code>~/.config/sony-remote/settings.json</code></span></p></div>`;
    $$("[data-pick]").forEach(b => b.onclick = async () => {
      b.disabled = true;
      try { const r = await api("/api/pick-folder", { key: b.dataset.pick }); if (r.path) $(`#${b.dataset.pick}`).value = tilde(r.path); }
      catch (e) { toast(e.message, true); }
      b.disabled = false;
    });
    $("#save").onclick = async () => {
      try {
        await api("/api/settings", {
          import_folder: $("#import_folder").value.trim(), remote_folder: $("#remote_folder").value.trim(),
          stopmotion_folder: $("#stopmotion_folder").value.trim(),
          camera_wifi: $("#camera_wifi").value || null, folder_app: $("#folder_app").value || null, cleanup_months: parseInt($("#cleanup_months").value, 10),
        });
        toast("Settings saved");
      } catch (e) { toast(e.message, true); }
    };
  }).catch(e => { view.innerHTML = `<div class="page"><div class="notice bad">${esc(e.message)}</div></div>`; });
  return {};
}

const VIEWS = { "": homeView, home: homeView, gallery: galleryView, cleanup: cleanupView, remote: remoteView,
                stopmotion: stopmotionView, settings: settingsView };

api("/api/status").then(s => { status = s; }).catch(() => {}).finally(() => { route(); poll(); });
