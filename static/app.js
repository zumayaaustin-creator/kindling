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
    $("#meter-budget").textContent = "of $" + t.budget_usd.toFixed(2);
    $("#meter-fill").style.width = Math.min(100, (t.totals.cost_usd / t.budget_usd) * 100) + "%";
    if (!t.key_configured) banner("No Meta Model API key yet. Add MODEL_API_KEY to the .env file and restart (see README).", true);
    const sel = $("#kind-filter");
    if (sel.options.length === 1) KINDS.forEach((k) => sel.append(h("option", { value: k }, cap(k))));
  } catch (e) { banner(e.message, true); }
}
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

// ------------------------------------------------------------ add
let pending = []; // data URLs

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

async function addFiles(files) {
  for (const f of files) {
    if (!f.type.startsWith("image/")) continue;
    if (pending.length >= 6) { banner("Up to 6 photos per memory."); break; }
    pending.push(await resizeImage(f));
  }
  renderThumbs();
}

function renderThumbs() {
  const box = $("#thumbs");
  box.replaceChildren(...pending.map((url, i) =>
    h("figure", {}, h("img", { src: url, alt: "Photo " + (i + 1) }),
      h("button", { type: "button", "aria-label": "Remove photo", onclick: () => { pending.splice(i, 1); renderThumbs(); } }, "×"))));
}

$("#pick").addEventListener("click", () => $("#files").click());
$("#files").addEventListener("change", (e) => { addFiles(e.target.files); e.target.value = ""; });
const drop = $("#drop");
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); addFiles(e.dataTransfer.files); });

$("#add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  const text = form.text.value;
  if (!text.trim() && !pending.length) { banner("Add some words or a photo first."); return; }
  const btn = $("#save");
  btn.disabled = true;
  $("#add-status").replaceChildren(h("span", { class: "spinner" }), " Ember is reading and filing it…");
  banner("");
  try {
    const entry = await api("/api/entries", { method: "POST", body: { text, images: pending, told_by: form.told_by.value } });
    form.text.value = "";
    pending = [];
    renderThumbs();
    $("#add-status").textContent = "Saved.";
    $("#add-result").replaceChildren(h("div", { class: "result" }, h("h3", {}, "Filed in the archive"), entryDetail(entry)));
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

async function loadEntries() {
  const params = new URLSearchParams({ q: $("#search").value, kind: $("#kind-filter").value });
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
    grid.replaceChildren(...list.map(card));
  } catch (e) { banner(e.message, true); }
}

function card(e) {
  return h("article", { class: "card", tabindex: "0", onclick: () => openEntry(e.id),
    onkeydown: (ev) => { if (ev.key === "Enter") openEntry(e.id); } },
    h("span", { class: "kind" }, e.kind + (e.era ? " · " + e.era : "")),
    h("h3", {}, e.title),
    h("p", { class: "snip" }, e.snippet || e.summary),
    h("div", { class: "chips" }, e.people.slice(0, 5).map((p) => h("span", { class: "chip" }, p.name))));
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
      e.places.length && h("span", {}, "Places: " + e.places.join(", ")),
      h("span", { class: "mono" }, "#" + e.id)),
    h("p", {}, e.summary),
    e.people.length && h("div", { class: "chips" }, e.people.map((p) =>
      h("span", { class: "chip person", title: p.role, onclick: () => { $("#entry-dialog").close(); filterPerson(p); } },
        p.name + (p.relation ? " · " + p.relation : "")))),
    e.images.length && h("div", { class: "imgs" }, e.images.map((n) => h("img", { src: "/uploads/" + n, alt: "Attached photo" }))),
    e.original_text && h("div", {}, h("h4", {}, "In their words"), h("div", { class: "body" }, e.original_text)),
    e.transcription && h("div", {}, h("h4", {}, "Transcribed from the photo"), h("div", { class: "body" }, e.transcription)),
    e.follow_up_questions && e.follow_up_questions.length && h("div", { class: "followups" },
      h("b", {}, "Ask " + (e.told_by || "them") + " next"),
      h("ul", {}, e.follow_up_questions.map((q) => h("li", {}, q)))),
    e.tags.length && h("div", { class: "chips" }, e.tags.map((t) => h("span", { class: "chip" }, "#" + t))));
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
  const input = e.target.question;
  const question = input.value.trim();
  if (!question) return;
  const block = h("div", { class: "qa" }, h("div", { class: "q" }, question),
    h("div", { class: "a" }, h("span", { class: "spinner" }), " Ember is looking through the archive…"));
  $("#ask-log").prepend(block);
  input.value = "";
  try {
    const r = await api("/api/ask", { method: "POST", body: { question } });
    block.replaceChildren(h("div", { class: "q" }, question), h("div", { class: "a" }, withCitations(r.answer)),
      r.sources.length && h("div", { class: "chips", style: "margin-top:.6rem" }, "Sources: ",
        r.sources.map((s) => h("span", { class: "chip person", onclick: () => openEntry(s.id) }, "#" + s.id + " " + s.title))),
      h("div", { class: "steps" }, r.steps.map((s) => `${s.auto ? "auto" : "tool"}: ${s.tool}(${JSON.stringify(s.args)}) → ${s.found}`).join("\n")));
  } catch (err) {
    block.replaceChildren(h("div", { class: "q" }, question), h("div", { class: "a dim" }, err.message));
  } finally { refreshStatus(); }
});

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
    $("#trace-summary").replaceChildren(
      stat(usd(t.cost_usd), "spent by the app"),
      stat("$" + summary.remaining_usd.toFixed(2), "left of the app budget"),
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
