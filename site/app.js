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
})().catch((err) => {
  console.error(err);
  document.querySelector(".hero-sub").textContent = `Couldn't load the trail data (${err.message}).`;
});
