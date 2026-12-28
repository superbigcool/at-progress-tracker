/* AT progress page: reads data/stats.json, data/trail.json, data/state_runs.json. */
(async function () {
  const [stats, trail, runs] = await Promise.all(
    ["data/stats.json", "data/trail.json", "data/state_runs.json"].map((u) =>
      fetch(u).then((r) => {
        if (!r.ok) throw new Error(`${u}: ${r.status}`);
        return r.json();
      })
    )
  );

  const fmt = (n, d = 1) => n.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  const fmt0 = (n) => Math.round(n).toLocaleString("en-US");
  // Pace as minutes per mile ("25:32") from miles per hour.
  const pace = (mph) => {
    if (!mph) return null;
    const s = Math.round(3600 / mph);
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  };
  const css = (name) => getComputedStyle(document.querySelector(".viz-root")).getPropertyValue(name).trim();
  const $ = (id) => document.getElementById(id);

  // ---------------------------------------------------------------- figures
  // Trail miles covered (from mile markers) so hero + left = trail length and
  // the state table adds up; logged miles can differ slightly per guidebook.
  $("hero-miles").textContent = fmt(stats.trail_miles_covered);
  $("hero-pct").textContent = `${fmt(stats.percent_complete)}%`;
  $("hero-length").textContent = fmt(stats.trail_length);
  $("overall-fill").style.width = `${stats.percent_complete}%`;
  $("overall-meter").setAttribute("aria-label",
    `${fmt(stats.percent_complete)}% of the trail hiked: ${fmt(stats.trail_miles_covered)} of ${fmt(stats.trail_length)} miles`);
  $("t-left").textContent = fmt(stats.miles_remaining);
  $("t-sections").textContent = fmt0(stats.sections);
  $("t-days").textContent = fmt0(stats.trail_days);
  $("t-pace").textContent = fmt(stats.avg_miles_per_day);
  $("t-avgsec").textContent = fmt(stats.avg_section_miles);
  $("t-longest").textContent = fmt(stats.longest_section_miles);

  const tr = stats.tracked;
  if (tr && tr.tracked_days) {
    $("tracked").hidden = false;
    $("tr-days").textContent = fmt0(tr.tracked_days);
    $("tr-mph").textContent = pace(tr.avg_moving_mph);
    $("tr-hours").textContent = fmt0(tr.moving_hours);
    $("tr-mpd").textContent = fmt(tr.avg_miles_per_tracked_day);
    $("tr-longest").textContent = fmt(tr.longest_day_mi);
    $("tr-climb").textContent = fmt0(tr.total_climb_ft);
    $("tr-cpd").textContent = fmt0(tr.avg_climb_per_day_ft);
  }

  // ---------------------------------------------------------------- tooltip
  const tip = $("tooltip");
  function showTip(html, x, y) {
    tip.innerHTML = html;
    tip.hidden = false;
    const pad = 14;
    const r = tip.getBoundingClientRect();
    let left = x + pad, top = y + pad;
    if (left + r.width > window.innerWidth - 8) left = x - r.width - pad;
    if (top + r.height > window.innerHeight - 8) top = y - r.height - pad;
    tip.style.left = `${Math.max(8, left)}px`;
    tip.style.top = `${Math.max(8, top)}px`;
  }
  const hideTip = () => { tip.hidden = true; };

  // -------------------------------------------------------------------- map
  const coords = trail.coords; // [lon, lat, mile]

  // Points of the line between two mile markers, with interpolated ends.
  function slice(a, b) {
    const out = [];
    for (let i = 0; i < coords.length; i++) {
      const [x, y, m] = coords[i];
      if (m < a) continue;
      if (out.length === 0 && i > 0) out.push(interp(coords[i - 1], coords[i], a));
      if (m > b) { out.push(interp(coords[i - 1], coords[i], b)); break; }
      out.push([y, x]);
    }
    return out;
  }
  function interp(p, q, mile) {
    const t = q[2] === p[2] ? 0 : (mile - p[2]) / (q[2] - p[2]);
    return [p[1] + t * (q[1] - p[1]), p[0] + t * (q[0] - p[0])];
  }

  const map = L.map("map", { zoomSnap: 0.25, scrollWheelZoom: false, attributionControl: true });
  const dark = window.matchMedia("(prefers-color-scheme: dark)");
  // Esri gray canvas: no API key, light and dark variants, plus a labels layer.
  const esri = (name) => `https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/${name}/MapServer/tile/{z}/{y}/{x}`;
  const tileUrl = () => esri(dark.matches ? "World_Dark_Gray_Base" : "World_Light_Gray_Base");
  const labelUrl = () => esri(dark.matches ? "World_Dark_Gray_Reference" : "World_Light_Gray_Reference");
  const tiles = L.tileLayer(tileUrl(), {
    maxZoom: 16,
    attribution: "&copy; Esri, HERE, Garmin, OpenStreetMap contributors",
  }).addTo(map);
  map.createPane("labels").style.zIndex = 350; // above base tiles, below the trail lines
  map.getPane("labels").style.pointerEvents = "none";
  const labels = L.tileLayer(labelUrl(), { maxZoom: 16, pane: "labels" }).addTo(map);

  const full = coords.map(([x, y]) => [y, x]);
  const todoLine = L.polyline(full, { color: css("--todo"), weight: 2, opacity: 0.9, interactive: false }).addTo(map);

  const doneLayers = stats.completed_ranges.map(([a, b]) => {
    const latlngs = slice(a, b);
    // Wide invisible line under the visible one: a hover target bigger than the mark.
    const hit = L.polyline(latlngs, { color: "#000", opacity: 0, weight: 18 }).addTo(map);
    const line = L.polyline(latlngs, { color: css("--done"), weight: 5, opacity: 1, lineCap: "round", interactive: false }).addTo(map);
    const states = statesBetween(a, b);
    const html = `<strong>${fmt(b - a)} miles hiked</strong><br>` +
      `<span class="muted">Mile ${fmt(a)} to ${fmt(b)}</span><br>` +
      `<span class="muted">${states.join(", ")}</span>`;
    hit.on("mousemove", (e) => { line.setStyle({ weight: 7 }); showTip(html, e.originalEvent.clientX, e.originalEvent.clientY); });
    hit.on("mouseout", () => { line.setStyle({ weight: 5 }); hideTip(); });
    hit.on("click", (e) => {
      map.fitBounds(line.getBounds(), { padding: [30, 30] });
      showTip(html, e.originalEvent.clientX, e.originalEvent.clientY); // touch screens have no hover
    });
    return { a, b, line };
  });

  function statesBetween(a, b) {
    const names = Object.fromEntries(stats.states.map((s) => [s.state, s.name]));
    const seen = [];
    for (const r of runs) {
      if (r.to <= a || r.from >= b) continue;
      for (const s of r.state.split("/")) if (!seen.includes(s)) seen.push(s);
    }
    return seen.map((s) => names[s] || s);
  }

  // Endpoints
  const endLabel = (latlng, text, dir) =>
    L.circleMarker(latlng, { radius: 4, weight: 2, color: css("--surface-1"), fillColor: css("--text-primary"), fillOpacity: 1 })
      .bindTooltip(text, { permanent: true, direction: dir, className: "map-label", offset: dir === "right" ? [6, 0] : [-6, 0] })
      .addTo(map);
  endLabel(full[0], "Springer Mountain, GA", "right");
  endLabel(full[full.length - 1], "Katahdin, ME", "left");

  const trailBounds = todoLine.getBounds();
  map.fitBounds(trailBounds, { padding: [20, 20] });

  // Reset-view control
  const Reset = L.Control.extend({
    options: { position: "topleft" },
    onAdd() {
      const b = L.DomUtil.create("button", "leaflet-bar");
      b.type = "button";
      b.title = "Show the whole trail";
      b.setAttribute("aria-label", "Show the whole trail");
      b.textContent = "⤢";
      Object.assign(b.style, { width: "34px", height: "34px", cursor: "pointer", font: "18px system-ui", background: "var(--surface-1)", color: "var(--text-primary)" });
      L.DomEvent.on(b, "click", (e) => { L.DomEvent.stop(e); clearStateSelection(); map.fitBounds(trailBounds, { padding: [20, 20] }); });
      return b;
    },
  });
  map.addControl(new Reset());

  $("stretch-note").textContent =
    `${doneLayers.length} continuous stretches hiked. Hover over or tap a blue stretch for details; click it to zoom in.`;
  map.on("movestart", hideTip);
  window.addEventListener("scroll", hideTip, { passive: true });

  // Re-color on theme change
  dark.addEventListener("change", () => {
    tiles.setUrl(tileUrl());
    labels.setUrl(labelUrl());
    todoLine.setStyle({ color: css("--todo") });
    doneLayers.forEach((d) => d.line.setStyle({ color: css("--done") }));
  });

  // -------------------------------------------------------------- state bars
  const maxMiles = Math.max(...stats.states.map((s) => s.miles));
  const bars = $("state-bars");
  let highlight = null;

  function clearStateSelection() {
    if (highlight) { map.removeLayer(highlight); highlight = null; }
    bars.querySelectorAll("[aria-pressed]").forEach((b) => b.setAttribute("aria-pressed", "false"));
  }

  stats.states.forEach((s) => {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "state-row";
    btn.setAttribute("aria-pressed", "false");
    btn.setAttribute("aria-label",
      `${s.name}: ${fmt(s.done)} of ${fmt(s.miles)} miles hiked, ${fmt(s.left)} left. Show on map.`);
    const complete = s.left <= 0.05;
    btn.innerHTML =
      `<span class="state-name">${s.name}</span>` +
      `<span class="state-track">` +
        `<span class="state-bar" style="width:${(100 * s.miles) / maxMiles}%"></span>` +
        (s.done > 0 ? `<span class="state-bar state-bar-done" style="width:${(100 * s.done) / maxMiles}%"></span>` : "") +
      `</span>` +
      `<span class="state-val${complete ? " complete" : ""}">${complete ? "✓ 100%" : `${fmt0(s.percent)}%`}</span>`;

    const html = `<strong>${s.name}</strong><br>${fmt(s.done)} of ${fmt(s.miles)} mi hiked<br>` +
      `<span class="muted">${fmt(s.left)} mi left` +
      (s.shared_border_miles ? ` · ${fmt(s.shared_border_miles)} mi on a state line` : "") + `</span>`;
    btn.addEventListener("mousemove", (e) => showTip(html, e.clientX, e.clientY));
    btn.addEventListener("mouseleave", hideTip);
    btn.addEventListener("click", () => {
      const wasOn = btn.getAttribute("aria-pressed") === "true";
      clearStateSelection();
      if (wasOn) { map.fitBounds(trailBounds, { padding: [20, 20] }); return; }
      btn.setAttribute("aria-pressed", "true");
      const parts = runs.filter((r) => r.state.split("/").includes(s.state)).map((r) => slice(r.from, r.to));
      highlight = L.polyline(parts, { color: css("--text-primary"), weight: 9, opacity: 0.18, interactive: false }).addTo(map);
      highlight.bringToBack();
      map.fitBounds(highlight.getBounds(), { padding: [30, 30] });
      document.getElementById("map").scrollIntoView({ behavior: "smooth", block: "center" });
    });
    li.appendChild(btn);
    bars.appendChild(li);
  });

  // ------------------------------------------------------------- table view
  $("state-table").innerHTML = stats.states.map((s) =>
    `<tr><td>${s.name}</td><td>${fmt(s.miles)}</td><td>${fmt(s.done)}</td><td>${fmt(s.left)}</td><td>${fmt(s.percent)}%</td></tr>`
  ).join("") +
    `<tr><td><strong>Whole trail</strong></td><td>${fmt(stats.trail_length)}</td><td>${fmt(stats.trail_miles_covered)}</td>` +
    `<td>${fmt(stats.miles_remaining)}</td><td>${fmt(stats.percent_complete)}%</td></tr>`;
  $("toggle-table").addEventListener("click", (e) => {
    const wrap = $("state-table-wrap");
    wrap.hidden = !wrap.hidden;
    e.currentTarget.setAttribute("aria-expanded", String(!wrap.hidden));
    e.currentTarget.textContent = wrap.hidden ? "Show table" : "Hide table";
  });

  // ------------------------------------------------- optional data files
  const optional = (u) => fetch(u).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  const [sections, profile] = await Promise.all([optional("data/sections.json"), optional("data/profile.json")]);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmtDate = (d) => new Date(d + "T12:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  function fmtRange(a, b) {
    if (!b || a === b) return fmtDate(a);
    const da = new Date(a + "T12:00"), db = new Date(b + "T12:00");
    if (da.getFullYear() !== db.getFullYear()) return `${fmtDate(a)} – ${fmtDate(b)}`;
    const left = da.toLocaleDateString("en-US", { month: "short", day: "numeric" });
    const right = da.getMonth() === db.getMonth() ? db.getDate() : db.toLocaleDateString("en-US", { month: "short", day: "numeric" });
    return `${left}–${right}, ${db.getFullYear()}`;
  }
  const hm = (s) => (s ? `${Math.floor(s / 3600)}:${String(Math.round((s % 3600) / 60)).padStart(2, "0")}` : "–");

  // Coordinates of a mile marker on the web line (coords are sorted by mile).
  function atMile(m) {
    let lo = 0, hi = coords.length - 1;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (coords[mid][2] < m) lo = mid + 1; else hi = mid; }
    return lo === 0 ? [coords[0][1], coords[0][0]] : interp(coords[lo - 1], coords[lo], m);
  }
  const stateAt = (m) => {
    const r = runs.find((x) => m >= x.from && m <= x.to);
    if (!r) return "";
    const names = Object.fromEntries(stats.states.map((s) => [s.state, s.name]));
    return r.state.split("/").map((s) => names[s] || s).join(" / ");
  };
  // Which hiked section and day covers a mile marker.
  function hikedAt(m) {
    if (!sections) return null;
    for (const s of sections) {
      const lo = Math.min(s.start_mile, s.end_mile), hi = Math.max(s.start_mile, s.end_mile);
      if (m < lo || m > hi) continue;
      const day = s.days.find((d) => !d.zero_day && m >= Math.min(d.start_mile, d.end_mile) - 0.05 && m <= Math.max(d.start_mile, d.end_mile) + 0.05);
      return { s, day };
    }
    return null;
  }

  // ------------------------------------------------------ elevation profile
  if (profile && profile.points && profile.points.length > 10) {
    $("profile-card").hidden = false;
    const pts = profile.points;
    const host = $("profile");
    const marker = L.circleMarker([0, 0], { radius: 6, weight: 2, color: css("--surface-1"), fillColor: css("--text-primary"), fillOpacity: 1, interactive: false });
    let geom = null;

    function drawProfile() {
      const W = host.clientWidth, H = host.clientHeight;
      const m = { l: 46, r: 8, t: 22, b: 24 };
      const maxFt = Math.ceil(Math.max(...pts.map((p) => p[1])) / 1000) * 1000;
      const x = (mi) => m.l + (mi / stats.trail_length) * (W - m.l - m.r);
      const y = (ft) => m.t + (1 - ft / maxFt) * (H - m.t - m.b);
      const line = (arr) => arr.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
      const area = (arr) => `${line(arr)}L${x(arr[arr.length - 1][0]).toFixed(1)},${y(0)}L${x(arr[0][0]).toFixed(1)},${y(0)}Z`;

      let svg = `<svg viewBox="0 0 ${W} ${H}" aria-hidden="true">`;
      // gridlines + y labels
      svg += `<g class="grid">`;
      const stepFt = maxFt > 4000 ? 2000 : 1000;
      for (let ft = 0; ft <= maxFt; ft += stepFt) svg += `<line x1="${m.l}" x2="${W - m.r}" y1="${y(ft)}" y2="${y(ft)}"/>`;
      svg += `</g><g class="axis">`;
      for (let ft = 0; ft <= maxFt; ft += stepFt) svg += `<text x="${m.l - 6}" y="${y(ft) + 4}" text-anchor="end">${ft.toLocaleString()}</text>`;
      svg += `<text x="${m.l - 6}" y="${m.t - 8}" text-anchor="end">ft</text>`;
      const stepMi = W < 600 ? 500 : 250;
      for (let mi = 0; mi <= stats.trail_length; mi += stepMi) svg += `<text x="${x(mi)}" y="${H - 6}" text-anchor="middle">${mi.toLocaleString()}</text>`;
      svg += `</g>`;
      // State bands along the top. The trail weaves along some state lines, so
      // short blips (< 20 mi) fold into their neighbor; a long shared stretch
      // like the Smokies keeps a combined "NC/TN" label.
      svg += `<g class="states">`;
      const blocks = [];
      runs.forEach((r, i) => {
        const last = blocks[blocks.length - 1];
        const border = (q) => !!q && q.state.includes("/");
        const short = r.to - r.from < 20;
        const blip = short && (border(r) || border(runs[i - 1]) || border(runs[i + 1]));
        if (last && (blip || last.state === r.state)) { last.to = r.to; return; }
        blocks.push({ state: r.state, from: r.from, to: r.to });
      });
      blocks.forEach((b, i) => {
        if (i) svg += `<line x1="${x(b.from)}" x2="${x(b.from)}" y1="${m.t - 14}" y2="${y(0)}"/>`;
        if (x(b.to) - x(b.from) > 8 * b.state.length) svg += `<text x="${(x(b.from) + x(b.to)) / 2}" y="${m.t - 8}" text-anchor="middle">${b.state}</text>`;
      });
      svg += `</g>`;
      svg += `<path class="area-todo" d="${area(pts)}"/><path class="line-todo" d="${line(pts)}"/>`;
      for (const [a, b] of stats.completed_ranges) {
        const seg = pts.filter((p) => p[0] >= a && p[0] <= b);
        if (seg.length > 1) svg += `<path class="area-done" d="${area(seg)}"/><path class="line-done" d="${line(seg)}"/>`;
      }
      svg += `<line class="cross" id="pf-cross" x1="0" x2="0" y1="${m.t}" y2="${y(0)}" visibility="hidden"/>`;
      svg += `<circle class="dot" id="pf-dot" r="4" cx="0" cy="0" visibility="hidden"/></svg>`;
      host.innerHTML = svg;
      geom = { W, m, x, y };
    }

    function hover(ev) {
      if (!geom) return;
      const rect = host.getBoundingClientRect();
      const px = ev.clientX - rect.left;
      const { W, m, x, y } = geom;
      const mile = Math.max(0, Math.min(stats.trail_length, ((px - m.l) / (W - m.l - m.r)) * stats.trail_length));
      const i = Math.min(pts.length - 1, Math.round(mile / (profile.step_mi || 0.25)));
      const [pm, ft] = pts[i];
      const cross = host.querySelector("#pf-cross"), dot = host.querySelector("#pf-dot");
      cross.setAttribute("x1", x(pm)); cross.setAttribute("x2", x(pm)); cross.setAttribute("visibility", "visible");
      dot.setAttribute("cx", x(pm)); dot.setAttribute("cy", y(ft)); dot.setAttribute("visibility", "visible");
      const h = hikedAt(pm);
      let html = `<strong>${ft.toLocaleString()} ft</strong> · mile ${fmt(pm)}<br><span class="muted">${esc(stateAt(pm))}</span>`;
      if (h) {
        html += `<br>Hiked ${h.day ? fmtDate(h.day.date) : fmtRange(h.s.start_date, h.s.end_date)}`;
        const mph = h.day ? h.day.pace_mph : h.s.pace_mph;
        if (mph) html += ` · ${pace(mph)} min/mi${h.day ? "" : " average"}`;
      } else {
        html += `<br><span class="muted">Not hiked yet</span>`;
      }
      showTip(html, ev.clientX, rect.top + y(ft));
      marker.setLatLng(atMile(pm));
      if (!map.hasLayer(marker)) marker.addTo(map);
    }
    function leave() {
      hideTip();
      host.querySelector("#pf-cross")?.setAttribute("visibility", "hidden");
      host.querySelector("#pf-dot")?.setAttribute("visibility", "hidden");
      if (map.hasLayer(marker)) map.removeLayer(marker);
    }
    drawProfile();
    host.addEventListener("pointermove", hover);
    host.addEventListener("pointerdown", hover);
    host.addEventListener("pointerleave", leave);
    let rt;
    window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(drawProfile, 150); });
  }

  // ---------------------------------------------------------- section table
  if (sections && sections.length) {
    $("sections-card").hidden = false;
    // Sort pace by seconds per mile, so ascending = fastest first.
    sections.forEach((s) => { s.pace_spm = s.pace_mph ? 3600 / s.pace_mph : null; });
    const tbody = $("sec-rows");
    const open = new Set();
    let sortKey = "start_date", sortDir = -1;

    const names = (a, b) => (a || b)
      ? `${esc(a || "—")}<span class="th-arrow" aria-label="to">→</span>${esc(b || "—")}`
      : `<span class="muted">—</span>`;
    const num = (v, d = 1) => (v === null || v === undefined ? `<span class="muted">–</span>` : fmt(v, d));
    const int = (v) => (v === null || v === undefined ? `<span class="muted">–</span>` : fmt0(v));

    // Small play-button icon linking to the section's video (YouTube links only, from build.py).
    const videoLink = (s) =>
      `<a class="video-link" href="${esc(s.video)}" target="_blank" rel="noopener noreferrer" ` +
      `aria-label="Video of ${esc(fmtRange(s.start_date, s.end_date))} on YouTube (opens in a new tab)" title="Watch the video">` +
      `<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><rect x="2" y="5" width="20" height="14" rx="4" fill="currentColor"/>` +
      `<path class="play" d="M10 9.2v5.6l4.8-2.8z"/></svg></a>`;

    // First photo of the section's Instagram album, linking to the album.
    const photoLink = (s) =>
      `<a class="photo-link" href="${esc(s.instagram)}" target="_blank" rel="noopener noreferrer" ` +
      `title="Photos on Instagram"><img src="${esc(s.photo)}" alt="Instagram album of the ${esc(fmtRange(s.start_date, s.end_date))} hike (opens in a new tab)" ` +
      `width="56" height="56" loading="lazy" decoding="async"></a>`;

    function render() {
      const rows = sections.slice().sort((a, b) => {
        const va = a[sortKey], vb = b[sortKey];
        if (va === vb) return b.start_date.localeCompare(a.start_date);
        if (va === null || va === undefined) return 1;   // blanks last either way
        if (vb === null || vb === undefined) return -1;
        return (typeof va === "string" ? va.localeCompare(vb) : va - vb) * sortDir;
      });
      let html = "";
      for (const s of rows) {
        const isOpen = open.has(s.id);
        const hasDays = s.days.length > 0;
        html += `<tr class="sec-row">` +
          `<td class="photo-col">${s.photo ? photoLink(s) : ""}</td>` +
          `<td class="dates">${hasDays
            ? `<button type="button" class="toggle" data-id="${esc(s.id)}" aria-expanded="${isOpen}"><span class="chev" aria-hidden="true">▸</span>${fmtRange(s.start_date, s.end_date)}</button>`
            : `<span class="toggle"><span class="chev"></span>${fmtRange(s.start_date, s.end_date)}</span>`}` +
            (s.video ? videoLink(s) : "") + `</td>` +
          `<td class="th-names">${names(s.start_trailhead, s.end_trailhead)}</td>` +
          `<td>${esc(s.states || "")}</td>` +
          `<td class="num">${num(s.start_mile)}</td><td class="num">${num(s.end_mile)}</td>` +
          `<td class="num">${num(s.miles)}</td><td class="num">${int(s.hiking_days)}</td>` +
          `<td class="num">${num(s.miles_per_day)}</td><td class="num">${hm(s.moving_s)}</td>` +
          `<td class="num">${pace(s.pace_mph) || '<span class="muted">–</span>'}</td>` +
          `<td class="num">${int(s.climb_ft)}</td></tr>`;
        if (isOpen) {
          for (const d of s.days) {
            if (d.zero_day) {
              html += `<tr class="day-row"><td></td><td class="dates">${fmtDate(d.date)}</td><td colspan="10">Zero day, no hiking</td></tr>`;
              continue;
            }
            const watch = d.source === "watch" ? ` <span class="src-tag" title="Recorded on Apple Watch">watch</span>` : "";
            const where = d.start_mile === null ? `<span class="muted">No GPS (watch summary)</span>` : names(d.start_trailhead, d.end_trailhead);
            html += `<tr class="day-row"><td></td><td class="dates">${fmtDate(d.date)}${watch}</td>` +
              `<td class="th-names">${where}</td><td></td>` +
              `<td class="num">${num(d.start_mile)}</td><td class="num">${num(d.end_mile)}</td>` +
              `<td class="num">${num(d.miles)}</td><td class="num"></td><td class="num"></td>` +
              `<td class="num">${hm(d.moving_s)}</td><td class="num">${pace(d.pace_mph) || "–"}</td>` +
              `<td class="num">${int(d.climb_ft)}</td></tr>`;
          }
          if (s.tracked_days < s.hiking_days) {
            html += `<tr class="day-row"><td></td><td></td><td colspan="10">${s.hiking_days - s.tracked_days} day${s.hiking_days - s.tracked_days === 1 ? "" : "s"} of this section had no track.</td></tr>`;
          }
        }
      }
      tbody.innerHTML = html;
    }

    tbody.addEventListener("click", (e) => {
      const btn = e.target.closest("button.toggle");
      if (!btn) return;
      const id = btn.dataset.id;
      open.has(id) ? open.delete(id) : open.add(id);
      render();
      tbody.querySelector(`button.toggle[data-id="${CSS.escape(id)}"]`)?.focus();
    });

    document.querySelectorAll("#sec-table th[data-key] button").forEach((b) => {
      b.addEventListener("click", () => {
        const th = b.closest("th");
        const key = th.dataset.key;
        if (key === sortKey) sortDir = -sortDir;
        else { sortKey = key; sortDir = ["states", "start_trailhead", "pace_spm"].includes(key) ? 1 : -1; }
        document.querySelectorAll("#sec-table th[data-key]").forEach((x) => x.removeAttribute("aria-sort"));
        th.setAttribute("aria-sort", sortDir === 1 ? "ascending" : "descending");
        render();
      });
    });
    render();
  }
})().catch((err) => {
  console.error(err);
  document.querySelector(".hero-sub").textContent = `Couldn't load the trail data (${err.message}).`;
});
