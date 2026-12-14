"use strict";

const IST_TIMEZONE = "Asia/Kolkata";

const istFullFormatter = new Intl.DateTimeFormat("en-IN", {
  timeZone: IST_TIMEZONE,
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

const istTimeOnlyFormatter = new Intl.DateTimeFormat("en-IN", {
  timeZone: IST_TIMEZONE,
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

const intFormatter = new Intl.NumberFormat("en-IN");
const decimalFormatter = new Intl.NumberFormat("en-IN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function formatIst(isoString) {
  if (!isoString) return "—";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return "Invalid date";
  return `${istFullFormatter.format(date)}\u00A0IST`;
}

function formatIstShort(isoString) {
  if (!isoString) return "—";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return "—";
  return istTimeOnlyFormatter.format(date);
}

function formatDuration(minutes) {
  if (minutes == null) return "—";
  if (minutes < 60) return `${minutes}\u00A0min`;
  const hrs = Math.floor(minutes / 60);
  const mins = minutes % 60;
  return mins === 0 ? `${hrs}h` : `${hrs}h\u00A0${mins}m`;
}

function formatMegabytes(bytes) {
  return `${decimalFormatter.format(bytes / 1_000_000)}\u00A0MB`;
}

function getScrollBehavior() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
}

function clearElement(el) {
  while (el.firstChild) {
    el.removeChild(el.firstChild);
  }
}

function renderStateBanner(container, type, message, onRetry) {
  clearElement(container);
  if (!message) return;

  const box = document.createElement("div");
  box.className =
    type === "error"
      ? "error-banner"
      : type === "loading"
        ? "loading-banner"
        : "empty-banner";

  const text = document.createElement("span");
  text.textContent = message;
  box.appendChild(text);

  if (type === "error" && typeof onRetry === "function") {
    const retryBtn = document.createElement("button");
    retryBtn.type = "button";
    retryBtn.className = "btn-secondary";
    retryBtn.textContent = "Retry";
    retryBtn.addEventListener("click", onRetry);
    box.appendChild(retryBtn);
  }

  container.appendChild(box);
}

async function fetchJson(url) {
  const response = await fetch(url, { headers: { Accept: "application/json" } });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const detail = payload && payload.detail ? payload.detail : `HTTP ${response.status}`;
    throw new Error(detail);
  }
  return payload;
}

// ---------- App State ----------
const state = {
  summary: null,
  incidents: [],
  sleepingCells: [],
  dataGaps: [],
  heatmap: null,
  selection: null, // { cellId, startSlot, endSlot, label }
  endpointErrors: 0,
};

// ---------- Canvas Matrix Constants ----------
const CELL_W = 5;
const ROW_H = 12;
const LABEL_W = 164;
const AXIS_H = 36;

const STATUS_META = {
  0: { name: "Missing", fill: "#363e4a", stroke: "#64748b" },
  1: { name: "Up", fill: "#1f6f54", stroke: null },
  2: { name: "Down (avail_sec = 0)", fill: "#e5484d", stroke: "#fecaca" },
  3: { name: "Planned Maintenance", fill: "#3b82f6", stroke: "#dbeafe" },
  4: { name: "Sleeping Cell", fill: "#f59e0b", stroke: "#1f1605" },
};

let baseMatrixCanvas = null;

function drawStatusTile(ctx, code, x, y, w, h) {
  const meta = STATUS_META[code] || STATUS_META[0];
  ctx.fillStyle = meta.fill;
  ctx.fillRect(x, y, w, h);

  if (code === 2) {
    // Down: bright diagonal crosshatch (X)
    ctx.strokeStyle = meta.stroke;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x + 0.5, y + 0.5);
    ctx.lineTo(x + w - 0.5, y + h - 0.5);
    ctx.moveTo(x + w - 0.5, y + 0.5);
    ctx.lineTo(x + 0.5, y + h - 0.5);
    ctx.stroke();
  } else if (code === 3) {
    // Planned: 45-degree forward stripe
    ctx.strokeStyle = meta.stroke;
    ctx.lineWidth = 1.1;
    ctx.beginPath();
    ctx.moveTo(x, y + h);
    ctx.lineTo(x + w, y);
    ctx.stroke();
  } else if (code === 4) {
    // Sleeping: distinct dark center dots
    ctx.fillStyle = meta.stroke;
    ctx.fillRect(x + Math.floor(w / 2) - 1, y + 2, 2, 2);
    ctx.fillRect(x + Math.floor(w / 2) - 1, y + h - 4, 2, 2);
  } else if (code === 0) {
    // Missing: sparse hollow border / horizontal center tick (distinct from solid & down)
    ctx.strokeStyle = meta.stroke;
    ctx.lineWidth = 0.8;
    ctx.beginPath();
    ctx.moveTo(x + 1, y + Math.floor(h / 2) + 0.5);
    ctx.lineTo(x + w - 1, y + Math.floor(h / 2) + 0.5);
    ctx.stroke();
  }
}

function renderLegendSwatches() {
  document.querySelectorAll(".legend-swatch").forEach((canvas) => {
    const code = Number(canvas.dataset.status);
    const dpr = window.devicePixelRatio || 1;
    const cssW = 22;
    const cssH = 14;
    canvas.width = cssW * dpr;
    canvas.height = cssH * dpr;
    canvas.style.width = `${cssW}px`;
    canvas.style.height = `${cssH}px`;
    const ctx = canvas.getContext("2d");
    ctx.scale(dpr, dpr);
    for (let sx = 0; sx < cssW; sx += 6) {
      drawStatusTile(ctx, code, sx, 0, Math.min(6, cssW - sx), cssH);
    }
  });
}

// ---------- Summary Section ----------
async function loadSummary() {
  const errSlot = document.getElementById("summary-error-slot");
  clearElement(errSlot);
  try {
    const data = await fetchJson("/api/summary");
    state.summary = data;

    document.getElementById("kpi-clean-readings").textContent = intFormatter.format(data.clean_readings);
    document.getElementById("kpi-clean-sub").textContent = `${intFormatter.format(data.prb_readings_included)} valid PRB slots`;
    document.getElementById("kpi-total-traffic").textContent = `${decimalFormatter.format(data.total_traffic_gb)}\u00A0GB`;
    document.getElementById("kpi-traffic-sub").textContent = `${intFormatter.format(data.counter_restarts)} counter restarts`;
    document.getElementById("kpi-unplanned").textContent = intFormatter.format(data.unplanned_incidents);
    document.getElementById("kpi-unplanned-sub").textContent = `${intFormatter.format(data.total_site_incidents)} total site incidents`;
    document.getElementById("kpi-planned").textContent = intFormatter.format(data.planned_incidents);
    document.getElementById("kpi-planned-sub").textContent = "Inside maintenance windows";
    document.getElementById("kpi-mean-prb").textContent = `${decimalFormatter.format(data.mean_prb)}%`;
    document.getElementById("kpi-sleeping").textContent = intFormatter.format(data.sleeping_cells_count);
    document.getElementById("kpi-sleeping-sub").textContent = `${intFormatter.format(data.sleeping_windows_count)} confirmed windows`;

    document.getElementById("dataset-window").textContent =
      data.dataset_start_utc && data.dataset_end_utc
        ? `${formatIst(data.dataset_start_utc)} — ${formatIst(data.dataset_end_utc)}`
        : "No readings loaded";
    document.getElementById("last-updated").textContent = formatIst(data.last_updated_utc);
    return true;
  } catch (err) {
    renderStateBanner(errSlot, "error", `Summary unavailable: ${err.message}`, loadAllData);
    return false;
  }
}

// ---------- Incidents Section ----------
function getFilteredSortedIncidents() {
  const clsFilter = document.getElementById("incident-filter-class").value;
  const sortMode = document.getElementById("incident-sort").value;
  const query = document.getElementById("incident-search").value.trim().toLowerCase();

  let list = state.incidents.filter((inc) => {
    if (clsFilter !== "all" && inc.classification !== clsFilter) return false;
    if (query) {
      const hay = `${inc.site_id} ${inc.affected_cells.join(" ")} ${inc.maintenance_ticket || ""}`.toLowerCase();
      if (!hay.includes(query)) return false;
    }
    return true;
  });

  if (sortMode === "duration_desc") {
    list = [...list].sort((a, b) => b.duration_minutes - a.duration_minutes || a.start_ts.localeCompare(b.start_ts));
  } else if (sortMode === "start_asc") {
    list = [...list].sort((a, b) => a.start_ts.localeCompare(b.start_ts));
  } else if (sortMode === "site_asc") {
    list = [...list].sort((a, b) => a.site_id.localeCompare(b.site_id) || a.start_ts.localeCompare(b.start_ts));
  }
  return list;
}

function renderIncidentsTable() {
  const tbody = document.getElementById("incidents-tbody");
  const stateEl = document.getElementById("incidents-state");
  clearElement(tbody);

  const items = getFilteredSortedIncidents();
  if (state.incidents.length === 0) {
    renderStateBanner(stateEl, "empty", "No incidents found in MongoDB.");
    return;
  }
  if (items.length === 0) {
    renderStateBanner(stateEl, "empty", "No incidents match the active filter.");
    return;
  }
  clearElement(stateEl);

  for (const inc of items) {
    const tr = document.createElement("tr");

    const tdCls = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = inc.classification === "planned" ? "badge badge-planned" : "badge badge-unplanned";
    badge.textContent = inc.classification === "planned" ? "Planned" : "Unplanned";
    tdCls.appendChild(badge);
    tr.appendChild(tdCls);

    const tdSite = document.createElement("td");
    tdSite.className = "tabular";
    tdSite.textContent = inc.site_id;
    tr.appendChild(tdSite);

    const tdCells = document.createElement("td");
    const chipGroup = document.createElement("div");
    chipGroup.className = "cell-chip-group";
    for (const cid of inc.affected_cells) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "cell-chip tabular";
      chip.textContent = cid;
      chip.title = `Scroll matrix to ${cid}`;
      chip.addEventListener("click", () => {
        const ref = (inc.cell_incidents || []).find((c) => c.cell_id === cid);
        focusHeatmapOnCellAndInterval(
          cid,
          ref ? ref.start_ts : inc.start_ts,
          ref ? ref.end_ts : inc.end_ts,
          `${inc.classification.toUpperCase()} incident on ${cid}`,
        );
      });
      chipGroup.appendChild(chip);
    }
    tdCells.appendChild(chipGroup);
    tr.appendChild(tdCells);

    const tdStart = document.createElement("td");
    tdStart.className = "tabular";
    tdStart.textContent = formatIst(inc.start_ts);
    tr.appendChild(tdStart);

    const tdEnd = document.createElement("td");
    tdEnd.className = "tabular";
    tdEnd.textContent = formatIst(inc.end_ts);
    tr.appendChild(tdEnd);

    const tdDur = document.createElement("td");
    tdDur.className = "tabular";
    tdDur.textContent = formatDuration(inc.duration_minutes);
    tr.appendChild(tdDur);

    const tdReason = document.createElement("td");
    tdReason.textContent = inc.reason;
    tr.appendChild(tdReason);

    const tdAction = document.createElement("td");
    const navBtn = document.createElement("button");
    navBtn.type = "button";
    navBtn.className = "btn-table";
    const primaryCell = inc.affected_cells[0];
    navBtn.textContent = inc.affected_cells.length > 1 ? `Inspect (${primaryCell}…)` : "Inspect";
    navBtn.addEventListener("click", () => {
      if (!primaryCell) return;
      focusHeatmapOnCellAndInterval(
        primaryCell,
        inc.start_ts,
        inc.end_ts,
        `${inc.classification.toUpperCase()} site ${inc.site_id} (${inc.affected_cells.join(", ")})`,
      );
    });
    tdAction.appendChild(navBtn);
    tr.appendChild(tdAction);

    tbody.appendChild(tr);
  }
}

async function loadIncidents() {
  const stateEl = document.getElementById("incidents-state");
  renderStateBanner(stateEl, "loading", "Loading incidents…");
  try {
    const data = await fetchJson("/api/incidents");
    state.incidents = data.incidents || [];
    renderIncidentsTable();
    return true;
  } catch (err) {
    renderStateBanner(stateEl, "error", `Failed to load incidents: ${err.message}`, loadIncidents);
    return false;
  }
}

// ---------- Sleeping Cells Section ----------
function buildTrafficComparisonSvg(cell) {
  const svgNS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(svgNS, "svg");
  svg.setAttribute("viewBox", "0 0 420 76");
  svg.setAttribute("class", "traffic-svg");
  svg.setAttribute("role", "img");
  svg.setAttribute(
    "aria-label",
    `Day 1 vs Day 2 average traffic for ${cell.cell_id}: Day 1 ${formatMegabytes(cell.day1_average_traffic_bytes)}, Day 2 ${formatMegabytes(cell.day2_average_traffic_bytes)}`,
  );

  const maxVal = Math.max(cell.day1_average_traffic_bytes, cell.day2_average_traffic_bytes, 1);
  const barMaxW = 240;

  const drawRow = (y, label, val, fill) => {
    const txt = document.createElementNS(svgNS, "text");
    txt.setAttribute("x", "10");
    txt.setAttribute("y", String(y + 13));
    txt.setAttribute("fill", "#8b9bb0");
    txt.setAttribute("font-size", "11");
    txt.textContent = label;
    svg.appendChild(txt);

    const track = document.createElementNS(svgNS, "rect");
    track.setAttribute("x", "74");
    track.setAttribute("y", String(y + 2));
    track.setAttribute("width", String(barMaxW));
    track.setAttribute("height", "14");
    track.setAttribute("rx", "3");
    track.setAttribute("fill", "#0d1117");
    svg.appendChild(track);

    const w = Math.max(val > 0 ? 3 : 0, Math.round((val / maxVal) * barMaxW));
    if (w > 0) {
      const bar = document.createElementNS(svgNS, "rect");
      bar.setAttribute("x", "74");
      bar.setAttribute("y", String(y + 2));
      bar.setAttribute("width", String(w));
      bar.setAttribute("height", "14");
      bar.setAttribute("rx", "3");
      bar.setAttribute("fill", fill);
      svg.appendChild(bar);
    }

    const valTxt = document.createElementNS(svgNS, "text");
    valTxt.setAttribute("x", "322");
    valTxt.setAttribute("y", String(y + 13));
    valTxt.setAttribute("fill", "#e6edf3");
    valTxt.setAttribute("font-size", "11");
    valTxt.textContent = formatMegabytes(val);
    svg.appendChild(valTxt);
  };

  drawRow(12, "Day 1 Avg", cell.day1_average_traffic_bytes, "#3b82f6");
  drawRow(42, "Day 2 Avg", cell.day2_average_traffic_bytes, "#f59e0b");
  return svg;
}

function renderSleepingCells() {
  const grid = document.getElementById("sleeping-grid");
  const stateEl = document.getElementById("sleeping-state");
  clearElement(grid);

  if (state.sleepingCells.length === 0) {
    renderStateBanner(stateEl, "empty", "No confirmed sleeping cells detected.");
    return;
  }
  clearElement(stateEl);

  for (const sc of state.sleepingCells) {
    const card = document.createElement("article");
    card.className = "sleeping-card";

    const head = document.createElement("div");
    head.className = "sleeping-card-head";

    const titleWrap = document.createElement("div");
    const h3 = document.createElement("h3");
    h3.className = "sleeping-title tabular";
    h3.textContent = `${sc.cell_id} (Site ${sc.site_id})`;
    const meta = document.createElement("div");
    meta.className = "sleeping-meta tabular";
    meta.textContent = `${formatIst(sc.first_start)} — ${formatIst(sc.last_end)} | Total sleeping: ${formatDuration(sc.total_sleeping_minutes)} (${sc.total_sleeping_slots} slots across ${sc.window_count} window(s))`;
    titleWrap.appendChild(h3);
    titleWrap.appendChild(meta);

    const locateBtn = document.createElement("button");
    locateBtn.type = "button";
    locateBtn.className = "btn-secondary";
    locateBtn.textContent = "Locate in Matrix";
    locateBtn.addEventListener("click", () => {
      focusHeatmapOnCellAndInterval(
        sc.cell_id,
        sc.first_start,
        sc.last_end,
        `Sleeping cell ${sc.cell_id} (${sc.window_count} window(s))`,
      );
    });

    head.appendChild(titleWrap);
    head.appendChild(locateBtn);
    card.appendChild(head);

    card.appendChild(buildTrafficComparisonSvg(sc));

    const statsRow = document.createElement("div");
    statsRow.className = "sleeping-metrics-row";

    const addMiniStat = (label, value) => {
      const box = document.createElement("div");
      box.className = "mini-stat";
      const lbl = document.createElement("span");
      lbl.className = "mini-stat-label";
      lbl.textContent = label;
      const val = document.createElement("span");
      val.className = "mini-stat-val tabular";
      val.textContent = value;
      box.appendChild(lbl);
      box.appendChild(val);
      statsRow.appendChild(box);
    };

    addMiniStat("Traffic Drop Ratio", `${(sc.traffic_ratio * 100).toFixed(2)}%`);
    addMiniStat("RRC Conn (D1 → D2)", `${intFormatter.format(sc.rrc_conn_day1_total)} → ${intFormatter.format(sc.rrc_conn_day2_total)}`);
    addMiniStat("Call Attempts (D1 → D2)", `${intFormatter.format(sc.call_attempts_day1_total)} → ${intFormatter.format(sc.call_attempts_day2_total)}`);
    card.appendChild(statsRow);

    const winWrap = document.createElement("div");
    winWrap.className = "window-list";
    for (const win of sc.windows) {
      const wBtn = document.createElement("button");
      wBtn.type = "button";
      wBtn.className = "cell-chip tabular";
      wBtn.textContent = `${formatIstShort(win.start)}–${formatIstShort(win.end)} IST (${win.duration_minutes}m)`;
      wBtn.title = "Jump to this sleeping window in matrix";
      wBtn.addEventListener("click", () => {
        focusHeatmapOnCellAndInterval(
          sc.cell_id,
          win.start,
          win.end,
          `Sleeping window ${sc.cell_id} (${win.consecutive_slots} slots)`,
        );
      });
      winWrap.appendChild(wBtn);
    }
    card.appendChild(winWrap);

    const peerUl = document.createElement("ul");
    peerUl.className = "peer-list tabular";
    for (const peer of sc.peers) {
      const li = document.createElement("li");
      li.textContent = `Peer ${peer.cell_id}: avg ${formatMegabytes(peer.avg_traffic_bytes)}/slot (${peer.is_active ? "active" : "quiet"}, ${peer.valid_slots} slots)`;
      peerUl.appendChild(li);
    }
    card.appendChild(peerUl);

    const reasonP = document.createElement("p");
    reasonP.className = "sleeping-reason";
    reasonP.textContent = sc.reason;
    card.appendChild(reasonP);

    grid.appendChild(card);
  }
}

async function loadSleepingCells() {
  const stateEl = document.getElementById("sleeping-state");
  renderStateBanner(stateEl, "loading", "Loading sleeping-cell diagnostics…");
  try {
    const data = await fetchJson("/api/sleeping-cells");
    state.sleepingCells = data.cells || [];
    renderSleepingCells();
    return true;
  } catch (err) {
    renderStateBanner(stateEl, "error", `Failed to load sleeping cells: ${err.message}`, loadSleepingCells);
    return false;
  }
}

// ---------- Data Gaps Section ----------
function renderDataGaps() {
  const tbody = document.getElementById("gaps-tbody");
  const stateEl = document.getElementById("gaps-state");
  clearElement(tbody);

  if (state.dataGaps.length === 0) {
    renderStateBanner(stateEl, "empty", "No site-wide telemetry gaps detected.");
    return;
  }
  clearElement(stateEl);

  for (const gap of state.dataGaps) {
    const tr = document.createElement("tr");

    const tdSite = document.createElement("td");
    tdSite.className = "tabular";
    tdSite.textContent = gap.site_id;
    tr.appendChild(tdSite);

    const tdStart = document.createElement("td");
    tdStart.className = "tabular";
    tdStart.textContent = formatIst(gap.start_ts);
    tr.appendChild(tdStart);

    const tdEnd = document.createElement("td");
    tdEnd.className = "tabular";
    tdEnd.textContent = formatIst(gap.end_ts);
    tr.appendChild(tdEnd);

    const tdSlots = document.createElement("td");
    tdSlots.className = "tabular";
    tdSlots.textContent = intFormatter.format(gap.missing_slots);
    tr.appendChild(tdSlots);

    const tdDur = document.createElement("td");
    tdDur.className = "tabular";
    tdDur.textContent = formatDuration(gap.duration_minutes);
    tr.appendChild(tdDur);

    const tdLabel = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = "badge badge-gap";
    badge.textContent = gap.label;
    tdLabel.appendChild(badge);
    tr.appendChild(tdLabel);

    const tdNav = document.createElement("td");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn-table";
    btn.textContent = "Inspect Gap";
    btn.addEventListener("click", () => {
      if (!state.heatmap) return;
      const firstSiteCell = state.heatmap.rows.find((r) => r.site_id === gap.site_id);
      if (firstSiteCell) {
        focusHeatmapOnCellAndInterval(
          firstSiteCell.cell_id,
          gap.start_ts,
          gap.end_ts,
          `Site ${gap.site_id}: ${gap.label}`,
        );
      }
    });
    tdNav.appendChild(btn);
    tr.appendChild(tdNav);

    tbody.appendChild(tr);
  }
}

async function loadDataGaps() {
  const stateEl = document.getElementById("gaps-state");
  renderStateBanner(stateEl, "loading", "Scanning site telemetry gaps…");
  try {
    const data = await fetchJson("/api/data-gaps");
    state.dataGaps = data.gaps || [];
    renderDataGaps();
    return true;
  } catch (err) {
    renderStateBanner(stateEl, "error", `Failed to load data gaps: ${err.message}`, loadDataGaps);
    return false;
  }
}

// ---------- Heatmap Canvas ----------
function buildOffscreenMatrix(heatmap) {
  const width = heatmap.slot_count * CELL_W;
  const height = heatmap.cell_count * ROW_H;
  const offscreen = document.createElement("canvas");
  offscreen.width = width;
  offscreen.height = height;
  const ctx = offscreen.getContext("2d");

  let prevSite = null;
  for (let r = 0; r < heatmap.cell_count; r++) {
    const row = heatmap.rows[r];
    const y = r * ROW_H;
    const statuses = row.statuses;

    for (let c = 0; c < heatmap.slot_count; c++) {
      const code = statuses.charCodeAt(c) - 48;
      drawStatusTile(ctx, code, c * CELL_W, y, CELL_W, ROW_H - 1);
    }

    if (prevSite !== null && row.site_id !== prevSite) {
      ctx.fillStyle = "#090c10";
      ctx.fillRect(0, y - 1, width, 2);
    }
    prevSite = row.site_id;
  }
  return offscreen;
}

function drawTimeAxis(heatmap) {
  const canvas = document.getElementById("heatmap-time-axis");
  const dpr = window.devicePixelRatio || 1;
  const width = heatmap.slot_count * CELL_W;
  canvas.width = width * dpr;
  canvas.height = AXIS_H * dpr;
  canvas.style.width = `${width}px`;
  canvas.style.height = `${AXIS_H}px`;

  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.fillStyle = "#1c2430";
  ctx.fillRect(0, 0, width, AXIS_H);

  ctx.font = "11px 'Segoe UI', system-ui, sans-serif";
  ctx.textBaseline = "middle";

  // Tick every 12 slots = 1 hour
  for (let c = 0; c < heatmap.slot_count; c += 12) {
    const x = c * CELL_W;
    ctx.strokeStyle = "#3c4b60";
    ctx.beginPath();
    ctx.moveTo(x + 0.5, AXIS_H - 9);
    ctx.lineTo(x + 0.5, AXIS_H);
    ctx.stroke();

    ctx.fillStyle = "#cbd5e1";
    const label = formatIst(heatmap.time_axis[c]).replace(" IST", "");
    ctx.fillText(label, x + 4, 15);
  }
}

function drawRowLabels(heatmap) {
  const canvas = document.getElementById("heatmap-row-labels");
  const dpr = window.devicePixelRatio || 1;
  const height = heatmap.cell_count * ROW_H;
  canvas.width = LABEL_W * dpr;
  canvas.height = height * dpr;
  canvas.style.width = `${LABEL_W}px`;
  canvas.style.height = `${height}px`;

  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.fillStyle = "#151b23";
  ctx.fillRect(0, 0, LABEL_W, height);

  ctx.font = "10.5px 'Segoe UI', system-ui, sans-serif";
  ctx.textBaseline = "middle";

  let prevSite = null;
  for (let r = 0; r < heatmap.cell_count; r++) {
    const row = heatmap.rows[r];
    const y = r * ROW_H;
    const isNewSite = row.site_id !== prevSite;

    if (isNewSite && prevSite !== null) {
      ctx.strokeStyle = "#3c4b60";
      ctx.beginPath();
      ctx.moveTo(0, y + 0.5);
      ctx.lineTo(LABEL_W, y + 0.5);
      ctx.stroke();
    }

    if (state.selection && state.selection.cellId === row.cell_id) {
      ctx.fillStyle = "rgba(88, 166, 255, 0.22)";
      ctx.fillRect(0, y, LABEL_W, ROW_H);
    }

    if (isNewSite) {
      ctx.fillStyle = "#93c5fd";
      ctx.fillText(row.site_id, 8, y + ROW_H / 2);
    }

    ctx.fillStyle = state.selection && state.selection.cellId === row.cell_id ? "#ffffff" : "#cbd5e1";
    ctx.fillText(`${row.cell_id} (${row.band_mhz})`, 66, y + ROW_H / 2);
    prevSite = row.site_id;
  }
}

function renderHeatmapOverlay() {
  const heatmap = state.heatmap;
  if (!heatmap || !baseMatrixCanvas) return;

  const canvas = document.getElementById("heatmap-canvas");
  const dpr = window.devicePixelRatio || 1;
  const width = heatmap.slot_count * CELL_W;
  const height = heatmap.cell_count * ROW_H;

  if (canvas.width !== width * dpr || canvas.height !== height * dpr) {
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
  }

  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.drawImage(baseMatrixCanvas, 0, 0);

  if (state.selection) {
    const rowIdx = heatmap.rows.findIndex((r) => r.cell_id === state.selection.cellId);
    if (rowIdx !== -1) {
      const y = rowIdx * ROW_H;
      const startCol = Math.max(0, state.selection.startSlot);
      const endCol = Math.min(heatmap.slot_count - 1, state.selection.endSlot);
      const x = startCol * CELL_W;
      const w = Math.max(CELL_W, (endCol - startCol + 1) * CELL_W);

      // Subtle row guide and bright highlight box around target window
      ctx.fillStyle = "rgba(255, 255, 255, 0.14)";
      ctx.fillRect(0, y, width, ROW_H);
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.strokeRect(x - 1, y - 1, w + 2, ROW_H + 2);
    }
  }
}

function renderHeatmap() {
  const heatmap = state.heatmap;
  const stateEl = document.getElementById("heatmap-state");
  const dimEl = document.getElementById("heatmap-dimensions");
  if (!heatmap) return;

  dimEl.textContent = `${intFormatter.format(heatmap.cell_count)} cells × ${intFormatter.format(heatmap.slot_count)} five-minute slots (${heatmap.dimensions_valid ? "480 × 576 verified" : "partial dataset"})`;

  if (heatmap.cell_count === 0 || heatmap.slot_count === 0) {
    renderStateBanner(stateEl, "empty", "No readings available to draw the heatmap.");
    return;
  }
  clearElement(stateEl);

  const inner = document.getElementById("heatmap-inner");
  inner.style.width = `${LABEL_W + heatmap.slot_count * CELL_W}px`;
  inner.style.height = `${AXIS_H + heatmap.cell_count * ROW_H}px`;

  baseMatrixCanvas = buildOffscreenMatrix(heatmap);
  drawTimeAxis(heatmap);
  drawRowLabels(heatmap);
  renderHeatmapOverlay();
}

function findSlotIndexAtOrAfter(timeAxis, isoTs) {
  if (!timeAxis || timeAxis.length === 0) return 0;
  const target = new Date(isoTs).getTime();
  for (let i = 0; i < timeAxis.length; i++) {
    if (new Date(timeAxis[i]).getTime() >= target) return i;
  }
  return timeAxis.length - 1;
}

function focusHeatmapOnCellAndInterval(cellId, startIso, endIso, label) {
  const heatmap = state.heatmap;
  if (!heatmap || heatmap.slot_count === 0) return;

  const rowIdx = heatmap.rows.findIndex((r) => r.cell_id === cellId);
  if (rowIdx === -1) return;

  const startSlot = findSlotIndexAtOrAfter(heatmap.time_axis, startIso);
  let endSlot = startSlot;
  if (endIso) {
    const endMs = new Date(endIso).getTime();
    for (let i = startSlot; i < heatmap.time_axis.length; i++) {
      if (new Date(heatmap.time_axis[i]).getTime() < endMs) {
        endSlot = i;
      } else {
        break;
      }
    }
  }

  state.selection = { cellId, startSlot, endSlot, label };
  drawRowLabels(heatmap);
  renderHeatmapOverlay();

  const banner = document.getElementById("heatmap-selection-banner");
  banner.hidden = false;
  banner.textContent = `Selected: ${label} — ${formatIst(startIso)} to ${formatIst(endIso || startIso)}`;
  document.getElementById("heatmap-clear-btn").hidden = false;

  const scrollBehavior = getScrollBehavior();
  const section = document.getElementById("heatmap-section");
  section.scrollIntoView({ behavior: scrollBehavior, block: "nearest" });

  const viewport = document.getElementById("heatmap-viewport");
  const targetLeft = Math.max(0, startSlot * CELL_W - Math.floor(viewport.clientWidth * 0.25));
  const targetTop = Math.max(0, rowIdx * ROW_H - Math.floor(viewport.clientHeight * 0.35));
  viewport.scrollTo({ left: targetLeft, top: targetTop, behavior: scrollBehavior });
}

function clearHeatmapSelection() {
  state.selection = null;
  document.getElementById("heatmap-selection-banner").hidden = true;
  document.getElementById("heatmap-clear-btn").hidden = true;
  if (state.heatmap) {
    drawRowLabels(state.heatmap);
    renderHeatmapOverlay();
  }
}

function locateCellOrSiteFromInput() {
  const q = document.getElementById("heatmap-search").value.trim().toLowerCase();
  if (!q || !state.heatmap) return;
  const match =
    state.heatmap.rows.find((r) => r.cell_id.toLowerCase() === q) ||
    state.heatmap.rows.find((r) => r.cell_id.toLowerCase().includes(q) || r.site_id.toLowerCase().includes(q));
  if (match) {
    const firstTs = state.heatmap.time_axis[0];
    focusHeatmapOnCellAndInterval(match.cell_id, firstTs, firstTs, `Located ${match.cell_id} (Site ${match.site_id})`);
  }
}

function setupHeatmapHoverTooltip() {
  const canvas = document.getElementById("heatmap-canvas");
  const tooltip = document.getElementById("heatmap-tooltip");

  canvas.addEventListener("mousemove", (event) => {
    const heatmap = state.heatmap;
    if (!heatmap || heatmap.slot_count === 0) return;

    const rect = canvas.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    const col = Math.floor(x / CELL_W);
    const rowIdx = Math.floor(y / ROW_H);

    if (col < 0 || col >= heatmap.slot_count || rowIdx < 0 || rowIdx >= heatmap.cell_count) {
      tooltip.hidden = true;
      return;
    }

    const row = heatmap.rows[rowIdx];
    const code = row.statuses.charCodeAt(col) - 48;
    const statusInfo = STATUS_META[code] || STATUS_META[0];
    const slotIso = heatmap.time_axis[col];

    clearElement(tooltip);
    const title = document.createElement("div");
    title.className = "tooltip-title tabular";
    title.textContent = `${row.cell_id} | Site ${row.site_id} (${row.vendor}, ${row.band_mhz} MHz)`;
    tooltip.appendChild(title);

    const timeLine = document.createElement("div");
    timeLine.className = "tooltip-line tabular";
    timeLine.textContent = `Time: ${formatIst(slotIso)}`;
    tooltip.appendChild(timeLine);

    const statusLine = document.createElement("div");
    statusLine.className = "tooltip-line";
    statusLine.textContent = `Status: ${statusInfo.name}`;
    tooltip.appendChild(statusLine);

    if (code === 2 || code === 3) {
      const inc = state.incidents.find(
        (i) =>
          i.site_id === row.site_id &&
          i.affected_cells.includes(row.cell_id) &&
          slotIso >= i.start_ts &&
          slotIso < i.end_ts,
      );
      if (inc) {
        const incLine = document.createElement("div");
        incLine.className = "tooltip-line";
        incLine.textContent = `Incident: ${inc.reason}`;
        tooltip.appendChild(incLine);
      }
    } else if (code === 4) {
      const sc = state.sleepingCells.find((s) => s.cell_id === row.cell_id);
      if (sc) {
        const scLine = document.createElement("div");
        scLine.className = "tooltip-line tabular";
        scLine.textContent = `Sleeping evidence: Day1 avg ${formatMegabytes(sc.day1_average_traffic_bytes)} → Day2 avg ${formatMegabytes(sc.day2_average_traffic_bytes)}`;
        tooltip.appendChild(scLine);
      }
    } else if (code === 0) {
      const gapLine = document.createElement("div");
      gapLine.className = "tooltip-line";
      gapLine.textContent = "No reading in slot (not counted as outage)";
      tooltip.appendChild(gapLine);
    }

    tooltip.hidden = false;
    tooltip.style.left = `${Math.min(window.innerWidth - 335, event.clientX + 14)}px`;
    tooltip.style.top = `${Math.min(window.innerHeight - 130, event.clientY + 14)}px`;
  });

  canvas.addEventListener("mouseleave", () => {
    tooltip.hidden = true;
  });
}

async function loadHeatmap() {
  const stateEl = document.getElementById("heatmap-state");
  renderStateBanner(stateEl, "loading", "Loading 480 × 576 network matrix…");
  try {
    const data = await fetchJson("/api/heatmap");
    state.heatmap = data;
    renderHeatmap();
    return true;
  } catch (err) {
    renderStateBanner(stateEl, "error", `Failed to load heatmap: ${err.message}`, loadHeatmap);
    return false;
  }
}

// ---------- Bootstrap ----------
async function loadAllData() {
  const statusEl = document.getElementById("global-status");
  const refreshBtn = document.getElementById("refresh-all-btn");
  refreshBtn.disabled = true;
  refreshBtn.textContent = "Reloading…";
  statusEl.className = "status-pill status-loading";
  statusEl.textContent = "Loading data…";

  try {
    const results = await Promise.all([
      loadSummary(),
      loadIncidents(),
      loadSleepingCells(),
      loadDataGaps(),
      loadHeatmap(),
    ]);

    const okCount = results.filter(Boolean).length;
    if (okCount === results.length) {
      statusEl.className = "status-pill status-ready";
      statusEl.textContent = "Dataset loaded (5/5 endpoints)";
    } else if (okCount > 0) {
      statusEl.className = "status-pill status-warn";
      statusEl.textContent = `Partial load (${okCount}/${results.length} endpoints)`;
    } else {
      statusEl.className = "status-pill status-error";
      statusEl.textContent = "API unavailable";
    }
  } finally {
    refreshBtn.disabled = false;
    refreshBtn.textContent = "Reload Data";
  }
}

function initConsole() {
  renderLegendSwatches();
  setupHeatmapHoverTooltip();

  document.getElementById("refresh-all-btn").addEventListener("click", loadAllData);
  document.getElementById("incident-filter-class").addEventListener("change", renderIncidentsTable);
  document.getElementById("incident-sort").addEventListener("change", renderIncidentsTable);
  document.getElementById("incident-search").addEventListener("input", renderIncidentsTable);
  document.getElementById("heatmap-clear-btn").addEventListener("click", clearHeatmapSelection);
  document.getElementById("heatmap-jump-btn").addEventListener("click", locateCellOrSiteFromInput);
  document.getElementById("heatmap-search").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      locateCellOrSiteFromInput();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && state.selection) {
      clearHeatmapSelection();
    }
  });

  let resizeRaf = 0;
  window.addEventListener("resize", () => {
    if (resizeRaf) cancelAnimationFrame(resizeRaf);
    resizeRaf = requestAnimationFrame(() => {
      renderLegendSwatches();
      if (state.heatmap && state.heatmap.slot_count > 0) {
        drawTimeAxis(state.heatmap);
        drawRowLabels(state.heatmap);
        renderHeatmapOverlay();
      }
    });
  });

  loadAllData();
}

document.addEventListener("DOMContentLoaded", initConsole);
