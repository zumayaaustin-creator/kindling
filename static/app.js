// Kindling front end. Plain JS, no build step. All text goes in via textContent.
"use strict";

const $ = (sel) => document.querySelector(sel);

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

function banner(msg, isError = false) {
  const b = $("#banner");
  if (!msg) { b.hidden = true; return; }
  b.textContent = msg;
  b.className = "banner" + (isError ? " error" : "");
  b.hidden = false;
}

const usd = (n) => "$" + Number(n || 0).toFixed(4);

// ------------------------------------------------------------ tabs
function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === "tab-" + name));
  if (name === "archive") loadEntries();
  if (name === "people") loadPeople();
  if (name === "trace") loadTrace();
}
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));

// ------------------------------------------------------------ status / meter
let KINDS = [];
async function refreshStatus() {
  try {
    const s = await api("/api/status");
    KINDS = s.kinds;
    const t = s.trace;
    $("#meter-spent").textContent = usd(t.totals.cost_usd);
    const budget = t.budget_usd;
    $("#meter-bar").hidden = !budget;
    $("#meter-budget").textContent = budget ? "of $" + budget.toFixed(2) + " cap" : "";
    if (budget) $("#meter-fill").style.width = Math.min(100, (t.totals.cost_usd / budget) * 100) + "%";
    $("#dryrun").hidden = !t.dry_run;
    if (!t.key_configured && !t.dry_run) banner("No Meta Model API key yet. Add MODEL_API_KEY to the .env file and restart (see README).", true);
    const sel = $("#kind-filter");
    if (sel.options.length === 1) KINDS.forEach((k) => sel.append(h("option", { value: k }, cap(k))));
  } catch (e) { banner(e.message, true); }
}
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

// ------------------------------------------------------------ add
// Ember takes JPEG/PNG/WebP images, MP4 video and WAV/MP3 audio. Anything else
// is converted here in the browser before it is sent.
let pending = [];       // image data URLs
let pendingAudio = [];  // {url, label}
let pendingVideo = [];  // {url, label}
const MAX_IMAGES = 6, MAX_AUDIO = 3, MAX_VIDEO = 2;
const MAX_VIDEO_BYTES = 20 * 1024 * 1024;
const MAX_RECORD_S = 8 * 60;

const readAsDataURL = (blob) => new Promise((resolve, reject) => {
  const r = new FileReader();
  r.onload = () => resolve(r.result);
  r.onerror = () => reject(new Error("Couldn't read the file."));
  r.readAsDataURL(blob);
});

function resizeImage(file, maxSide = 1600) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
      const c = document.createElement("canvas");
      c.width = Math.round(img.width * scale);
      c.height = Math.round(img.height * scale);
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(img.src);
      resolve(c.toDataURL("image/jpeg", 0.85));
    };
    img.onerror = () => reject(new Error("Couldn't read " + file.name));
    img.src = URL.createObjectURL(file);
  });
}

// Decode any audio the browser can play and re-encode it as 16 kHz mono WAV.
async function toWav(arrayBuffer) {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  const ctx = new Ctx();
  let decoded;
  try { decoded = await ctx.decodeAudioData(arrayBuffer); } finally { ctx.close(); }
  const rate = 16000;
  const off = new OfflineAudioContext(1, Math.max(1, Math.ceil(decoded.duration * rate)), rate);
  const src = off.createBufferSource();
  src.buffer = decoded;
  src.connect(off.destination);
  src.start();
  const pcm = (await off.startRendering()).getChannelData(0);
  const buf = new ArrayBuffer(44 + pcm.length * 2);
  const v = new DataView(buf);
  const str = (o, t) => { for (let i = 0; i < t.length; i++) v.setUint8(o + i, t.charCodeAt(i)); };
  str(0, "RIFF"); v.setUint32(4, 36 + pcm.length * 2, true); str(8, "WAVE"); str(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  str(36, "data"); v.setUint32(40, pcm.length * 2, true);
  for (let i = 0; i < pcm.length; i++) {
    const x = Math.max(-1, Math.min(1, pcm[i]));
    v.setInt16(44 + i * 2, x < 0 ? x * 0x8000 : x * 0x7fff, true);
  }
  return { blob: new Blob([buf], { type: "audio/wav" }), seconds: decoded.duration };
}

const fmtTime = (s) => Math.floor(s / 60) + ":" + String(Math.round(s % 60)).padStart(2, "0");

async function addAudioFile(file) {
  if (pendingAudio.length >= MAX_AUDIO) { banner(`Up to ${MAX_AUDIO} recordings per memory.`); return; }
  if ((file.type === "audio/mpeg" || file.type === "audio/wav") && file.size < 15 * 1024 * 1024) {
    pendingAudio.push({ url: await readAsDataURL(file), label: file.name });
    return;
  }
  const { blob, seconds } = await toWav(await file.arrayBuffer());
  pendingAudio.push({ url: await readAsDataURL(blob), label: `${file.name} (${fmtTime(seconds)})` });
}

// Pull a handful of still frames from a video the browser can play.
function videoFrames(file, count) {
  return new Promise((resolve, reject) => {
    const vid = document.createElement("video");
    vid.muted = true; vid.preload = "auto"; vid.src = URL.createObjectURL(file);
    const frames = [];
    vid.onerror = () => reject(new Error("This browser can't open " + file.name));
    vid.onloadedmetadata = async () => {
      const c = document.createElement("canvas");
      const scale = Math.min(1, 1280 / Math.max(vid.videoWidth, vid.videoHeight));
      c.width = Math.round(vid.videoWidth * scale); c.height = Math.round(vid.videoHeight * scale);
      for (let i = 0; i < count; i++) {
        vid.currentTime = (vid.duration * (i + 0.5)) / count;
        await new Promise((r) => (vid.onseeked = r));
        c.getContext("2d").drawImage(vid, 0, 0, c.width, c.height);
        frames.push(c.toDataURL("image/jpeg", 0.8));
      }
      URL.revokeObjectURL(vid.src);
      resolve(frames);
    };
  });
}

async function addVideoFile(file) {
  if (file.type === "video/mp4" && file.size <= MAX_VIDEO_BYTES) {
    if (pendingVideo.length >= MAX_VIDEO) { banner(`Up to ${MAX_VIDEO} videos per memory.`); return; }
    pendingVideo.push({ url: await readAsDataURL(file), label: file.name });
    return;
  }
  // Other formats (e.g. iPhone .mov) or long videos: send still frames plus the soundtrack.
  const room = MAX_IMAGES - pending.length;
  if (room > 0) pending.push(...(await videoFrames(file, Math.min(4, room))));
  try {
    if (pendingAudio.length < MAX_AUDIO) {
      const { blob, seconds } = await toWav(await file.arrayBuffer());
      pendingAudio.push({ url: await readAsDataURL(blob), label: `Sound from ${file.name} (${fmtTime(seconds)})` });
    }
  } catch { /* no readable soundtrack */ }
  banner(`${file.name} is ${file.type === "video/mp4" ? "over 20 MB" : "not an MP4"}, so Ember gets still frames and its sound instead of the video.`);
}

async function addFiles(files) {
  for (const f of files) {
    try {
      if (f.type.startsWith("image/")) {
        if (pending.length >= MAX_IMAGES) { banner(`Up to ${MAX_IMAGES} photos per memory.`); continue; }
        pending.push(await resizeImage(f));
      } else if (f.type.startsWith("audio/")) {
        await addAudioFile(f);
      } else if (f.type.startsWith("video/")) {
        await addVideoFile(f);
      }
    } catch (e) { banner(e.message || "Couldn't add " + f.name, true); }
    renderThumbs();
  }
}

function renderThumbs() {
  $("#thumbs").replaceChildren(...pending.map((url, i) =>
    h("figure", {}, h("img", { src: url, alt: "Photo " + (i + 1) }),
      h("button", { type: "button", "aria-label": "Remove photo", onclick: () => { pending.splice(i, 1); renderThumbs(); } }, "×"))));
  const item = (list, i, el) => h("div", { class: "media-item" }, el, h("span", { class: "label" }, list[i].label),
    h("button", { type: "button", class: "ghost", onclick: () => { list.splice(i, 1); renderThumbs(); } }, "Remove"));
  $("#media-list").replaceChildren(
    ...pendingAudio.map((a, i) => item(pendingAudio, i, h("audio", { controls: true, src: a.url }))),
    ...pendingVideo.map((v, i) => item(pendingVideo, i, h("video", { controls: true, src: v.url, muted: true }))));
}

// Record from the microphone. Works on localhost and https only.
function makeRecorder(onDone, timeEl, onFail) {
  let rec = null, chunks = [], timer = null, started = 0;
  return {
    get active() { return !!rec; },
    async start() {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error("This browser can't record audio.");
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      chunks = [];
      rec = new MediaRecorder(stream);
      rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      rec.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        clearInterval(timer);
        if (timeEl) timeEl.textContent = "";
        rec = null;
        try {
          const { blob, seconds } = await toWav(await new Blob(chunks).arrayBuffer());
          onDone(await readAsDataURL(blob), seconds);
        } catch (e) {
          if (onFail) onFail(e); else banner("Couldn't use that recording: " + e.message, true);
        }
      };
      rec.start();
      started = Date.now();
      timer = setInterval(() => {
        const s = (Date.now() - started) / 1000;
        if (timeEl) timeEl.textContent = "● " + fmtTime(s);
        if (s >= MAX_RECORD_S) rec && rec.stop();
      }, 250);
    },
    stop() { rec && rec.stop(); },
  };
}

const memoryRecorder = makeRecorder((url, seconds) => {
  pendingAudio.push({ url, label: `Voice memory (${fmtTime(seconds)})` });
  renderThumbs();
}, $("#rec-time"));

$("#rec").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  if (memoryRecorder.active) { memoryRecorder.stop(); btn.textContent = "Record a voice memory"; btn.classList.remove("recording"); return; }
  if (pendingAudio.length >= MAX_AUDIO) { banner(`Up to ${MAX_AUDIO} recordings per memory.`); return; }
  try {
    await memoryRecorder.start();
    btn.textContent = "Stop recording"; btn.classList.add("recording"); banner("");
  } catch (err) { banner(err.message || "Microphone not available.", true); }
});

$("#pick").addEventListener("click", () => $("#files").click());
$("#files").addEventListener("change", (e) => { addFiles([...e.target.files]); e.target.value = ""; });
const drop = $("#drop");
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); addFiles([...e.dataTransfer.files]); });

$("#add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  const text = form.elements.text.value;
  if (memoryRecorder.active) { banner("Stop the recording first."); return; }
  if (!text.trim() && !pending.length && !pendingAudio.length && !pendingVideo.length) {
    banner("Add some words, a photo, a recording or a video first."); return;
  }
  const btn = $("#save");
  btn.disabled = true;
  $("#add-status").replaceChildren(h("span", { class: "spinner" }), " Ember is reading, listening and filing it…");
  banner("");
  try {
    const entry = await api("/api/entries", { method: "POST", body: {
      text, told_by: form.elements.told_by.value, images: pending,
      audio: pendingAudio.map((a) => a.url), video: pendingVideo.map((v) => v.url) } });
    const hadSound = pendingAudio.length > 0 || pendingVideo.length > 0;
    form.elements.text.value = "";
    pending = []; pendingAudio = []; pendingVideo = [];
    renderThumbs();
    $("#add-status").textContent = "Saved.";
    $("#add-result").replaceChildren(h("div", { class: "result" }, h("h3", {}, "Filed in the archive"),
      hadSound && !entry.transcription.trim() && h("p", { class: "note" },
        "Ember didn't return the words from the recording. The recording is saved; you can add the words as text in a new memory."),
      entryDetail(entry)));
  } catch (err) {
    $("#add-status").textContent = "";
    banner(err.message, true);
  } finally {
    btn.disabled = false;
    refreshStatus();
  }
});

// ------------------------------------------------------------ entries
let personFilter = null;
let searchTimer;
$("#search").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadEntries, 200); });
$("#kind-filter").addEventListener("change", loadEntries);

let archiveView = "cards";
document.querySelectorAll("#view-switch button").forEach((b) => b.addEventListener("click", () => {
  archiveView = b.dataset.view;
  document.querySelectorAll("#view-switch button").forEach((x) => {
    x.classList.toggle("active", x === b); x.setAttribute("aria-pressed", String(x === b));
  });
  loadEntries();
}));

async function loadEntries() {
  const params = new URLSearchParams({ q: $("#search").value, kind: $("#kind-filter").value });
  // The timeline and the graph show the whole archive, not just the latest 50.
  if (archiveView !== "cards") params.set("limit", "1000");
  if (personFilter) params.set("person", personFilter.id);
  $("#person-filter").replaceChildren(...(personFilter ? [
    "Showing memories about ", h("b", {}, personFilter.name), " · ",
    h("a", { href: "#", onclick: (e) => { e.preventDefault(); personFilter = null; loadEntries(); } }, "show everyone"),
  ] : []));
  try {
    const list = await api("/api/entries?" + params);
    const grid = $("#entries");
    if (!list.length) {
      grid.replaceChildren(h("p", { class: "empty" }, $("#search").value || personFilter
        ? "Nothing matches yet." : "The archive is empty. Add the first memory."));
      return;
    }
    grid.classList.toggle("grid", archiveView === "cards");
    if (archiveView === "timeline") grid.replaceChildren(timeline(list));
    else if (archiveView === "graph") grid.replaceChildren(...connections(list));
    else grid.replaceChildren(...list.map(card));
  } catch (e) { banner(e.message, true); }
}

// ------------------------------------------------------------ timeline
// Memories grouped by decade, oldest first. The era is whatever Ember read
// from the memory ("1970s", "1962", "around 1940-1950"); no era means Undated.
function eraYear(era) {
  const m = String(era || "").match(/\b(1[5-9]\d\d|20\d\d)/);
  return m ? Number(m[1]) : null;
}

function timeline(list) {
  const groups = new Map();
  for (const e of list) {
    const y = eraYear(e.era);
    const key = y == null ? "Undated" : Math.floor(y / 10) * 10 + "s";
    if (!groups.has(key)) groups.set(key, { year: y == null ? Infinity : Math.floor(y / 10) * 10, items: [] });
    groups.get(key).items.push(e);
  }
  const ordered = [...groups.entries()].sort((a, b) => a[1].year - b[1].year);
  return h("div", { class: "timeline" }, ordered.map(([label, g]) => h("section", { class: "era-group" },
    h("h3", { class: "era-label" }, label),
    h("div", { class: "era-items" }, g.items
      .sort((a, b) => (eraYear(a.era) ?? 0) - (eraYear(b.era) ?? 0) || a.id - b.id)
      .map(timelineItem)))));
}

function timelineItem(e) {
  const photo = firstOf(e.images, isPhoto);
  const voice = firstOf(e.images, isAudio);
  return h("article", { class: "tl-item", tabindex: "0", onclick: () => openEntry(e.id),
    onkeydown: (ev) => { if (ev.key === "Enter") openEntry(e.id); } },
    h("span", { class: "tl-dot kind-" + e.kind, "aria-hidden": "true" }),
    photo ? h("img", { class: "tl-thumb", src: "/uploads/" + photo, alt: "", loading: "lazy" }) : null,
    h("div", { class: "tl-text" },
      h("span", { class: "kind" }, e.kind + (e.era ? " · " + e.era : "")),
      h("b", {}, e.title),
      e.people.length > 0 && h("span", { class: "dim" }, e.people.slice(0, 4).map((p) => p.name).join(", "))),
    voice && playButton(voice));
}

// ------------------------------------------------------------ connections
// People on the outer ring, memories on the inner ring, a line for every
// person a memory names. Click a person to light up everything tied to them.
const SVG_NS = "http://www.w3.org/2000/svg";
function svg(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) el.setAttribute(k, v);
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return el;
}

function connections(list) {
  const W = 860, H = 640, cx = W / 2, cy = H / 2;
  const mems = list.slice().sort((a, b) => a.kind.localeCompare(b.kind) || a.id - b.id);
  const rMem = Math.min(190, 70 + mems.length * 6), rPeople = rMem + 110;
  const memPos = new Map();
  mems.forEach((e, i) => {
    const a = (i / mems.length) * 2 * Math.PI - Math.PI / 2;
    memPos.set(e.id, { a, x: cx + rMem * Math.cos(a), y: cy + rMem * Math.sin(a) });
  });
  const people = new Map();
  for (const e of mems) for (const p of e.people) {
    if (!people.has(p.id)) people.set(p.id, { ...p, mems: [] });
    people.get(p.id).mems.push(e.id);
  }
  // Place each person near their memories (circular mean), then space them out evenly.
  const ring = [...people.values()].map((p) => {
    let sx = 0, sy = 0;
    for (const id of p.mems) { sx += Math.cos(memPos.get(id).a); sy += Math.sin(memPos.get(id).a); }
    return { p, a: Math.atan2(sy, sx) };
  }).sort((u, v) => u.a - v.a);
  const offset = ring.length ? ring[0].a : 0;
  ring.forEach((r, i) => {
    const a = ring.length > 1 ? offset + (i / ring.length) * 2 * Math.PI : r.a;
    Object.assign(r.p, { a, x: cx + rPeople * Math.cos(a), y: cy + rPeople * Math.sin(a) });
  });

  const note = h("p", { id: "graph-note", class: "dim graph-note" },
    people.size ? "Pick someone to light up every memory tied to them. Pick a memory to open it."
      : "No people are named in these memories yet.");
  const edges = svg("g", { class: "edges" });
  const nodes = svg("g", { class: "nodes" });
  const edgeEls = [];
  for (const p of people.values()) for (const id of p.mems) {
    const m = memPos.get(id);
    const line = svg("line", { class: "edge", x1: p.x.toFixed(1), y1: p.y.toFixed(1), x2: m.x.toFixed(1), y2: m.y.toFixed(1) });
    line.dataset.person = p.id; line.dataset.memory = id;
    edges.append(line); edgeEls.push(line);
  }
  const memEls = new Map();
  for (const e of mems) {
    const m = memPos.get(e.id);
    const g = svg("g", { class: "node memory kind-" + e.kind, tabindex: "0", role: "button",
      transform: `translate(${m.x.toFixed(1)} ${m.y.toFixed(1)})`, "aria-label": e.title },
      svg("title", {}, e.title + (e.era ? " (" + e.era + ")" : "")),
      svg("circle", { r: 9 }));
    g.addEventListener("click", () => openEntry(e.id));
    g.addEventListener("keydown", (ev) => { if (ev.key === "Enter") openEntry(e.id); });
    nodes.append(g); memEls.set(e.id, g);
  }
  let selected = null;
  const select = (p) => {
    selected = selected === p ? null : p;
    const ids = new Set(selected ? selected.mems : []);
    for (const [id, g] of memEls) {
      g.classList.toggle("lit", !!selected && ids.has(id));
      g.classList.toggle("dimmed", !!selected && !ids.has(id));
    }
    for (const line of edgeEls) {
      const on = !!selected && Number(line.dataset.person) === selected.id;
      line.classList.toggle("lit", on);
      line.classList.toggle("dimmed", !!selected && !on);
    }
    for (const [pid, g] of personEls) {
      g.classList.toggle("lit", !!selected && pid === selected.id);
      g.classList.toggle("dimmed", !!selected && pid !== selected.id);
    }
    note.replaceChildren(...(selected ? [
      h("b", {}, selected.name), ` · ${selected.mems.length} memor${selected.mems.length === 1 ? "y" : "ies"}. `,
      h("a", { href: "#", onclick: (ev) => { ev.preventDefault(); select(selected); } }, "Clear"),
      " · ",
      h("a", { href: "#", onclick: (ev) => { ev.preventDefault(); const p = selected; filterPerson(p); } }, "See them as cards"),
    ] : ["Pick someone to light up every memory tied to them. Pick a memory to open it."]));
  };
  const personEls = new Map();
  for (const p of people.values()) {
    const right = Math.cos(p.a) >= 0;
    const r = Math.min(18, 8 + p.mems.length * 2.5);
    const g = svg("g", { class: "node person", tabindex: "0", role: "button",
      transform: `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})`, "aria-label": p.name },
      svg("circle", { r }),
      svg("text", { x: right ? r + 6 : -(r + 6), y: 4, "text-anchor": right ? "start" : "end" }, p.name),
      p.relation ? svg("text", { class: "rel", x: right ? r + 6 : -(r + 6), y: 18, "text-anchor": right ? "start" : "end" }, p.relation) : null);
    g.addEventListener("click", () => select(p));
    g.addEventListener("keydown", (ev) => { if (ev.key === "Enter") select(p); });
    nodes.append(g); personEls.set(p.id, g);
  }
  const kinds = [...new Set(mems.map((e) => e.kind))];
  const legend = h("div", { class: "legend" }, h("span", { class: "legend-item" }, h("span", { class: "swatch person" }), "person"),
    kinds.map((k) => h("span", { class: "legend-item" }, h("span", { class: "swatch kind-" + k }), k)));
  const chart = svg("svg", { class: "graph", viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": `${people.size} people connected to ${mems.length} memories` }, edges, nodes);
  return [note, h("div", { class: "graph-wrap" }, chart), legend];
}

// Media helpers shared by cards, the detail view and answers.
const isPhoto = (n) => /\.(jpe?g|png|webp)$/.test(n);
const isAudio = (n) => /\.(wav|mp3)$/.test(n);
const isVideo = (n) => /\.mp4$/.test(n);
const firstOf = (names, test) => (names || []).find(test);

// One shared player, so starting a voice stops the one before it.
const player = new Audio();
let playingBtn = null;
player.addEventListener("ended", () => setPlaying(null));
function setPlaying(btn) {
  if (playingBtn) { playingBtn.classList.remove("playing"); playingBtn.setAttribute("aria-label", "Play recording"); }
  playingBtn = btn;
  if (btn) { btn.classList.add("playing"); btn.setAttribute("aria-label", "Pause recording"); }
}
function playButton(name, label = "") {
  const btn = h("button", { type: "button", class: "play", "aria-label": "Play recording", title: "Play the recording" },
    h("span", { class: "play-icon", "aria-hidden": "true" }), label && h("span", {}, label));
  btn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    const src = "/uploads/" + name;
    if (playingBtn === btn && !player.paused) { player.pause(); setPlaying(null); return; }
    if (!player.src.endsWith(src)) player.src = src;
    player.play().then(() => setPlaying(btn)).catch(() => banner("Couldn't play that recording.", true));
  });
  return btn;
}

function cardHeader(e) {
  const photo = firstOf(e.images, isPhoto);
  const video = !photo && firstOf(e.images, isVideo);
  const voice = firstOf(e.images, isAudio);
  if (!photo && !video && !voice) return null;
  return h("div", { class: "card-media" + (photo || video ? "" : " no-visual") },
    photo && h("img", { src: "/uploads/" + photo, alt: "", loading: "lazy" }),
    video && h("video", { src: "/uploads/" + video + "#t=0.5", muted: true, preload: "metadata", playsinline: true }),
    voice && playButton(voice));
}

function card(e) {
  return h("article", { class: "card", tabindex: "0", onclick: () => openEntry(e.id),
    onkeydown: (ev) => { if (ev.key === "Enter") openEntry(e.id); } },
    cardHeader(e),
    h("div", { class: "card-body" },
      h("span", { class: "kind" }, e.kind + (e.era ? " · " + e.era : "")),
      h("h3", {}, e.title),
      h("p", { class: "snip" }, e.snippet || e.summary),
      h("div", { class: "chips" }, e.people.slice(0, 5).map((p) => h("span", { class: "chip" }, p.name)))));
}

async function openEntry(id) {
  try {
    const e = await api("/api/entries/" + id);
    const dlg = $("#entry-dialog");
    $("#entry-detail").replaceChildren(entryDetail(e, true),
      h("div", { class: "row" },
        h("button", { onclick: () => dlg.close() }, "Close"),
        h("button", { class: "danger", onclick: async () => {
          if (!confirm("Delete this memory from the archive?")) return;
          await api("/api/entries/" + id, { method: "DELETE" });
          dlg.close(); loadEntries(); refreshStatus();
        } }, "Delete")));
    if (!dlg.open) dlg.showModal();
  } catch (err) { banner(err.message, true); }
}

function entryDetail(e, inDialog = false) {
  return h("div", { class: "detail" },
    h("span", { class: "kind" }, e.kind),
    h(inDialog ? "h2" : "h3", {}, e.title),
    h("div", { class: "meta" },
      e.era && h("span", {}, "Era: " + e.era),
      e.told_by && h("span", {}, "Shared by " + e.told_by),
      e.places.length > 0 && h("span", {}, "Places: " + e.places.join(", ")),
      h("span", { class: "mono" }, "#" + e.id)),
    h("p", {}, e.summary),
    h("div", { class: "row" },
      h("button", { type: "button", class: "primary play-memory", onclick: () => openPlayer(e.id) },
        h("span", { class: "play-icon", "aria-hidden": "true" }), "Play this memory"),
      inDialog && h("button", { type: "button", class: "ghost record-reading", onclick: () => openPlayer(e.id, true) },
        "Record a reading")),
    e.people.length > 0 && h("div", { class: "chips" }, e.people.map((p) =>
      h("span", { class: "chip person", title: p.role, onclick: () => { $("#entry-dialog").close(); filterPerson(p); } },
        p.name + (p.relation ? " · " + p.relation : "")))),
    artifactLens(e, inDialog),
    e.original_text && h("div", {}, h("h4", {}, "In their words"), h("div", { class: "body" }, e.original_text)),
    e.follow_up_questions && e.follow_up_questions.length > 0 && h("div", { class: "followups" },
      h("b", {}, "Ask " + (e.told_by || "them") + " next"),
      h("ul", {}, e.follow_up_questions.map((q) => h("li", {}, q))),
      h("button", { type: "button", class: "primary campfire-start", onclick: () => openCampfire(e.id) },
        "Continue the story")),
    e.tags.length > 0 && h("div", { class: "chips" }, e.tags.map((t) => h("span", { class: "chip" }, "#" + t))));
}

// Take one recording off a memory (for example to record it again with
// "Lend your voice"). The memory's words stay. Costs nothing.
async function removeRecording(id, name, n) {
  if (!confirm(`Remove recording ${n} from this memory? The recording is deleted; the memory's words stay.`)) return;
  try {
    await api(`/api/entries/${id}/media/${name}`, { method: "DELETE" });
    banner(`Recording ${n} removed. Press "Record a reading" to record a new one.`);
    await openEntry(id);
    loadEntries();
  } catch (err) { banner(err.message, true); }
}

// Artifact Lens: the original photos beside what Ember read from them, so the
// handwriting and the transcription can be compared at a glance.
function artifactLens(e, removable = false) {
  const photos = e.images.filter(isPhoto);
  const voices = e.images.filter(isAudio);
  const videos = e.images.filter(isVideo);
  const text = e.transcription && h("div", { class: "lens-text" },
    h("h4", {}, "Transcribed by Ember"), h("div", { class: "body" }, e.transcription));
  const recordings = (voices.length || videos.length) && h("div", { class: "lens-recordings" },
    voices.map((n, i) => h("div", { class: "media-item" }, playButton(n, "Recording " + (i + 1)),
      h("audio", { controls: true, src: "/uploads/" + n, preload: "none" }),
      removable && h("button", { type: "button", class: "danger remove-recording",
        onclick: () => removeRecording(e.id, n, i + 1) }, "Remove recording"))),
    videos.map((n) => h("video", { controls: true, src: "/uploads/" + n, preload: "metadata" })));
  if (!photos.length) return h("div", {}, recordings, text);
  return h("div", { class: "lens" + (text ? "" : " lens-solo") },
    h("div", { class: "lens-originals" },
      h("h4", {}, photos.length > 1 ? "The originals" : "The original"),
      photos.map((n) => h("a", { href: "/uploads/" + n, target: "_blank", rel: "noopener", title: "Open full size" },
        h("img", { src: "/uploads/" + n, alt: "Original photo" })))),
    text,
    recordings && h("div", { class: "lens-wide" }, recordings));
}

function mediaEl(name) {
  const src = "/uploads/" + name;
  if (/\.(wav|mp3)$/.test(name)) return h("audio", { controls: true, src, preload: "none" });
  if (/\.mp4$/.test(name)) return h("video", { controls: true, src, preload: "metadata" });
  return h("img", { src, alt: "Attached photo" });
}

// ------------------------------------------------------------ living memory player
// Plays a memory as a short reel: the photo drifting slowly (Ken Burns), the
// words fading in a line at a time. If the family recorded a voice, it plays
// underneath. If not, the reel is silent ("documentary" mode) and can add a
// quiet fire crackle made in the browser, or an archivist's computer voice
// that is labelled as such. It never imitates a relative. At the end of a
// silent reel, anyone can lend their own voice by reading the memory aloud.
// None of this calls Ember.
const CAPTION_MS = 3600;
let reel = null;

function reelCaptions(e) {
  const clean = (t) => String(t || "").replace(/\[Dry run\]\s*/g, "").trim();
  let lines = clean(e.transcription).split(/\n+/)
    .map((l) => l.replace(/^(Photo|Recording|Video)\s*\d+:\s*/i, "").trim()).filter(Boolean);
  if (!lines.length) lines = (clean(e.summary) + " " + clean(e.original_text).split(/\n\nQ: /)[0])
    .split(/(?<=[.!?])\s+/).map((l) => l.trim()).filter(Boolean);
  // Long lines are split so each caption reads in a few seconds.
  const out = [];
  for (const l of lines) {
    if (l.length <= 150) { out.push(l); continue; }
    let cur = "";
    for (const w of l.split(/\s+/)) {
      if ((cur + " " + w).trim().length > 140) { out.push(cur.trim()); cur = ""; }
      cur += " " + w;
    }
    if (cur.trim()) out.push(cur.trim());
  }
  return [e.title, ...out.slice(0, 18)];
}

// A quiet hearth crackle, synthesised on the spot: a soft low rumble plus
// random pops. Nothing is downloaded, so there is nothing to license.
function makeCrackle() {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx) return null;
  const ctx = new Ctx();
  const secs = 6, rate = ctx.sampleRate, buf = ctx.createBuffer(1, secs * rate, rate);
  const d = buf.getChannelData(0);
  let brown = 0;
  for (let i = 0; i < d.length; i++) {
    brown = (brown + 0.02 * (Math.random() * 2 - 1)) / 1.02;
    d[i] = brown * 0.6;
  }
  for (let n = 0; n < secs * 9; n++) {
    const at = Math.floor(Math.random() * (d.length - rate * 0.05));
    const len = Math.floor(rate * (0.002 + Math.random() * 0.012));
    const amp = 0.25 + Math.random() * 0.6;
    for (let i = 0; i < len; i++) d[at + i] += amp * (Math.random() * 2 - 1) * Math.exp(-6 * i / len);
  }
  const src = ctx.createBufferSource();
  src.buffer = buf; src.loop = true;
  const lp = ctx.createBiquadFilter(); lp.type = "lowpass"; lp.frequency.value = 2400;
  const gain = ctx.createGain(); gain.gain.value = 0.07;
  src.connect(lp); lp.connect(gain); gain.connect(ctx.destination);
  src.start();
  return { stop() { try { src.stop(); } catch (_) {} ctx.close(); } };
}

async function openPlayer(id, lendNow = false) {
  let e;
  try { e = await api("/api/entries/" + id); } catch (err) { banner(err.message, true); return; }
  stopPlayer();
  closeCampfire(false);
  const voices = e.images.filter(isAudio);
  const videos = e.images.filter(isVideo);
  reel = { entry: e, captions: reelCaptions(e), photos: e.images.filter(isPhoto),
    voice: voices[0] || null, video: videos[0] || null, step: 0, playing: false,
    crackleOn: false, narrateOn: false, crackle: null, timer: null, media: null, recorder: null, cancelled: false, lendNow };
  const dlg = $("#entry-dialog");
  dlg.classList.add("player-mode");
  if (!dlg.open) dlg.showModal();
  if (lendNow) {  // straight to "Lend your voice", e.g. after removing a recording
    reel.step = reel.captions.length;
    renderPlayer();
    return;
  }
  renderPlayer();
  playReel();
}

function stopPlayer() {
  const r = reel;
  if (!r) return;
  r.cancelled = true;
  clearTimeout(r.timer);
  if (r.media) { r.media.pause(); }
  if (r.crackle) r.crackle.stop();
  if (window.speechSynthesis) speechSynthesis.cancel();
  if (r.recorder && r.recorder.active) r.recorder.stop();
  clearInterval(r.tick);
  reel = null;
  $("#entry-dialog").classList.remove("player-mode");
}
$("#entry-dialog").addEventListener("close", () => stopPlayer());

function leavePlayer() {
  const id = reel && reel.entry.id;
  stopPlayer();
  if (id) openEntry(id);
}

function renderPlayer() {
  const r = reel;
  if (!r) return;
  // A family voice is a recording, or a video (which plays with its own sound).
  const hasVoice = !!(r.voice || r.video);
  const stage = h("div", { class: "reel-stage" + (r.photos.length || r.video ? "" : " no-photo") });
  if (r.video && !r.voice) {
    r.media = r.media || h("video", { src: "/uploads/" + r.video, playsinline: true, preload: "auto" });
    stage.append(r.media);
  } else {
    r.photos.forEach((n, i) => stage.append(h("img", { src: "/uploads/" + n, alt: i ? "" : "Photo from this memory",
      class: "kb kb-" + (i % 3),
      style: `animation-duration:${Math.max(18, r.captions.length * CAPTION_MS / 1000)}s;animation-delay:${i * 7}s` })));
    if (!r.photos.length) stage.append(h("div", { class: "reel-ember", "aria-hidden": "true" }));
  }
  const caption = h("p", { class: "reel-caption", "aria-live": "polite" });
  const dots = h("div", { class: "reel-dots", "aria-hidden": "true" },
    r.captions.map((_, i) => h("span", { class: i === r.step ? "on" : i < r.step ? "past" : "" })));
  stage.append(h("div", { class: "reel-shade" }), caption);
  const toggle = (label, key, note) => {
    const input = h("input", { type: "checkbox" });
    input.checked = r[key];
    input.addEventListener("change", () => setReelOption(key, input.checked));
    return h("label", { class: "reel-toggle", title: note }, input, " " + label);
  };
  const box = $("#entry-detail");
  box.replaceChildren(h("div", { class: "reel" },
    h("div", { class: "campfire-top" },
      h("span", { class: "dim" }, (hasVoice ? "Living memory · " : "Documentary · ") + r.entry.title),
      h("span", { class: "dim" }, hasVoice ? "Recorded by the family" : "No voice recorded yet")),
    stage, dots,
    h("div", { class: "reel-controls" },
      h("button", { type: "button", class: "primary", onclick: () => (r.playing ? pauseReel() : playReel()) },
        r.playing ? "Pause" : r.step >= r.captions.length ? "Play again" : "Play"),
      h("button", { type: "button", class: "ghost", onclick: () => { pauseReel(); r.step = 0; if (r.media) r.media.currentTime = 0; playReel(); } }, "Restart"),
      toggle("Fire crackle", "crackleOn", "A quiet fireplace sound made by your browser"),
      !hasVoice && toggle("Archivist reads", "narrateOn", "Your browser's computer voice reads the words. It is not a family member's voice."),
      h("button", { type: "button", class: "ghost", onclick: leavePlayer }, "Back to the memory")),
    r.narrateOn && h("p", { class: "dim reel-note" }, "The archivist is your browser's computer voice reading the archive, not a family member."),
    r.step >= r.captions.length && (!hasVoice || r.lendNow) && lendVoicePanel(hasVoice)));
  r.captionEl = caption;
  r.dotsEl = dots;
  showCaption(false);
}

function showCaption(animate = true) {
  const r = reel;
  if (!r || !r.captionEl) return;
  const text = r.captions[Math.min(r.step, r.captions.length - 1)];
  r.captionEl.classList.toggle("title", r.step === 0);
  if (!animate) { r.captionEl.textContent = text; r.captionEl.classList.add("in"); return; }
  r.captionEl.classList.remove("in");
  setTimeout(() => { if (reel === r) { r.captionEl.textContent = text; r.captionEl.classList.add("in"); } }, 350);
  [...r.dotsEl.children].forEach((d, i) => { d.className = i === r.step ? "on" : i < r.step ? "past" : ""; });
}

function setReelOption(key, on) {
  const r = reel;
  r[key] = on;
  if (key === "crackleOn") {
    if (on && !r.crackle) r.crackle = makeCrackle();
    if (!on && r.crackle) { r.crackle.stop(); r.crackle = null; }
  }
  if (key === "narrateOn") {
    if (!window.speechSynthesis) { r.narrateOn = false; banner("This browser has no built-in voice."); }
    else if (!on) speechSynthesis.cancel();
    else if (r.playing) r.utterance = speak(r.captions[r.step]);
    const note = $(".reel-note");
    if (r.narrateOn && !note) $(".reel-controls").after(h("p", { class: "dim reel-note" },
      "The archivist is your browser's computer voice reading the archive, not a family member."));
    if (!r.narrateOn && note) note.remove();
  }
}

function speak(text) {
  if (!window.speechSynthesis || !text) return null;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.rate = 0.92; u.pitch = 1;
  speechSynthesis.speak(u);
  return u;
}

function playReel() {
  const r = reel;
  if (!r) return;
  if (r.step >= r.captions.length) { r.step = 0; if (r.media) r.media.currentTime = 0; }
  r.playing = true;
  $("#entry-detail .reel").classList.remove("paused");
  if (r.voice && !r.media) r.media = new Audio("/uploads/" + r.voice);
  if (r.media) r.media.play().catch(() => {});
  if (r.crackleOn && !r.crackle) r.crackle = makeCrackle();
  renderPlayerControls();
  advance(true);
}

function pauseReel() {
  const r = reel;
  if (!r) return;
  r.playing = false;
  clearTimeout(r.timer);
  if (r.media) r.media.pause();
  if (window.speechSynthesis) speechSynthesis.cancel();
  const el = $("#entry-detail .reel");
  if (el) el.classList.add("paused");
  renderPlayerControls();
}

function renderPlayerControls() {
  const btn = $("#entry-detail .reel-controls .primary");
  if (btn && reel) btn.textContent = reel.playing ? "Pause" : reel.step >= reel.captions.length ? "Play again" : "Play";
}

function advance(first = false) {
  const r = reel;
  if (!r || !r.playing) return;
  if (!first) r.step++;
  if (r.step >= r.captions.length) {
    // A recording keeps playing to its end; the reel just holds its last line.
    r.playing = false;
    r.step = r.captions.length;
    if (r.crackle && !(r.media && !r.media.paused)) { r.crackle.stop(); r.crackle = null; }
    renderPlayer();
    return;
  }
  showCaption(!first);
  let wait = CAPTION_MS;
  // A recorded voice sets the pace: spread the lines across its length.
  if (r.media && r.media.duration && isFinite(r.media.duration)) wait = Math.max(2500, (r.media.duration * 1000) / r.captions.length);
  if (r.narrateOn) {
    const u = speak(r.captions[r.step]);
    if (u) {
      const started = Date.now();
      r.utterance = u;
      u.onend = () => {
        if (reel !== r || !r.playing || r.utterance !== u) return; // cancelled or replaced
        clearTimeout(r.timer);
        r.timer = setTimeout(advance, Math.max(600, CAPTION_MS - (Date.now() - started)));
      };
      r.timer = setTimeout(advance, 30000); // in case the voice never reports its end
      return;
    }
  }
  r.timer = setTimeout(advance, wait);
}

// "Lend your voice": read the memory aloud and keep the recording with it.
function lendVoicePanel(hasVoice = false) {
  const r = reel;
  const who = h("input", { maxlength: 120, placeholder: "Your name (optional)" });
  const status = h("p", { class: "campfire-note" });
  const timer = h("span", { class: "mono campfire-time" });
  const mic = h("button", { type: "button", class: "ember-mic", "aria-label": "Record yourself reading this memory" },
    h("span", { class: "ember-core", "aria-hidden": "true" }));
  r.recorder = makeRecorder(async (url) => {
    if (!reel || reel !== r) return;
    mic.disabled = true; mic.classList.remove("live"); clearInterval(r.tick); timer.textContent = "";
    status.textContent = "Saving your voice…";
    try {
      const updated = await api(`/api/entries/${r.entry.id}/voice`, { method: "POST", body: { audio: url, read_by: who.value } });
      if (reel !== r) return;
      panel.replaceChildren(h("p", { class: "campfire-q small" }, "Your voice is now part of this memory."),
        h("div", { class: "row center" },
          h("button", { type: "button", class: "primary", onclick: () => openPlayer(updated.id) }, "Play it with your voice")));
      loadEntries();
    } catch (err) { mic.disabled = false; status.textContent = "Your recording wasn't saved: " + err.message; }
  }, null, (err) => { if (reel === r) { mic.classList.remove("live"); clearInterval(r.tick); status.textContent = "Couldn't use that recording: " + err.message; } });
  mic.addEventListener("click", async () => {
    if (r.recorder.active) { r.recorder.stop(); return; }
    if (r.crackle) { r.crackle.stop(); r.crackle = null; }
    if (window.speechSynthesis) speechSynthesis.cancel();
    try {
      await r.recorder.start();
      mic.classList.add("live");
      status.textContent = "Recording. Read the memory aloud, then tap the ember again.";
      const t0 = Date.now();
      r.tick = setInterval(() => { timer.textContent = "● " + fmtTime((Date.now() - t0) / 1000); }, 250);
    } catch (err) { status.textContent = err.message || "Microphone not available."; }
  });
  const panel = h("div", { class: "lend-voice" },
    h("p", { class: "lend-title" }, hasVoice ? "Read this memory aloud to add a new recording to the archive."
      : "No voice recorded for this memory yet. Read it aloud to add your voice to the archive."),
    h("div", { class: "campfire-mic" }, mic, h("span", { class: "campfire-hint" }, "Tap the ember to lend your voice"), timer),
    who, status);
  return panel;
}

// ------------------------------------------------------------ campfire interview
// One follow-up question at a time, answered out loud. The answer is written
// down by Ember and added to the memory; the recording is kept with it.
let campfire = null;

async function openCampfire(id) {
  let e;
  try { e = await api("/api/entries/" + id); } catch (err) { banner(err.message, true); return; }
  const dlg = $("#entry-dialog");
  stopPlayer();
  campfire = { entry: e, index: 0, answered: 0, cancelled: false, recorder: null };
  campfire.recorder = makeRecorder((url) => {
    const c = campfire;
    if (c && !c.cancelled) saveCampfireAnswer({ audio: url });
  }, null, (err) => {
    if (campfire && !campfire.cancelled) renderCampfire("ready", "Couldn't use that recording: " + err.message);
  });
  dlg.classList.add("campfire-mode");
  if (!dlg.open) dlg.showModal();
  renderCampfire();
}

function closeCampfire(backToEntry = true) {
  const c = campfire;
  if (!c) return;
  c.cancelled = true;
  if (c.recorder.active) c.recorder.stop();
  clearInterval(c.tick);
  campfire = null;
  $("#entry-dialog").classList.remove("campfire-mode");
  if (backToEntry) openEntry(c.entry.id);
  if (c.answered) loadEntries();
}
$("#entry-dialog").addEventListener("close", () => closeCampfire(false));

function renderCampfire(state = "ready", note = "") {
  const c = campfire;
  if (!c) return;
  const qs = c.entry.follow_up_questions || [];
  const box = $("#entry-detail");
  if (c.index >= qs.length) {
    box.replaceChildren(h("div", { class: "campfire" },
      h("div", { class: "campfire-glow done", "aria-hidden": "true" }),
      h("p", { class: "campfire-q" }, c.answered ? "That's every question for now. Thank you." : "No questions left for this memory."),
      c.answered && h("p", { class: "dim" }, c.answered === 1 ? "Your answer is kept with the memory." : `All ${c.answered} answers are kept with the memory.`),
      h("div", { class: "row center" }, h("button", { class: "primary", onclick: () => closeCampfire() }, "Back to the memory"))));
    return;
  }
  const q = qs[c.index];
  const busy = state === "saving";
  const recording = state === "recording";
  const mic = h("button", { type: "button", class: "ember-mic" + (recording ? " live" : ""), disabled: busy,
    "aria-label": recording ? "Stop and save the answer" : "Record the answer",
    onclick: async () => {
      if (c.recorder.active) { c.recorder.stop(); renderCampfire("saving", "Ember is writing down the answer…"); return; }
      try { await c.recorder.start(); c.started = Date.now(); renderCampfire("recording"); }
      catch (err) { renderCampfire("ready", err.message || "Microphone not available. You can type the answer instead."); }
    } }, h("span", { class: "ember-core", "aria-hidden": "true" }));
  const timer = h("span", { class: "mono campfire-time" }, recording ? "● 0:00" : "");
  clearInterval(c.tick);
  if (recording) c.tick = setInterval(() => { timer.textContent = "● " + fmtTime((Date.now() - c.started) / 1000); }, 250);
  const typed = h("textarea", { rows: 3, placeholder: "Or type the answer here…", disabled: busy });
  box.replaceChildren(h("div", { class: "campfire" },
    h("div", { class: "campfire-top" },
      h("span", { class: "dim" }, "Campfire · " + c.entry.title),
      h("span", { class: "dim mono" }, `${c.index + 1} of ${qs.length}`)),
    h("p", { class: "campfire-q" }, q),
    h("div", { class: "campfire-mic" }, mic,
      h("span", { class: "campfire-hint" }, busy ? note : recording ? "Tap the ember when you're done" : "Tap the ember and answer out loud"),
      timer),
    !recording && !busy && note && h("p", { class: "campfire-note" }, note),
    !recording && h("details", { class: "campfire-type" }, h("summary", {}, "Rather type it?"), typed,
      h("div", { class: "row" }, h("button", { type: "button", disabled: busy, onclick: () => {
        if (typed.value.trim()) saveCampfireAnswer({ text: typed.value.trim() });
      } }, "Save answer"))),
    h("div", { class: "row center" },
      h("button", { type: "button", class: "ghost", disabled: busy || recording, onclick: () => { c.index++; renderCampfire(); } }, "Skip this question"),
      h("button", { type: "button", class: "ghost", disabled: busy, onclick: () => closeCampfire() }, "Back to the memory"))));
  if (busy) mic.append(h("span", { class: "spinner" }));
}

async function saveCampfireAnswer(answer) {
  const c = campfire;
  const qs = c.entry.follow_up_questions;
  const question = qs[c.index];
  renderCampfire("saving", answer.audio ? "Ember is writing down the answer…" : "Saving…");
  try {
    const updated = await api(`/api/entries/${c.entry.id}/answer`, { method: "POST", body: { question, ...answer } });
    if (campfire !== c) return;
    c.answered++;
    // The server retires the answered question; skipped ones stay behind us.
    c.entry = { ...updated, follow_up_questions: qs.filter((_, i) => i !== c.index) };
    const said = updated.original_text.split("\n").filter((l) => l.startsWith("A: ")).pop() || "";
    renderCampfire("ready", "Kept with the memory: " + said.slice(3, 160) + (said.length > 163 ? "…" : ""));
  } catch (err) {
    if (campfire === c) renderCampfire("ready", "That answer wasn't saved: " + err.message);
  } finally { refreshStatus(); }
}

// ------------------------------------------------------------ people
function filterPerson(p) { personFilter = p; showTab("archive"); }

async function loadPeople() {
  try {
    const people = await api("/api/people");
    const box = $("#people");
    if (!people.length) { box.replaceChildren(h("p", { class: "empty" }, "No one yet. People appear as memories mention them.")); return; }
    box.replaceChildren(...people.map((p) => h("button", { class: "person-card", onclick: () => filterPerson(p) },
      h("b", {}, p.name), h("span", { class: "dim" }, (p.relation || "family") + " · " + p.entries + " memor" + (p.entries === 1 ? "y" : "ies")))));
  } catch (e) { banner(e.message, true); }
}

// ------------------------------------------------------------ ask
$("#ask-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = e.target.elements.question;
  const question = input.value.trim();
  if (!question) return;
  const block = h("div", { class: "qa" }, h("div", { class: "q" }, question),
    h("div", { class: "a" }, h("span", { class: "spinner" }), " Ember is looking through the archive…"));
  $("#ask-log").prepend(block);
  input.value = "";
  try {
    const r = await api("/api/ask", { method: "POST", body: { question } });
    block.replaceChildren(h("div", { class: "q" }, question), h("div", { class: "a" }, withCitations(r.answer)),
      r.sources.length > 0 && h("div", { class: "evidence" },
        h("span", { class: "evidence-label" }, "From the family's own records"),
        h("div", { class: "evidence-row" }, r.sources.map(evidenceChip))),
      h("div", { class: "steps" }, r.steps.map((s) => `${s.auto ? "auto" : "tool"}: ${s.tool}(${JSON.stringify(s.args)}) → ${s.found}`).join("\n")));
  } catch (err) {
    block.replaceChildren(h("div", { class: "q" }, question), h("div", { class: "a dim" }, err.message));
  } finally { refreshStatus(); }
});

const askRecorder = makeRecorder(async (url) => {
  const input = $("#ask-form").elements.question;
  const mic = $("#ask-mic");
  mic.disabled = true;
  input.value = "";
  input.placeholder = "Ember is listening to your question…";
  try {
    const { text } = await api("/api/transcribe", { method: "POST", body: { audio: url } });
    input.value = text;
    input.focus();
    if (!text) banner("Ember didn't catch a question. Try again or type it.");
  } catch (err) { banner(err.message, true); }
  finally {
    mic.disabled = false;
    input.placeholder = "How did Grandma make her tamales?";
    refreshStatus();
  }
}, null);

$("#ask-mic").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  if (askRecorder.active) { askRecorder.stop(); btn.textContent = "Speak"; btn.classList.remove("recording"); return; }
  try { await askRecorder.start(); btn.textContent = "Stop"; btn.classList.add("recording"); banner(""); }
  catch (err) { banner(err.message || "Microphone not available.", true); }
});

// Evidence chip: the cited memory's photo or voice, right under the answer.
function evidenceChip(s) {
  const photo = firstOf(s.images, isPhoto);
  const voice = firstOf(s.images, isAudio);
  return h("div", { class: "evidence-chip", tabindex: "0", title: "Open #" + s.id,
    onclick: () => openEntry(s.id), onkeydown: (ev) => { if (ev.key === "Enter") openEntry(s.id); } },
    photo ? h("img", { src: "/uploads/" + photo, alt: "" }) : h("span", { class: "evidence-icon", "aria-hidden": "true" }, "#" + s.id),
    h("span", { class: "evidence-text" },
      h("b", {}, s.title),
      h("span", { class: "dim" }, s.kind + (s.era ? " · " + s.era : "") + " · #" + s.id)),
    voice && playButton(voice));
}

function withCitations(text) {
  const frag = document.createDocumentFragment();
  text.split(/(\[#\d+\])/g).forEach((part) => {
    const m = part.match(/^\[#(\d+)\]$/);
    frag.append(m ? h("span", { class: "cite", onclick: () => openEntry(Number(m[1])) }, part) : part);
  });
  return frag;
}

// ------------------------------------------------------------ trace
async function loadTrace() {
  try {
    const { summary, calls } = await api("/api/trace");
    const t = summary.totals;
    $("#trace-note").hidden = !summary.dry_run;
    $("#trace-summary").replaceChildren(
      stat(usd(t.cost_usd), "spent by the app"),
      summary.budget_usd && stat("$" + summary.remaining_usd.toFixed(2), "left under your cap"),
      stat(t.calls, "Ember calls"),
      stat(t.prompt_tokens.toLocaleString(), "input tokens"),
      stat(t.completion_tokens.toLocaleString(), "output tokens"),
      stat(t.reasoning_tokens.toLocaleString(), "reasoning tokens"),
      ...Object.entries(summary.by_purpose).map(([k, v]) => stat(usd(v.cost_usd), `${k} · ${v.calls} calls`)));
    $("#trace-rows").replaceChildren(...calls.slice().reverse().map((c) => {
      const u = c.usage || {};
      return h("tr", { class: c.error ? "err" : "" },
        h("td", { class: "mono" }, (c.ts || "").replace("T", " ").replace("Z", "")),
        h("td", {}, c.error ? c.purpose + " (error)" : c.purpose),
        h("td", {}, c.reasoning_effort || ""),
        h("td", { class: "num" }, u.prompt_tokens ?? "–"),
        h("td", { class: "num" }, u.completion_tokens ?? "–"),
        h("td", { class: "num" }, (u.completion_tokens_details || {}).reasoning_tokens ?? "–"),
        h("td", { class: "num" }, usd(c.cost_usd)),
        h("td", { class: "num" }, c.latency_s ?? "–"));
    }));
  } catch (e) { banner(e.message, true); }
}
const stat = (big, small) => h("div", { class: "stat" }, h("b", {}, big), h("span", {}, small));

refreshStatus();
