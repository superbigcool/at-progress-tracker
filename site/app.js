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
  // Trail miles still needed to have covered half the trail (by mile markers).
  const toHalf = stats.trail_length / 2 - stats.trail_miles_covered;
  if (toHalf > 0) $("t-half").textContent = fmt(toHalf);
  else { $("t-half-label").textContent = "Halfway"; $("t-half").textContent = "✓ Passed"; }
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
    return { a, b, line, hit };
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
    `${doneLayers.length} continuous stretches hiked. Hover over or tap a blue stretch for details; click it to zoom in. ` +
    `Zoomed in, each section shows in alternating shades, and dots mark shelters where a hiking day started or ended.`;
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
  const [sections, profile, shelters] = await Promise.all([
    optional("data/sections.json"), optional("data/profile.json"), optional("data/shelters.json"),
  ]);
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


  // From zoom 5 (about the whole trail) the hiked line splits into its
  // sections in alternating shades of blue, each with its own hover readout.
  const DETAIL_ZOOM = 5;
  const detail = L.layerGroup();
  if (sections && sections.length) {
    [...sections].sort((p, q) => Math.min(p.start_mile, p.end_mile) - Math.min(q.start_mile, q.end_mile)).forEach((s, i) => {
      const a = Math.min(s.start_mile, s.end_mile), b = Math.max(s.start_mile, s.end_mile);
      const latlngs = slice(a, b);
      const shade = i % 2 ? "--done-alt" : "--done";
      const hit = L.polyline(latlngs, { color: "#000", opacity: 0, weight: 18 }).addTo(detail);
      const line = L.polyline(latlngs, { color: css(shade), weight: 5, opacity: 1, lineCap: "butt", interactive: false }).addTo(detail);
      line.shade = shade;
      const html = `<strong>${esc(fmtRange(s.start_date, s.end_date))}</strong><br>` +
        `${esc(s.start_trailhead || `Mile ${fmt(s.start_mile)}`)} → ${esc(s.end_trailhead || `Mile ${fmt(s.end_mile)}`)}<br>` +
        `<span class="muted">${fmt(s.miles)} miles · mile ${fmt(a)} to ${fmt(b)}</span>`;
      hit.on("mousemove", (e) => { line.setStyle({ weight: 7 }); showTip(html, e.originalEvent.clientX, e.originalEvent.clientY); });
      hit.on("mouseout", () => { line.setStyle({ weight: 5 }); hideTip(); });
      hit.on("click", (e) => {
        map.fitBounds(line.getBounds(), { padding: [30, 30] });
        showTip(html, e.originalEvent.clientX, e.originalEvent.clientY);
      });
    });
    dark.addEventListener("change", () => detail.eachLayer((l) => l.shade && l.setStyle({ color: css(l.shade) })));
  }

  // Shelters, only where a hiking day or section starts or ends: dots from
  // zoom 7 (hover or tap for the name), names always shown from zoom 9.
  const SHELTER_ZOOM = 7, SHELTER_LABEL_ZOOM = 9;
  const shelterGroup = L.layerGroup();
  const shelterDots = [];
  if (shelters && sections) {
    const ends = [];   // [mile, name] of every named start and end
    for (const s of sections) {
      ends.push([s.start_mile, s.start_trailhead], [s.end_mile, s.end_trailhead]);
      for (const d of s.days) if (!d.zero_day) ends.push([d.start_mile, d.start_trailhead], [d.end_mile, d.end_trailhead]);
    }
    const style = () => ({ radius: 4, weight: 1.5, color: css("--surface-1"), fillColor: css("--text-primary"), fillOpacity: 1 });
    for (const [mi, name] of shelters) {
      if (!ends.some(([m, n]) => n === name && m !== null && Math.abs(m - mi) <= 1.5)) continue;
      shelterDots.push(L.circleMarker(atMile(mi), style())
        .bindTooltip(esc(name), { direction: "right", offset: [6, 0], className: "map-label shelter-label" })
        .addTo(shelterGroup));
    }
    dark.addEventListener("change", () => shelterDots.forEach((d) => d.setStyle(style())));
  }

  let labelled = null;
  function syncZoom() {
    const z = map.getZoom();
    const near = z >= DETAIL_ZOOM;
    if (near) detail.addTo(map); else detail.remove();
    doneLayers.forEach((d) => d.line.setStyle({ opacity: near && sections ? 0 : 1 }));
    if (z >= SHELTER_ZOOM) shelterGroup.addTo(map); else shelterGroup.remove();
    const named = z >= SHELTER_LABEL_ZOOM;
    if (named === labelled) return;
    labelled = named;
    shelterDots.forEach((d) => {
      const tt = d.getTooltip();
      d.unbindTooltip().bindTooltip(tt.getContent(), { ...tt.options, permanent: named });
    });
  }
  map.on("zoomend", syncZoom);
  syncZoom();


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
    const step = profile.step_mi || 0.25;
    const L_MI = stats.trail_length;
    const MIN_SPAN = 2;                       // narrowest zoom, in miles
    const host = $("profile");
    const marker = L.circleMarker([0, 0], { radius: 6, weight: 2, color: css("--surface-1"), fillColor: css("--text-primary"), fillOpacity: 1, interactive: false });
    let geom = null;
    let view = { a: 0, b: L_MI };             // visible mile range

    // State bands along the top. The trail weaves along some state lines, so
    // short blips (< 20 mi) fold into their neighbor; a long shared stretch
    // like the Smokies keeps a combined "NC/TN" label.
    const blocks = [];
    runs.forEach((r, i) => {
      const last = blocks[blocks.length - 1];
      const border = (q) => !!q && q.state.includes("/");
      const blip = r.to - r.from < 20 && (border(r) || border(runs[i - 1]) || border(runs[i + 1]));
      if (last && (blip || last.state === r.state)) { last.to = r.to; return; }
      blocks.push({ state: r.state, from: r.from, to: r.to });
    });

    // A "nice" tick step giving at most `n` ticks over `span`.
    const niceStep = (span, n, steps) => steps.find((s) => span / s <= n) || steps[steps.length - 1];
    const zoomed = () => view.b - view.a < L_MI - 0.01;

    function drawProfile() {
      const W = host.clientWidth, H = host.clientHeight;
      const m = { l: 46, r: 8, t: 22, b: 24 };
      const { a, b } = view;
      const i0 = Math.max(0, Math.floor(a / step) - 1), i1 = Math.min(pts.length - 1, Math.ceil(b / step) + 1);
      const vis = pts.slice(i0, i1 + 1);
      // y range: from 0 for the whole trail; fitted to the stretch when zoomed in
      const hiFt = Math.max(...vis.map((p) => p[1])), loFt = Math.min(...vis.map((p) => p[1]));
      const stepFt = zoomed() ? niceStep(hiFt - loFt || 100, 5, [50, 100, 200, 250, 500, 1000, 2000]) : (hiFt > 4000 ? 2000 : 1000);
      const yMin = zoomed() ? Math.floor(loFt / stepFt) * stepFt : 0;
      const yMax = Math.max(yMin + stepFt, Math.ceil(hiFt / stepFt) * stepFt);
      const x = (mi) => m.l + ((mi - a) / (b - a)) * (W - m.l - m.r);
      const y = (ft) => m.t + (1 - (ft - yMin) / (yMax - yMin)) * (H - m.t - m.b);
      const base = y(yMin);
      const line = (arr) => arr.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("");
      const area = (arr) => `${line(arr)}L${x(arr[arr.length - 1][0]).toFixed(1)},${base}L${x(arr[0][0]).toFixed(1)},${base}Z`;

      let svg = `<svg viewBox="0 0 ${W} ${H}" aria-hidden="true"><defs><clipPath id="pf-clip">` +
        `<rect x="${m.l}" y="0" width="${W - m.l - m.r}" height="${H}"/></clipPath></defs>`;
      svg += `<g class="grid">`;
      for (let ft = yMin; ft <= yMax; ft += stepFt) svg += `<line x1="${m.l}" x2="${W - m.r}" y1="${y(ft)}" y2="${y(ft)}"/>`;
      svg += `</g><g class="axis">`;
      for (let ft = yMin; ft <= yMax; ft += stepFt) svg += `<text x="${m.l - 6}" y="${y(ft) + 4}" text-anchor="end">${ft.toLocaleString()}</text>`;
      svg += `<text x="${m.l - 6}" y="${m.t - 8}" text-anchor="end">ft</text>`;
      const stepMi = niceStep(b - a, Math.max(3, Math.floor((W - m.l - m.r) / 80)), [0.5, 1, 2, 5, 10, 25, 50, 100, 250, 500]);
      for (let mi = Math.ceil(a / stepMi) * stepMi; mi <= b + 1e-9; mi += stepMi) {
        svg += `<text x="${x(mi)}" y="${H - 6}" text-anchor="middle">${(+mi.toFixed(1)).toLocaleString()}</text>`;
      }
      svg += `</g><g class="states">`;
      for (const bl of blocks) {
        if (bl.to <= a || bl.from >= b) continue;
        const l = x(Math.max(bl.from, a)), r = x(Math.min(bl.to, b));
        if (bl.from > a) svg += `<line x1="${l}" x2="${l}" y1="${m.t - 14}" y2="${base}"/>`;
        if (r - l > 8 * bl.state.length) svg += `<text x="${(l + r) / 2}" y="${m.t - 8}" text-anchor="middle">${bl.state}</text>`;
      }
      svg += `</g><g clip-path="url(#pf-clip)">`;
      svg += `<path class="area-todo" d="${area(vis)}"/><path class="line-todo" d="${line(vis)}"/>`;
      for (const [ra, rb] of stats.completed_ranges) {
        if (rb < a || ra > b) continue;
        const seg = vis.filter((p) => p[0] >= ra && p[0] <= rb);
        if (seg.length > 1) svg += `<path class="area-done" d="${area(seg)}"/><path class="line-done" d="${line(seg)}"/>`;
      }
      svg += `</g>`;
      svg += shelterMarks(a, b, x, y, m, base);
      svg += `<rect class="sel" id="pf-sel" x="0" y="${m.t}" width="0" height="${base - m.t}" visibility="hidden"/>`;
      svg += `<line class="cross" id="pf-cross" x1="0" x2="0" y1="${m.t}" y2="${base}" visibility="hidden"/>`;
      svg += `<circle class="dot" id="pf-dot" r="4" cx="0" cy="0" visibility="hidden"/></svg>`;
      host.innerHTML = svg;
      geom = { W, m, x, y };

      // controls and readout
      $("pf-range").textContent = zoomed()
        ? `Miles ${fmt(a)}–${fmt(b)} (${fmt(b - a)} mi)${stateSpan(a, b)}`
        : "Whole trail. Double-click or use + to zoom in.";
      $("pf-out").disabled = $("pf-reset").disabled = !zoomed();
      $("pf-in").disabled = b - a <= MIN_SPAN + 0.01;
      host.classList.toggle("pannable", zoomed());
    }

    // Shelters: ticks on the elevation line once zoomed in, names once there
    // is room. Labels read upward on whichever side of the line has more
    // space, thinned so they never overlap, and shortened to fit.
    const SHELTER_TICKS_MI = 400, SHELTER_LABELS_MI = 150, LABEL_GAP_PX = 13, CHAR_PX = 5.6;
    const ftAt = (mi) => pts[Math.max(0, Math.min(pts.length - 1, Math.round(mi / step)))][1];
    const shortName = (n) => n.replace(/ Shelter$/, "");
    function shelterMarks(a, b, x, y, m, base) {
      if (!shelters || b - a > SHELTER_TICKS_MI) return "";
      const inView = shelters.filter(([mi]) => mi >= a && mi <= b);
      let out = `<g class="shelters">`;
      for (const [mi] of inView) out += `<circle cx="${x(mi).toFixed(1)}" cy="${y(ftAt(mi)).toFixed(1)}" r="2.5"/>`;
      if (b - a <= SHELTER_LABELS_MI) {
        let lastX = -Infinity;
        for (const [mi, name] of inView) {
          const px = x(mi), py = y(ftAt(mi));
          if (px - lastX < LABEL_GAP_PX) continue;
          const above = py - m.t - 6, below = base - py - 6;
          const room = Math.max(above, below);
          const fit = Math.floor(room / CHAR_PX);
          if (fit < 5) continue;
          let label = shortName(name);
          if (label.length > fit) label = label.slice(0, fit - 1).trimEnd() + "…";
          lastX = px;
          // rotate(-90): text runs upward; "start" grows up from the dot, "end" ends just below it
          const [ty, anchor] = above >= below ? [py - 6, "start"] : [py + 6, "end"];
          out += `<text transform="translate(${(px + 3.5).toFixed(1)},${ty.toFixed(1)}) rotate(-90)" text-anchor="${anchor}">${esc(label)}</text>`;
        }
      }
      return out + `</g>`;
    }
    const shelterNear = (mi) => {
      if (!shelters) return null;
      let best = null;
      for (const s of shelters) {
        const d = Math.abs(s[0] - mi);
        if (d <= 0.3 && (!best || d < best.d)) best = { d, name: s[1] };
      }
      return best && best.name;
    };

    const stateSpan = (a, b) => {
      const names = statesBetween(a, b);
      if (!names.length) return "";
      return ` · ${names.length > 3 ? `${names[0]} to ${names[names.length - 1]}` : names.join(", ")}`;
    };

    // Mile under a pointer x position (clamped to the plot).
    function mileAt(clientX) {
      const { W, m } = geom;
      const px = clientX - host.getBoundingClientRect().left;
      const f = Math.max(0, Math.min(1, (px - m.l) / (W - m.l - m.r)));
      return view.a + f * (view.b - view.a);
    }

    // The profile has its own view: changing it never moves the map (and the
    // map never moves the profile). Only the hover dot is shared.
    function setView(a, b) {
      let span = Math.max(MIN_SPAN, Math.min(L_MI, b - a));
      a = Math.max(0, Math.min(L_MI - span, (a + b) / 2 - span / 2));
      view = { a, b: a + span };
      drawProfile();
    }
    const zoomBy = (k, center = (view.a + view.b) / 2) => {
      const span = (view.b - view.a) * k;
      const f = (center - view.a) / (view.b - view.a);       // keep `center` under the same spot
      setView(center - f * span, center - f * span + span);
    };

    function hover(ev) {
      if (!geom) return;
      const { x, y } = geom;
      const mile = mileAt(ev.clientX);
      const [pm, ft] = pts[Math.min(pts.length - 1, Math.round(mile / step))];
      const cross = host.querySelector("#pf-cross"), dot = host.querySelector("#pf-dot");
      cross.setAttribute("x1", x(pm)); cross.setAttribute("x2", x(pm)); cross.setAttribute("visibility", "visible");
      dot.setAttribute("cx", x(pm)); dot.setAttribute("cy", y(ft)); dot.setAttribute("visibility", "visible");
      const h = hikedAt(pm);
      let html = `<strong>${ft.toLocaleString()} ft</strong> · mile ${fmt(pm)}<br><span class="muted">${esc(stateAt(pm))}</span>`;
      const near = shelterNear(pm);
      if (near) html += `<br>${esc(near)}`;
      if (h) {
        html += `<br>Hiked ${h.day ? fmtDate(h.day.date) : fmtRange(h.s.start_date, h.s.end_date)}`;
        const mph = h.day ? h.day.pace_mph : h.s.pace_mph;
        if (mph) html += ` · ${pace(mph)} min/mi${h.day ? "" : " average"}`;
      } else {
        html += `<br><span class="muted">Not hiked yet</span>`;
      }
      showTip(html, ev.clientX, host.getBoundingClientRect().top + y(ft));
      marker.setLatLng(atMile(pm));
      if (!map.hasLayer(marker)) marker.addTo(map);
    }
    function leave() {
      hideTip();
      host.querySelector("#pf-cross")?.setAttribute("visibility", "hidden");
      host.querySelector("#pf-dot")?.setAttribute("visibility", "hidden");
      if (map.hasLayer(marker)) map.removeLayer(marker);
    }

    // Drag sideways to pan (when zoomed in); shift-drag across a stretch to
    // zoom into it. A short press is a tap (shows the readout), so touch
    // screens get both. Double-click zooms in there, shift-double-click out.
    let drag = null, raf = 0;
    const plotW = () => geom.W - geom.m.l - geom.m.r;
    host.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return;
      drag = { x0: ev.clientX, m0: mileAt(ev.clientX), a0: view.a, b0: view.b, id: ev.pointerId,
               moved: false, select: ev.shiftKey };
      hover(ev);
    });
    host.addEventListener("pointermove", (ev) => {
      if (!drag || ev.pointerId !== drag.id) return hover(ev);
      if (!drag.moved && Math.abs(ev.clientX - drag.x0) < 6) return hover(ev);
      if (!drag.moved) {
        if (!drag.select && !zoomed()) return hover(ev);   // nothing to pan at the whole trail
        drag.moved = true; try { host.setPointerCapture(ev.pointerId); } catch {} leave();
        host.classList.toggle("panning", !drag.select);
      }
      if (drag.select) {
        const { x } = geom;
        const m1 = mileAt(ev.clientX);
        const sel = host.querySelector("#pf-sel");
        sel.setAttribute("x", x(Math.min(drag.m0, m1)));
        sel.setAttribute("width", Math.abs(x(m1) - x(drag.m0)));
        sel.setAttribute("visibility", "visible");
        showTip(`Zoom to miles ${fmt(Math.min(drag.m0, m1))}–${fmt(Math.max(drag.m0, m1))}`, ev.clientX, host.getBoundingClientRect().top + 30);
        return;
      }
      const d = drag, cx = ev.clientX;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const dm = ((d.x0 - cx) / plotW()) * (d.b0 - d.a0);
        setView(d.a0 + dm, d.b0 + dm);
      });
    });
    const endDrag = (ev) => {
      if (!drag || ev.pointerId !== drag.id) return;
      const d = drag;
      drag = null;
      host.classList.remove("panning");
      if (!d.moved) return;
      hideTip();
      if (!d.select) return;
      const m1 = mileAt(ev.clientX);
      if (ev.type === "pointerup" && Math.abs(m1 - d.m0) > (view.b - view.a) / 200) setView(Math.min(d.m0, m1), Math.max(d.m0, m1));
      else drawProfile();
    };
    host.addEventListener("pointerup", endDrag);
    host.addEventListener("pointercancel", endDrag);
    host.addEventListener("pointerleave", () => { if (!drag) leave(); });
    host.addEventListener("dblclick", (ev) => zoomBy(ev.shiftKey ? 2 : 0.5, mileAt(ev.clientX)));

    $("pf-in").addEventListener("click", () => zoomBy(0.5));
    $("pf-out").addEventListener("click", () => zoomBy(2));
    $("pf-reset").addEventListener("click", () => setView(0, L_MI));

    drawProfile();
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
