/* AT tracker admin page. Talks to the local server in tracker/admin.py. */
"use strict";

const LABELS = {
  start_date: "Start date", end_date: "End date", states: "State(s)",
  mm_south: "Mile marker (south end)", mm_north: "Mile marker (north end)",
  miles: "Miles", direction: "Direction", notes: "Notes", video: "Video link",
  instagram: "Instagram album link",
};
const INPUT = {
  start_date: { type: "date" }, end_date: { type: "date" },
  mm_south: { type: "number", step: "0.1", min: "0", max: "2300" },
  mm_north: { type: "number", step: "0.1", min: "0", max: "2300" },
  miles: { type: "number", step: "0.1", min: "0", max: "2300" },
  states: { type: "text", placeholder: "e.g. PA or NC/TN" },
  video: { type: "url", placeholder: "https://…" },
  instagram: { type: "url", placeholder: "https://www.instagram.com/p/…" },
};
const WIDE = new Set(["notes", "video", "instagram"]);

let state = { fields: [], sections: [], source_files: [] };
let filter = "mine";
let editing = null; // section being edited, or "new"

// ------------------------------------------------------------------ helpers
const $ = (id) => document.getElementById(id);

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k !== null && k !== undefined) n.append(k.nodeType ? k : document.createTextNode(k));
  return n;
}

async function api(method, path, body, headers = {}) {
  const opts = { method, headers: { ...headers } };
  if (body instanceof Blob) opts.body = body;
  else if (body !== undefined) { opts.body = JSON.stringify(body); opts.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `${r.status} ${r.statusText}`);
  return data;
}

function notice(msg, isError = false) {
  const n = $("notice");
  n.textContent = msg;
  n.className = "notice" + (isError ? " error" : "");
  n.hidden = false;
}

async function busy(btn, fn) {
  const all = document.querySelectorAll(".actions button, .actions .btn");
  all.forEach((b) => (b.disabled = true));
  try { await fn(); } catch (e) { notice(e.message, true); } finally { all.forEach((b) => (b.disabled = false)); }
}

const fmtNum = (v) => (v === null || v === undefined ? "" : Number(v).toFixed(1));
const fmtDate = (v) => (v ? new Date(v + "T12:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }) : "");
function fmtRange(a, b) {
  if (!a) return "";
  if (!b || a === b) return fmtDate(a);
  const da = new Date(a + "T12:00"), db = new Date(b + "T12:00");
  if (da.getFullYear() === db.getFullYear()) {
    const left = da.toLocaleDateString("en-US", { month: "short", day: "numeric" });
    const right = da.getMonth() === db.getMonth() ? db.getDate() : db.toLocaleDateString("en-US", { month: "short", day: "numeric" });
    return `${left}–${right}, ${db.getFullYear()}`;
  }
  return `${fmtDate(a)} – ${fmtDate(b)}`;
}

// ------------------------------------------------------------------ loading
async function load() {
  state = await api("GET", "/api/sections");
  render();
  const s = await api("GET", "/api/stats");
  $("summary").textContent =
    `${s.sections} sections · ${s.trail_miles_covered.toLocaleString()} trail miles (${s.percent_complete}%) · ` +
    `${s.miles_remaining.toLocaleString()} to go`;
}

function visible() {
  const xs = state.sections;
  if (filter === "mine") return xs.filter((s) => s.included);
  if (filter === "attention") return xs.filter((s) => s.included && s.warnings.length || s.missing_from_source);
  return xs;
}

function render() {
  const xs = state.sections;
  $("c-mine").textContent = xs.filter((s) => s.included).length;
  $("c-attention").textContent = xs.filter((s) => s.included && s.warnings.length || s.missing_from_source).length;
  $("c-all").textContent = xs.length;

  const rows = $("rows");
  rows.replaceChildren();
  const list = visible();
  if (!list.length) {
    rows.append(el("tr", {}, el("td", { colspan: 10, class: "hint", text: "Nothing here." })));
  }
  for (const s of list) {
    const e = s.effective;
    const ov = (f) => (f in s.overrides ? "edited" : null);
    const counts = s.included
      ? el("span", { class: "pill yes", text: s.include === true && !s.rule_included ? "Yes (set by me)" : "Yes" })
      : el("span", { class: "pill no", text: s.include === false ? "No (set by me)" : "No" });
    const source = s.source === "xlsx"
      ? `Spreadsheet row ${s.source_row ?? "?"}`
      : s.source === "manual" ? "Entered by me" : s.source === "tracks" ? "From my tracks" : s.source;
    const tr = el("tr", {
      class: s.included ? null : "excluded", tabindex: "0",
      "aria-label": `Edit section ${fmtRange(e.start_date, e.end_date)}, ${e.states || ""}`,
      onclick: () => openEditor(s),
      onkeydown: (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); openEditor(s); } },
    },
      el("td", {}, counts),
      el("td", { class: "dates" }, el("span", { class: ov("start_date") || ov("end_date") }, fmtRange(e.start_date, e.end_date))),
      el("td", {}, el("span", { class: ov("states") }, e.states || "")),
      el("td", { class: "num" }, el("span", { class: ov("mm_south") }, fmtNum(e.mm_south))),
      el("td", { class: "num" }, el("span", { class: ov("mm_north") }, fmtNum(e.mm_north))),
      el("td", { class: "num" }, el("span", { class: ov("miles") }, fmtNum(e.miles))),
      el("td", {}, el("span", { class: ov("direction") }, e.direction || "")),
      el("td", { class: "notes" }, el("span", { class: ov("notes") }, e.notes || "")),
      el("td", {}, el("span", { class: "pill" + (s.source === "manual" ? " manual-flag" : ""), text: source })),
      el("td", {}, s.warnings.length ? el("span", { class: "warn", title: s.warnings.join("\n"), text: `⚠ ${s.warnings.length}` }) : null),
    );
    rows.append(tr);
  }

  renderFarout();

  const files = $("source-files");
  files.replaceChildren(...(state.source_files.length
    ? state.source_files.map((f) => el("li", {}, `${f.name} — ${(f.size / 1024).toFixed(0)} KB, updated ${f.modified.replace("T", " ")}`))
    : [el("li", { text: "No spreadsheet yet." })]));
}

// ------------------------------------------------------------------- farout
const hrs = (s) => (s ? `${Math.floor(s / 3600)}h ${String(Math.round((s % 3600) / 60)).padStart(2, "0")}m` : "–");
// Pace in minutes per mile, like the public site.
const pace = (mi, s) => {
  if (!s || !mi) return "–";
  const spm = Math.round(s / mi);
  return `${Math.floor(spm / 60)}:${String(spm % 60).padStart(2, "0")}`;
};
const num = (v) => (v === null || v === undefined ? "–" : v.toLocaleString());

function faroutLine(f) {
  return `Tracks: ${f.days} day${f.days === 1 ? "" : "s"}` + (f.watch_days ? ` (${f.watch_days} from Apple Watch)` : "") +
    ` · ${f.distance_mi.toFixed(1)} mi · ${hrs(f.moving_s)} moving · ${pace(f.distance_mi, f.moving_s)} min/mi · ` +
    `${num(f.climb_ft)} ft climb` + (f.mm_min !== null ? ` · trail miles ${f.mm_min}–${f.mm_max}` : "");
}

function renderFarout() {
  const fo = state.farout || { days: [], suggestions: [], files: 0 };
  const matched = fo.days.filter((d) => d.section_id).length;
  const unmatched = fo.days.filter((d) => d.on_trail && !d.section_id).length;
  const watch = fo.days.filter((d) => d.source === "watch").length;
  $("fo-summary").textContent = fo.days.length
    ? `${fo.files} FarOut GPX files · ${watch} Apple Watch days · ${fo.days.length} days · ${matched} matched to a section · ` +
      `${unmatched} on the A.T. but not in any section`
    : "No FarOut tracks yet. Export tracks from FarOut as GPX and upload them here.";

  const sug = $("fo-suggestions");
  sug.replaceChildren();
  if (fo.suggestions.length) {
    sug.append(el("p", { class: "hint", text: "Hikes found in your FarOut tracks that aren't sections yet:" }));
    const list = el("div", { class: "suggestions" });
    for (const s of fo.suggestions) {
      list.append(el("div", { class: "suggestion" },
        el("div", {},
          el("strong", { text: `${fmtRange(s.start_date, s.end_date)} · ${s.states || "?"}` }),
          el("div", { class: "hint", text:
            `Miles ${s.mm_south}–${s.mm_north} (${s.miles} mi) · ${s.days} day${s.days === 1 ? "" : "s"} · ` +
            `${s.direction === "N" ? "northbound" : s.direction === "S" ? "southbound" : "direction unclear"} · ` +
            `${s.tracked_mi} mi tracked` })),
        el("button", { type: "button", class: "primary", text: "Add as section", onclick: () => openEditor(null, s) })));
    }
    sug.append(list);
  }

  const byId = Object.fromEntries(state.sections.map((s) => [s.id, s]));
  $("fo-days").replaceChildren(...fo.days.slice().reverse().map((d) => {
    const sec = d.section_id && byId[d.section_id];
    return el("tr", {},
      el("td", { class: "dates" }, fmtDate(d.date)),
      el("td", {}, d.source === "watch" ? "Watch" : "FarOut"),
      el("td", { class: "num" }, d.distance_mi.toFixed(1)),
      el("td", { class: "num" }, hrs(d.moving_s)),
      el("td", { class: "num" }, pace(d.distance_mi, d.moving_s)),
      el("td", { class: "num" }, num(d.climb_ft)),
      el("td", {}, d.on_trail ? `${d.mm_min}–${d.mm_max}` : d.date_only ? "no GPS (watch summary)" : "not on the A.T."),
      el("td", {}, d.direction || ""),
      el("td", {}, sec ? fmtRange(sec.effective.start_date, sec.effective.end_date) + (d.date_gap ? ` (${d.date_gap} days off)` : "")
        : d.on_trail ? el("span", { class: "warn", text: "No section" }) : ""));
  }));
}

// ------------------------------------------------------------------- editor
function openEditor(s, prefill = null) {
  editing = s || "new";
  const isNew = editing === "new";
  $("ed-title").textContent = isNew ? "Add a section" : "Edit section";
  $("ed-sub").textContent = isNew
    ? prefill ? "Filled in from your FarOut tracks. Check the mile markers against your guidebook, then save."
      : "For a hike that isn't in the spreadsheet."
    : s.source === "xlsx"
      ? `From the spreadsheet (row ${s.source_row ?? "?"}). Your corrections are kept when the spreadsheet is re-imported.`
      : s.source === "tracks"
        ? "Found in your FarOut / Apple Watch tracks (not in the spreadsheet). Your corrections are kept when tracks are re-scanned."
        : "Entered by hand.";
  $("ed-error").hidden = true;

  // include radios
  const inc = isNew ? "auto" : s.include === true ? "yes" : s.include === false ? "no" : "auto";
  document.querySelectorAll('input[name="include"]').forEach((r) => (r.checked = r.value === inc));
  $("ed-auto-label").textContent = isNew || s.source !== "xlsx"
    ? "Automatic (yes)"
    : `Automatic (${s.rule_included ? "yes: notes mention Tim" : "no: notes don't mention Tim"})`;
  $("ed-include-set").hidden = isNew;

  // fields
  const grid = $("ed-fields");
  grid.replaceChildren();
  for (const f of state.fields) {
    const id = `f-${f}`;
    const fromTracks = prefill && { ...prefill, notes: "From FarOut tracks" };
    const value = isNew ? (fromTracks?.[f] ?? "") : s.effective[f] ?? "";
    let input;
    if (f === "direction") {
      input = el("select", { id, name: f },
        el("option", { value: "", text: "Not set" }),
        el("option", { value: "N", text: "Northbound (N)" }),
        el("option", { value: "S", text: "Southbound (S)" }),
        el("option", { value: "N/S", text: "Both (N/S)" }));
      input.value = value;
    } else if (f === "notes") {
      input = el("textarea", { id, name: f });
      input.value = value;
    } else {
      input = el("input", { id, name: f, ...(INPUT[f] || { type: "text" }) });
      input.value = value;
    }
    const wrap = el("div", { class: "field" + (WIDE.has(f) ? " wide" : "") },
      el("label", { for: id, text: LABELS[f] || f }), input);

    if (!isNew && s.source !== "manual" && f in s.overrides) {
      wrap.classList.add("changed");
      const orig = s.imported[f];
      wrap.append(el("div", { class: "src-note" },
        `Spreadsheet: ${orig === null || orig === undefined || orig === "" ? "(blank)" : orig}`,
        el("button", { type: "button", text: "Revert", onclick: () => revert(f) })));
    }
    if (f === "instagram" && !isNew) wrap.append(photoPicker(s));
    grid.append(wrap);
  }

  const foLine = $("ed-farout");
  foLine.hidden = isNew || !s.farout;
  if (!foLine.hidden) foLine.textContent = faroutLine(s.farout);

  const warns = $("ed-warnings");
  warns.replaceChildren(...(isNew ? [] : s.warnings.map((w) => el("li", { text: w }))));
  $("ed-delete").hidden = isNew || s.source !== "manual";
  $("ed-delete").dataset.armed = "";
  $("ed-delete").textContent = "Delete section";
  $("editor").showModal();
  grid.querySelector("input,select,textarea")?.focus();
}

// Album thumbnail preview plus a photo upload (for when Instagram won't share it).
function photoPicker(s) {
  const file = el("input", { type: "file", accept: "image/jpeg,image/png,image/heic", id: "ed-photo-file", class: "visually-hidden" });
  const status = el("span", { class: "hint", id: "ed-photo-status",
    text: s.photo ? "First photo of the album, shown on the site." : s.effective.instagram ? "No photo yet: upload the album's first photo." : "Save an album link, then add its first photo." });
  file.addEventListener("change", async () => {
    const f = file.files[0];
    file.value = "";
    if (!f) return;
    try {
      status.textContent = "Uploading…";
      const updated = await api("POST", `/api/sections/${encodeURIComponent(s.id)}/photo`, f);
      await load();
      openEditor(state.sections.find((x) => x.id === updated.id));
      notice("Photo saved. Rebuild the site to publish it.");
    } catch (e) {
      status.textContent = e.message;
    }
  });
  return el("div", { class: "photo-pick" },
    s.photo ? el("img", { src: `/${s.photo}?t=${Date.now()}`, alt: "", width: "64", height: "64" }) : el("span", { class: "photo-empty" }),
    el("label", { for: "ed-photo-file", class: "btn", text: s.photo ? "Replace photo" : "Upload photo" }),
    file, status);
}

function formValues() {
  const out = {};
  for (const f of state.fields) out[f] = $(`f-${f}`).value;
  return out;
}

async function save(ev) {
  ev.preventDefault();
  try {
    if (editing === "new") {
      await api("POST", "/api/sections", { fields: formValues() });
      notice("Section added. Rebuild the site to publish it.");
    } else {
      const s = editing;
      const vals = formValues();
      const changed = {};
      for (const f of state.fields) {
        const cur = s.effective[f] ?? "";
        if (String(vals[f]) !== String(cur) && !(Number.isFinite(+cur) && cur !== "" && +vals[f] === +cur)) changed[f] = vals[f];
      }
      const choice = document.querySelector('input[name="include"]:checked').value;
      const include = { auto: null, yes: true, no: false }[choice];
      const body = { fields: changed };
      if (include !== s.include) body.include = include;
      if (!Object.keys(changed).length && !("include" in body)) { $("editor").close(); return; }
      const updated = await api("PATCH", `/api/sections/${encodeURIComponent(s.id)}`, body);
      notice("Saved. Rebuild the site to publish the change." +
        (updated.photo_note ? ` Album photo: ${updated.photo_note}.` : updated.photo && "instagram" in changed ? " Album photo added." : ""));
    }
    $("editor").close();
    await load();
  } catch (e) {
    const err = $("ed-error");
    err.textContent = e.message;
    err.hidden = false;
  }
}

async function revert(field) {
  try {
    const updated = await api("PATCH", `/api/sections/${encodeURIComponent(editing.id)}`, { clear: [field] });
    await load();
    openEditor(state.sections.find((s) => s.id === updated.id));
  } catch (e) {
    $("ed-error").textContent = e.message;
    $("ed-error").hidden = false;
  }
}

async function del() {
  const s = editing;
  const btn = $("ed-delete");
  if (btn.dataset.armed !== "1") { // two-step: first click asks, second deletes
    btn.dataset.armed = "1";
    btn.textContent = "Click again to delete";
    return;
  }
  try {
    await api("DELETE", `/api/sections/${encodeURIComponent(s.id)}`);
    $("editor").close();
    notice("Section deleted. Rebuild the site to publish the change.");
    await load();
  } catch (e) {
    $("ed-error").textContent = e.message;
    $("ed-error").hidden = false;
  }
}

// ------------------------------------------------------------ import/build
function describeReport(r) {
  const parts = [`${r.file}: ${r.added.length} new, ${r.updated.length} changed, ${r.missing.length} no longer in the file.`];
  if (r.added.length) parts.push(`New rows: ${r.added.join(", ")} (check "All spreadsheet rows" and mark the ones you hiked).`);
  if (r.updated.length) parts.push(`Changed: ${r.updated.join(", ")}.`);
  if (r.missing.length) parts.push(`Missing: ${r.missing.join(", ")}.`);
  return parts.join("\n");
}

async function upload(file) {
  await busy($("btn-scan"), async () => {
    const r = await api("POST", "/api/upload?kind=xlsx", file, { "X-Filename": encodeURIComponent(file.name) });
    notice(describeReport(r));
    await load();
  });
}

// -------------------------------------------------------------------- wire up
document.querySelectorAll(".tabs button").forEach((b) =>
  b.addEventListener("click", () => {
    filter = b.dataset.filter;
    document.querySelectorAll(".tabs button").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
    render();
  }));
$("btn-add").addEventListener("click", () => openEditor(null));
$("file-gpx").addEventListener("change", (e) => {
  const files = [...e.target.files];
  e.target.value = "";
  if (!files.length) return;
  busy(null, async () => {
    let imported = 0, already = 0;
    for (const f of files) {
      const r = await api("POST", "/api/upload?kind=gpx", f, { "X-Filename": encodeURIComponent(f.name) });
      r.status === "imported" ? imported++ : already++;
    }
    notice(`FarOut: ${imported} track${imported === 1 ? "" : "s"} imported` + (already ? `, ${already} already imported` : "") + ".");
    await load();
  });
});
$("file-xlsx").addEventListener("change", (e) => { const f = e.target.files[0]; e.target.value = ""; if (f) upload(f); });
$("btn-scan").addEventListener("click", (e) => busy(e.currentTarget, async () => {
  const { reports, farout, health } = await api("POST", "/api/scan");
  const parts = reports.map(describeReport);
  if (farout) parts.push(`FarOut: ${farout.files} GPX files, ${farout.added.length} new, ${farout.removed.length} removed` +
    (farout.errors.length ? `\nProblems: ${farout.errors.join("; ")}` : "."));
  if (health) parts.push(`Apple Watch: ${health.workouts} workouts, ${health.added} new, ${health.removed} removed` +
    (health.errors.length ? `\nProblems: ${health.errors.join("; ")}` : "."));
  notice(parts.join("\n\n"));
  await load();
}));
$("btn-build").addEventListener("click", (e) => busy(e.currentTarget, async () => {
  const s = await api("POST", "/api/build");
  notice(`Site data rebuilt: ${s.sections} sections, ${s.trail_miles_covered} trail miles (${s.percent_complete}%). ` +
    "Preview the site, then commit and push site/ to publish.");
}));
$("ed-form").addEventListener("submit", save);
$("ed-cancel").addEventListener("click", () => $("editor").close());
$("ed-delete").addEventListener("click", del);

load().catch((e) => notice(`Couldn't load data: ${e.message}`, true));
