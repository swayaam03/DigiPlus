"use strict";

const IST_TIMEZONE = "Asia/Kolkata";
const SVG_NS = "http://www.w3.org/2000/svg";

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

const ROUTE_TITLES = {
  overview: "Overview — DigiPlus RAN Analytics",
  analytics: "Analytics — DigiPlus RAN Analytics",
  incidents: "Incidents — DigiPlus RAN Analytics",
  "sleeping-cells": "Sleeping Cells — DigiPlus RAN Analytics",
  heatmap: "Heatmap — DigiPlus RAN Analytics",
  "data-gaps": "Data Gaps — DigiPlus RAN Analytics",
  workers: "Workers — DigiPlus RAN Analytics",
};

const VALID_ROUTES = Object.keys(ROUTE_TITLES);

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

function formatBytesToGb(bytes) {
  return `${decimalFormatter.format(bytes / 1_000_000_000)}\u00A0GB`;
}

function getScrollBehavior() {
  if (typeof window.matchMedia === "function") {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
  }
  return "auto";
}

function clearElement(el) {
  if (!el) return;
  while (el.firstChild) {
    el.removeChild(el.firstChild);
  }
}

function svgEl(tag, attrs) {
  const node = document.createElementNS(SVG_NS, tag);
  if (attrs) {
    for (const [key, val] of Object.entries(attrs)) {
      node.setAttribute(key, String(val));
    }
  }
  return node;
}

function renderStateBanner(container, type, message, onRetry) {
  if (!container) return;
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
  route: "overview",
  workerNumber: null,
  summary: null,
  analytics: null,
  incidents: [],
  sleepingCells: [],
  dataGaps: [],
  dataGapsMeta: { total_gaps: 0, total_missing_slots: 0 },
  heatmap: null,
  workersData: null,
  selection: null,
  endpointErrors: 0,
};

// ---------- Router & Animated Navigation Pill ----------
function parseHash(hashStr) {
  const raw = (hashStr || "").replace(/^#\/?/, "").trim().toLowerCase();
  if (!raw) return { route: "overview", workerNumber: null };

  const parts = raw.split("/").filter(Boolean);
  const head = parts[0];
  if (head === "workers") {
    const maybeNum = parts[1] ? Number.parseInt(parts[1], 10) : NaN;
    return {
      route: "workers",
      workerNumber: Number.isFinite(maybeNum) && maybeNum >= 1 ? maybeNum : null,
    };
  }
  if (VALID_ROUTES.includes(head)) {
    return { route: head, workerNumber: null };
  }
  return { route: "overview", workerNumber: null };
}

function positionNavPill(activeLink) {
  const pill = document.getElementById("nav-pill-indicator");
  const track = document.getElementById("nav-track");
  if (!pill || !track || !activeLink) return;

  const width = activeLink.offsetWidth || 0;
  const left = activeLink.offsetLeft || 0;
  if (width <= 0) {
    pill.style.opacity = "0";
    return;
  }
  pill.style.opacity = "1";
  pill.style.width = `${width}px`;
  pill.style.transform = `translateX(${left}px)`;
}

function applyRoute(route, workerNumber, options = {}) {
  const targetRoute = VALID_ROUTES.includes(route) ? route : "overview";
  state.route = targetRoute;
  state.workerNumber = targetRoute === "workers" ? workerNumber : null;

  const targetHash =
    targetRoute === "workers" && state.workerNumber != null
      ? `#/workers/${state.workerNumber}`
      : `#/${targetRoute}`;

  if (options.updateHash && window.location.hash !== targetHash) {
    window.location.hash = targetHash;
  }

  document.querySelectorAll(".page-view").forEach((section) => {
    const isMatch = section.dataset.page === targetRoute;
    section.hidden = !isMatch;
    section.classList.toggle("is-active", isMatch);
  });

  let activeLink = null;
  document.querySelectorAll(".nav-link").forEach((link) => {
    const isMatch = link.dataset.route === targetRoute;
    link.classList.toggle("is-active", isMatch);
    if (isMatch) {
      link.setAttribute("aria-current", "page");
      activeLink = link;
    } else {
      link.removeAttribute("aria-current");
    }
  });

  positionNavPill(activeLink);

  if (targetRoute === "workers" && state.workerNumber != null) {
    document.title = `Worker ${state.workerNumber} — DigiPlus RAN Analytics`;
  } else {
    document.title = ROUTE_TITLES[targetRoute] || "DigiPlus RAN Analytics";
  }

  if (targetRoute === "workers" && state.workersData) {
    renderWorkers();
  }
  if (targetRoute === "heatmap" && state.heatmap) {
    renderHeatmap();
  }
}

// ---------- Canvas Matrix Constants & Styles (Light-Mode High Contrast) ----------
const CELL_W = 5;
const ROW_H = 12;
const LABEL_W = 164;
const AXIS_H = 36;

const STATUS_META = {
  0: { name: "Missing (no reading)", fill: "#E5E7EB", stroke: "#9CA3AF" },
  1: { name: "Up", fill: "#10B981", stroke: null },
  2: { name: "Down (avail_sec = 0)", fill: "#DC2626", stroke: "#FFFFFF" },
  3: { name: "Planned Maintenance", fill: "#4F46E5", stroke: "#E0E7FF" },
  4: { name: "Sleeping Cell", fill: "#F59E0B", stroke: "#141124" },
};

let baseMatrixCanvas = null;

function drawStatusTile(ctx, code, x, y, w, h) {
  const meta = STATUS_META[code] || STATUS_META[0];
  ctx.fillStyle = meta.fill;
  ctx.fillRect(x, y, w, h);

  if (code === 2) {
    ctx.strokeStyle = meta.stroke;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x + 0.5, y + 0.5);
    ctx.lineTo(x + w - 0.5, y + h - 0.5);
    ctx.moveTo(x + w - 0.5, y + 0.5);
    ctx.lineTo(x + 0.5, y + h - 0.5);
    ctx.stroke();
  } else if (code === 3) {
    ctx.strokeStyle = meta.stroke;
    ctx.lineWidth = 1.1;
    ctx.beginPath();
    ctx.moveTo(x, y + h);
    ctx.lineTo(x + w, y);
    ctx.stroke();
  } else if (code === 4) {
    ctx.fillStyle = meta.stroke;
    ctx.fillRect(x + Math.floor(w / 2) - 1, y + 2, 2, 2);
    ctx.fillRect(x + Math.floor(w / 2) - 1, y + h - 4, 2, 2);
  } else if (code === 0) {
    ctx.strokeStyle = meta.stroke;
    ctx.lineWidth = 0.9;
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
    if (!ctx) return;
    ctx.scale(dpr, dpr);
    for (let sx = 0; sx < cssW; sx += 6) {
      drawStatusTile(ctx, code, sx, 0, Math.min(6, cssW - sx), cssH);
    }
  });
}

// ---------- SVG Charts (Safe DOM Node Construction) ----------
function renderHourlyTrafficChart(container, series, heightPx = 220) {
  if (!container) return;
  clearElement(container);
  if (!series || series.length === 0) {
    renderStateBanner(container, "empty", "No hourly traffic readings available.");
    return;
  }

  const width = 760;
  const height = heightPx;
  const padL = 48;
  const padR = 16;
  const padT = 16;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const maxGb = Math.max(1, ...series.map((p) => p.traffic_gb));

  const svg = svgEl("svg", {
    viewBox: `0 0 ${width} ${height}`,
    class: "chart-svg",
    role: "img",
    "aria-label": "Hourly network download traffic chart in gigabytes",
  });

  // Soft horizontal grid lines
  for (let i = 0; i <= 4; i++) {
    const ratio = i / 4;
    const y = padT + plotH - ratio * plotH;
    svg.appendChild(
      svgEl("line", {
        x1: padL,
        y1: y,
        x2: width - padR,
        y2: y,
        stroke: "#E7E5F2",
        "stroke-width": 1,
      }),
    );
    const label = svgEl("text", {
      x: padL - 8,
      y: y + 4,
      "text-anchor": "end",
      fill: "#76708E",
      "font-size": 10.5,
      class: "tabular",
    });
    label.textContent = decimalFormatter.format(maxGb * ratio);
    svg.appendChild(label);
  }

  const step = plotW / series.length;
  const barW = Math.max(4, step * 0.68);
  const gap = (step - barW) / 2;

  series.forEach((point, idx) => {
    const barH = Math.max(2, (point.traffic_gb / maxGb) * plotH);
    const x = padL + idx * step + gap;
    const y = padT + plotH - barH;
    const rect = svgEl("rect", {
      x: x.toFixed(2),
      y: y.toFixed(2),
      width: barW.toFixed(2),
      height: barH.toFixed(2),
      rx: Math.min(4, barW / 2).toFixed(2),
      fill: idx >= Math.floor(series.length / 2) ? "#6D28D9" : "#8B5CF6",
    });
    const title = svgEl("title");
    title.textContent = `${formatIst(point.hour_utc)}: ${decimalFormatter.format(point.traffic_gb)} GB (${intFormatter.format(point.reading_count)} readings, ${point.down_slots} down slots)`;
    rect.appendChild(title);
    svg.appendChild(rect);

    if (idx === 0 || idx === series.length - 1 || idx % 8 === 0) {
      const xLbl = svgEl("text", {
        x: (x + barW / 2).toFixed(2),
        y: height - 10,
        "text-anchor": "middle",
        fill: "#76708E",
        "font-size": 10,
        class: "tabular",
      });
      xLbl.textContent = formatIstShort(point.hour_utc);
      svg.appendChild(xLbl);
    }
  });

  container.appendChild(svg);
}

function renderHourlyPrbChart(container, series) {
  if (!container) return;
  clearElement(container);
  const valid = (series || []).filter((p) => p.mean_prb != null);
  if (valid.length === 0) {
    renderStateBanner(container, "empty", "No non-empty PRB readings available.");
    return;
  }

  const width = 760;
  const height = 220;
  const padL = 44;
  const padR = 16;
  const padT = 18;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const maxPrb = Math.min(100, Math.max(60, Math.ceil(Math.max(...valid.map((p) => p.mean_prb)) / 10) * 10));

  const svg = svgEl("svg", {
    viewBox: `0 0 ${width} ${height}`,
    class: "chart-svg",
    role: "img",
    "aria-label": "Hourly mean PRB utilization trend chart",
  });

  for (let i = 0; i <= 4; i++) {
    const ratio = i / 4;
    const y = padT + plotH - ratio * plotH;
    svg.appendChild(
      svgEl("line", {
        x1: padL,
        y1: y,
        x2: width - padR,
        y2: y,
        stroke: "#E7E5F2",
        "stroke-width": 1,
      }),
    );
    const label = svgEl("text", {
      x: padL - 8,
      y: y + 4,
      "text-anchor": "end",
      fill: "#76708E",
      "font-size": 10.5,
      class: "tabular",
    });
    label.textContent = `${Math.round(maxPrb * ratio)}%`;
    svg.appendChild(label);
  }

  const points = valid.map((p, idx) => {
    const x = padL + (valid.length === 1 ? plotW / 2 : (idx / (valid.length - 1)) * plotW);
    const y = padT + plotH - (p.mean_prb / maxPrb) * plotH;
    return { x, y, p };
  });

  const baselineY = padT + plotH;
  const areaD = [
    `M ${points[0].x.toFixed(2)} ${baselineY}`,
    ...points.map((pt) => `L ${pt.x.toFixed(2)} ${pt.y.toFixed(2)}`),
    `L ${points[points.length - 1].x.toFixed(2)} ${baselineY}`,
    "Z",
  ].join(" ");
  svg.appendChild(svgEl("path", { d: areaD, fill: "rgba(236, 72, 153, 0.14)" }));

  const lineD = points
    .map((pt, i) => `${i === 0 ? "M" : "L"} ${pt.x.toFixed(2)} ${pt.y.toFixed(2)}`)
    .join(" ");
  svg.appendChild(
    svgEl("path", {
      d: lineD,
      fill: "none",
      stroke: "#EC4899",
      "stroke-width": 2.4,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
    }),
  );

  points.forEach((pt, idx) => {
    const dot = svgEl("circle", {
      cx: pt.x.toFixed(2),
      cy: pt.y.toFixed(2),
      r: 3.2,
      fill: "#6D28D9",
      stroke: "#FFFFFF",
      "stroke-width": 1.2,
    });
    const title = svgEl("title");
    title.textContent = `${formatIst(pt.p.hour_utc)}: ${decimalFormatter.format(pt.p.mean_prb)}% Mean PRB`;
    dot.appendChild(title);
    svg.appendChild(dot);

    if (idx === 0 || idx === points.length - 1 || idx % 8 === 0) {
      const xLbl = svgEl("text", {
        x: pt.x.toFixed(2),
        y: height - 10,
        "text-anchor": "middle",
        fill: "#76708E",
        "font-size": 10,
        class: "tabular",
      });
      xLbl.textContent = formatIstShort(pt.p.hour_utc);
      svg.appendChild(xLbl);
    }
  });

  container.appendChild(svg);
}

function renderVendorGroupedChart(container, vendors) {
  if (!container) return;
  clearElement(container);
  if (!vendors || vendors.length === 0) {
    renderStateBanner(container, "empty", "No vendor readings stored.");
    return;
  }

  const legend = document.createElement("div");
  legend.className = "chart-legend";
  const l1 = document.createElement("span");
  const d1 = document.createElement("span");
  d1.className = "legend-dot legend-dot-purple";
  l1.appendChild(d1);
  l1.appendChild(document.createTextNode("Traffic (GB)"));
  const l2 = document.createElement("span");
  const d2 = document.createElement("span");
  d2.className = "legend-dot legend-dot-pink";
  l2.appendChild(d2);
  l2.appendChild(document.createTextNode("Mean PRB (%)"));
  legend.appendChild(l1);
  legend.appendChild(l2);
  container.appendChild(legend);

  const width = 560;
  const height = 210;
  const padL = 44;
  const padR = 16;
  const padT = 18;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const maxTraffic = Math.max(1, ...vendors.map((v) => v.traffic_gb));

  const svg = svgEl("svg", {
    viewBox: `0 0 ${width} ${height}`,
    class: "chart-svg",
    role: "img",
    "aria-label": "Traffic and mean PRB comparison by equipment vendor",
  });

  for (let i = 0; i <= 4; i++) {
    const ratio = i / 4;
    const y = padT + plotH - ratio * plotH;
    svg.appendChild(
      svgEl("line", {
        x1: padL,
        y1: y,
        x2: width - padR,
        y2: y,
        stroke: "#E7E5F2",
        "stroke-width": 1,
      }),
    );
  }

  const groupW = plotW / vendors.length;
  vendors.forEach((v, idx) => {
    const cx = padL + idx * groupW + groupW / 2;
    const barW = Math.min(42, groupW * 0.28);

    const tH = Math.max(3, (v.traffic_gb / maxTraffic) * plotH);
    const tRect = svgEl("rect", {
      x: (cx - barW - 4).toFixed(2),
      y: (padT + plotH - tH).toFixed(2),
      width: barW.toFixed(2),
      height: tH.toFixed(2),
      rx: 6,
      fill: "#6D28D9",
    });
    const tTitle = svgEl("title");
    tTitle.textContent = `${v.vendor} Traffic: ${decimalFormatter.format(v.traffic_gb)} GB`;
    tRect.appendChild(tTitle);
    svg.appendChild(tRect);

    const prbPct = v.mean_prb != null ? v.mean_prb : 0;
    const pH = Math.max(3, (prbPct / 100) * plotH);
    const pRect = svgEl("rect", {
      x: (cx + 4).toFixed(2),
      y: (padT + plotH - pH).toFixed(2),
      width: barW.toFixed(2),
      height: pH.toFixed(2),
      rx: 6,
      fill: "#EC4899",
    });
    const pTitle = svgEl("title");
    pTitle.textContent = `${v.vendor} Mean PRB: ${v.mean_prb != null ? decimalFormatter.format(v.mean_prb) + "%" : "N/A"}`;
    pRect.appendChild(pTitle);
    svg.appendChild(pRect);

    const lbl = svgEl("text", {
      x: cx.toFixed(2),
      y: height - 10,
      "text-anchor": "middle",
      fill: "#141124",
      "font-size": 11.5,
      "font-weight": 600,
    });
    lbl.textContent = v.vendor;
    svg.appendChild(lbl);
  });

  container.appendChild(svg);
}

function renderPrbHistogram(container, buckets) {
  if (!container) return;
  clearElement(container);
  if (!buckets || buckets.every((b) => b.count === 0)) {
    renderStateBanner(container, "empty", "No valid PRB values to chart.");
    return;
  }

  const width = 560;
  const height = 225;
  const padL = 52;
  const padR = 14;
  const padT = 18;
  const padB = 38;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const maxCount = Math.max(1, ...buckets.map((b) => b.count));

  const svg = svgEl("svg", {
    viewBox: `0 0 ${width} ${height}`,
    class: "chart-svg",
    role: "img",
    "aria-label": "PRB utilization percentage distribution histogram",
  });

  for (let i = 0; i <= 4; i++) {
    const ratio = i / 4;
    const y = padT + plotH - ratio * plotH;
    svg.appendChild(
      svgEl("line", {
        x1: padL,
        y1: y,
        x2: width - padR,
        y2: y,
        stroke: "#E7E5F2",
        "stroke-width": 1,
      }),
    );
    const lbl = svgEl("text", {
      x: padL - 8,
      y: y + 4,
      "text-anchor": "end",
      fill: "#76708E",
      "font-size": 10,
      class: "tabular",
    });
    lbl.textContent = intFormatter.format(Math.round(maxCount * ratio));
    svg.appendChild(lbl);
  }

  const step = plotW / buckets.length;
  const barW = step * 0.68;

  buckets.forEach((b, idx) => {
    const barH = b.count === 0 ? 0 : Math.max(2, (b.count / maxCount) * plotH);
    const x = padL + idx * step + (step - barW) / 2;
    const y = padT + plotH - barH;
    const rect = svgEl("rect", {
      x: x.toFixed(2),
      y: y.toFixed(2),
      width: barW.toFixed(2),
      height: barH.toFixed(2),
      rx: 6,
      fill: idx >= 8 ? "#EC4899" : "#6D28D9",
    });
    const title = svgEl("title");
    title.textContent = `${b.label}: ${intFormatter.format(b.count)} readings`;
    rect.appendChild(title);
    svg.appendChild(rect);

    const lbl = svgEl("text", {
      x: (x + barW / 2).toFixed(2),
      y: height - 10,
      "text-anchor": "middle",
      fill: "#5E5A75",
      "font-size": 9.5,
      class: "tabular",
    });
    lbl.textContent = `${b.min_pct}–${b.max_pct}`;
    svg.appendChild(lbl);
  });

  container.appendChild(svg);
}

// ---------- Summary & Overview Section ----------
function renderSummaryCards(summary) {
  document.getElementById("kpi-clean-readings").textContent = intFormatter.format(summary.clean_readings);
  document.getElementById("kpi-clean-sub").textContent = `${intFormatter.format(summary.prb_readings_included)} with valid PRB`;

  document.getElementById("kpi-total-traffic").textContent = `${decimalFormatter.format(summary.total_traffic_gb)}\u00A0GB`;
  document.getElementById("kpi-traffic-sub").textContent = `${intFormatter.format(summary.counter_restarts)} counter restarts`;

  document.getElementById("kpi-unplanned").textContent = intFormatter.format(summary.unplanned_incidents);
  document.getElementById("kpi-unplanned-sub").textContent = `${intFormatter.format(summary.total_site_incidents)} total site incidents`;

  document.getElementById("kpi-planned").textContent = intFormatter.format(summary.planned_incidents);
  document.getElementById("kpi-planned-sub").textContent = `${intFormatter.format(summary.cell_incidents_count)} cell-level outages`;

  document.getElementById("kpi-mean-prb").textContent = `${decimalFormatter.format(summary.mean_prb)}%`;
  document.getElementById("kpi-prb-sub").textContent = `${intFormatter.format(summary.decommissioned_cells_count)} decommissioned cells`;

  document.getElementById("kpi-sleeping").textContent = intFormatter.format(summary.sleeping_cells_count);
  document.getElementById("kpi-sleeping-sub").textContent = `${intFormatter.format(summary.sleeping_windows_count)} confirmed windows`;

  if (summary.dataset_start_utc && summary.dataset_end_utc) {
    document.getElementById("dataset-window").textContent =
      `${formatIst(summary.dataset_start_utc)} → ${formatIst(summary.dataset_end_utc)}`;
  } else {
    document.getElementById("dataset-window").textContent = "—";
  }
  document.getElementById("last-updated").textContent = formatIst(summary.last_updated_utc);

  // Sync Incidents & Sleeping-cell page KPI cards
  document.getElementById("inc-total-count").textContent = intFormatter.format(summary.total_site_incidents);
  document.getElementById("inc-unplanned-count").textContent = intFormatter.format(summary.unplanned_incidents);
  document.getElementById("inc-planned-count").textContent = intFormatter.format(summary.planned_incidents);

  document.getElementById("sc-cell-count").textContent = intFormatter.format(summary.sleeping_cells_count);
  document.getElementById("sc-window-count").textContent = intFormatter.format(summary.sleeping_windows_count);
  document.getElementById("sc-near-miss-count").textContent = intFormatter.format(summary.near_miss_windows_count);
}

async function loadSummary() {
  const errSlot = document.getElementById("summary-error-slot");
  clearElement(errSlot);
  try {
    const summary = await fetchJson("/api/summary");
    state.summary = summary;
    renderSummaryCards(summary);
    return true;
  } catch (err) {
    renderStateBanner(errSlot, "error", `GET /api/summary failed: ${err.message}`, loadSummary);
    return false;
  }
}

// ---------- Overview Digest Helpers ----------
function renderOverviewIncidents() {
  const list = document.getElementById("overview-incidents-list");
  const stateEl = document.getElementById("overview-incidents-state");
  clearElement(list);

  if (state.incidents.length === 0) {
    renderStateBanner(stateEl, "empty", "No site incidents recorded.");
    return;
  }
  clearElement(stateEl);

  for (const inc of state.incidents.slice(0, 5)) {
    const row = document.createElement("div");
    row.className = "digest-row";

    const main = document.createElement("div");
    main.className = "digest-row-main";
    const title = document.createElement("span");
    title.className = "digest-row-title tabular";
    title.textContent = `${inc.site_id} (${inc.affected_cells.join(", ")}) — ${formatDuration(inc.duration_minutes)}`;
    main.appendChild(title);

    const sub = document.createElement("span");
    sub.className = "digest-row-sub tabular";
    sub.textContent = `${formatIst(inc.start_ts)} → ${formatIst(inc.end_ts)}`;
    main.appendChild(sub);
    row.appendChild(main);

    const actions = document.createElement("div");
    actions.className = "chip-list";
    const badge = document.createElement("span");
    badge.className = inc.classification === "planned" ? "badge badge-planned" : "badge badge-unplanned";
    badge.textContent = inc.classification === "planned" ? "Planned" : "Unplanned";
    actions.appendChild(badge);

    if (inc.affected_cells.length > 0) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn-table";
      btn.textContent = "Heatmap";
      btn.addEventListener("click", () => {
        navigateToHeatmap(
          inc.affected_cells[0],
          inc.start_ts,
          inc.end_ts,
          `Incident at ${inc.site_id} (${inc.affected_cells[0]})`,
        );
      });
      actions.appendChild(btn);
    }
    row.appendChild(actions);
    list.appendChild(row);
  }
}

function renderOverviewHealth() {
  const list = document.getElementById("overview-sleeping-summary");
  const gapBox = document.getElementById("overview-gaps-summary");
  const stateEl = document.getElementById("overview-health-state");
  clearElement(list);

  if (state.sleepingCells.length === 0) {
    renderStateBanner(stateEl, "empty", "No confirmed sleeping cells detected.");
  } else {
    clearElement(stateEl);
    for (const sc of state.sleepingCells) {
      const row = document.createElement("div");
      row.className = "digest-row";

      const main = document.createElement("div");
      main.className = "digest-row-main";
      const title = document.createElement("span");
      title.className = "digest-row-title tabular";
      title.textContent = `${sc.cell_id} (Site ${sc.site_id}) — ${formatDuration(sc.total_sleeping_minutes)}`;
      main.appendChild(title);

      const sub = document.createElement("span");
      sub.className = "digest-row-sub tabular";
      sub.textContent = `Day 1 ${formatMegabytes(sc.day1_traffic_bytes)} vs Day 2 ${formatMegabytes(sc.day2_traffic_bytes)} (Ratio ${(sc.traffic_ratio * 100).toFixed(2)}%)`;
      main.appendChild(sub);
      row.appendChild(main);

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn-table";
      btn.textContent = "Inspect";
      btn.addEventListener("click", () => {
        const w = sc.windows[0];
        if (w) {
          navigateToHeatmap(sc.cell_id, w.start, w.end, `Sleeping Cell ${sc.cell_id}`);
        }
      });
      row.appendChild(btn);
      list.appendChild(row);
    }
  }

  gapBox.textContent =
    state.dataGaps.length === 0
      ? "Site-wide telemetry continuity: 0 full-site data gaps across all monitored 5-minute intervals."
      : `${intFormatter.format(state.dataGapsMeta.total_gaps)} site-wide gap interval(s) spanning ${intFormatter.format(state.dataGapsMeta.total_missing_slots)} missing slots (No data — not counted as an outage).`;
}

// ---------- Analytics Page ----------
function renderAnalytics() {
  const ana = state.analytics;
  if (!ana) return;

  document.getElementById("ana-traffic-gb").textContent = `${decimalFormatter.format(ana.total_traffic_gb)}\u00A0GB`;
  document.getElementById("ana-mean-prb").textContent = `${decimalFormatter.format(ana.mean_prb)}%`;
  document.getElementById("ana-valid-prb-sub").textContent =
    `${intFormatter.format(ana.valid_prb_count)} valid (${intFormatter.format(ana.empty_prb_count)} blank excluded)`;
  document.getElementById("ana-restarts").textContent = intFormatter.format(ana.counter_restarts);

  const compPct =
    ana.expected_slot_capacity > 0
      ? (ana.clean_readings / ana.expected_slot_capacity) * 100
      : 0;
  document.getElementById("ana-completeness").textContent = `${decimalFormatter.format(compPct)}%`;
  document.getElementById("ana-empty-prb-sub").textContent =
    `${intFormatter.format(ana.clean_readings)} / ${intFormatter.format(ana.expected_slot_capacity)} slots`;

  renderHourlyTrafficChart(document.getElementById("overview-traffic-chart"), ana.hourly_series, 220);
  renderHourlyPrbChart(document.getElementById("overview-prb-chart"), ana.hourly_series);
  renderHourlyTrafficChart(document.getElementById("analytics-hourly-chart"), ana.hourly_series, 260);
  renderVendorGroupedChart(document.getElementById("analytics-vendor-chart"), ana.by_vendor);
  renderPrbHistogram(document.getElementById("analytics-prb-hist"), ana.prb_histogram);

  const vendorStrip = document.getElementById("analytics-vendor-cards");
  clearElement(vendorStrip);
  for (const v of ana.by_vendor) {
    const card = document.createElement("div");
    card.className = "vendor-chip-card";
    const strong = document.createElement("strong");
    strong.textContent = `${v.vendor} (${v.cell_count} cells)`;
    card.appendChild(strong);
    const meta = document.createElement("span");
    meta.className = "tabular";
    meta.textContent = `${decimalFormatter.format(v.traffic_gb)} GB · ${v.mean_prb != null ? decimalFormatter.format(v.mean_prb) + "%" : "—"} PRB`;
    card.appendChild(meta);
    vendorStrip.appendChild(card);
  }

  const restartRow = document.getElementById("analytics-restarts-pills");
  clearElement(restartRow);
  const label = document.createElement("span");
  label.className = "panel-note";
  label.textContent =
    ana.top_restart_cells.length > 0
      ? "Cells with counter restarts:"
      : "No counter restarts detected.";
  restartRow.appendChild(label);

  for (const rc of ana.top_restart_cells) {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "cell-chip tabular";
    chip.textContent = `${rc.cell_id} (×${rc.counter_restarts})`;
    chip.addEventListener("click", () => {
      const firstTs = state.heatmap && state.heatmap.time_axis[0];
      navigateToHeatmap(rc.cell_id, firstTs, firstTs, `Cell ${rc.cell_id} (${rc.counter_restarts} restarts)`);
    });
    restartRow.appendChild(chip);
  }

  renderAnalyticsCellsTable();
}

function renderAnalyticsCellsTable() {
  const tbody = document.getElementById("analytics-cells-tbody");
  if (!tbody || !state.analytics) return;
  clearElement(tbody);

  const q = document.getElementById("analytics-cell-search").value.trim().toLowerCase();
  const vendor = document.getElementById("analytics-vendor-filter").value;
  const sortMode = document.getElementById("analytics-cell-sort").value;

  let rows = state.analytics.cells.filter((cell) => {
    if (vendor !== "all" && cell.vendor !== vendor) return false;
    if (!q) return true;
    return cell.cell_id.toLowerCase().includes(q) || cell.site_id.toLowerCase().includes(q);
  });

  rows = rows.slice().sort((a, b) => {
    if (sortMode === "restarts_desc") return b.counter_restarts - a.counter_restarts || b.traffic_bytes - a.traffic_bytes;
    if (sortMode === "prb_desc") return (b.mean_prb ?? -1) - (a.mean_prb ?? -1);
    if (sortMode === "cell_asc") return a.cell_id.localeCompare(b.cell_id);
    return b.traffic_bytes - a.traffic_bytes || a.cell_id.localeCompare(b.cell_id);
  });

  for (const cell of rows) {
    const tr = document.createElement("tr");
    tr.className = "clickable-row";
    tr.addEventListener("click", () => {
      const firstTs = state.heatmap && state.heatmap.time_axis[0];
      navigateToHeatmap(cell.cell_id, firstTs, firstTs, `${cell.cell_id} (${cell.site_id})`);
    });

    const vals = [
      cell.cell_id,
      cell.site_id,
      cell.vendor,
      `${cell.band_mhz} MHz`,
      decimalFormatter.format(cell.traffic_gb),
      cell.mean_prb != null ? `${decimalFormatter.format(cell.mean_prb)}%` : "—",
      intFormatter.format(cell.reading_count),
      intFormatter.format(cell.counter_restarts),
      intFormatter.format(cell.down_slots),
    ];

    for (const v of vals) {
      const td = document.createElement("td");
      td.className = "tabular";
      td.textContent = v;
      tr.appendChild(td);
    }

    const tdAction = document.createElement("td");
    const locateBtn = document.createElement("button");
    locateBtn.type = "button";
    locateBtn.className = "btn-table";
    locateBtn.textContent = "Heatmap";
    locateBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const firstTs = state.heatmap && state.heatmap.time_axis[0];
      navigateToHeatmap(cell.cell_id, firstTs, firstTs, `${cell.cell_id} (${cell.site_id})`);
    });
    tdAction.appendChild(locateBtn);
    tr.appendChild(tdAction);

    tbody.appendChild(tr);
  }
}

async function loadAnalytics() {
  const anaState = document.getElementById("analytics-state");
  const ovTraffic = document.getElementById("overview-traffic-state");
  const ovPrb = document.getElementById("overview-prb-state");
  renderStateBanner(anaState, "loading", "Loading MongoDB traffic & PRB analytics…");
  clearElement(ovTraffic);
  clearElement(ovPrb);
  try {
    state.analytics = await fetchJson("/api/analytics");
    clearElement(anaState);
    renderAnalytics();
    return true;
  } catch (err) {
    renderStateBanner(anaState, "error", `GET /api/analytics failed: ${err.message}`, loadAnalytics);
    renderStateBanner(ovTraffic, "error", `GET /api/analytics failed (traffic chart): ${err.message}`, loadAnalytics);
    renderStateBanner(ovPrb, "error", `GET /api/analytics failed (PRB chart): ${err.message}`, loadAnalytics);
    return false;
  }
}

// ---------- Incidents Page ----------
function getFilteredAndSortedIncidents() {
  const filterClass = document.getElementById("incident-filter-class").value;
  const sortMode = document.getElementById("incident-sort").value;
  const query = document.getElementById("incident-search").value.trim().toLowerCase();

  let list = state.incidents.filter((inc) => {
    if (filterClass !== "all" && inc.classification !== filterClass) return false;
    if (!query) return true;
    const inSite = inc.site_id.toLowerCase().includes(query);
    const inCells = inc.affected_cells.some((c) => c.toLowerCase().includes(query));
    const inReason = (inc.reason || "").toLowerCase().includes(query);
    return inSite || inCells || inReason;
  });

  if (sortMode === "duration_desc") {
    list = list.slice().sort((a, b) => b.duration_minutes - a.duration_minutes || a.start_ts.localeCompare(b.start_ts));
  } else if (sortMode === "start_asc") {
    list = list.slice().sort((a, b) => a.start_ts.localeCompare(b.start_ts) || a.site_id.localeCompare(b.site_id));
  } else if (sortMode === "site_asc") {
    list = list.slice().sort((a, b) => a.site_id.localeCompare(b.site_id) || a.start_ts.localeCompare(b.start_ts));
  }
  return list;
}

function renderIncidentsTable() {
  const tbody = document.getElementById("incidents-tbody");
  const stateEl = document.getElementById("incidents-state");
  clearElement(tbody);

  if (state.incidents.length === 0) {
    renderStateBanner(stateEl, "empty", "No site-level outages found in the incidents collection.");
    return;
  }

  const rows = getFilteredAndSortedIncidents();
  if (rows.length === 0) {
    renderStateBanner(stateEl, "empty", "No incidents match the active filter or search query.");
    return;
  }
  clearElement(stateEl);

  for (const inc of rows) {
    const tr = document.createElement("tr");
    tr.className = "clickable-row";
    tr.title = "Click to inspect affected cell interval on the heatmap";
    tr.addEventListener("click", (ev) => {
      if (ev.target && ev.target.closest("button.cell-chip")) return;
      if (inc.affected_cells.length > 0) {
        navigateToHeatmap(
          inc.affected_cells[0],
          inc.start_ts,
          inc.end_ts,
          `Incident at ${inc.site_id} (${inc.affected_cells[0]})`,
        );
      }
    });

    const tdClass = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = inc.classification === "planned" ? "badge badge-planned" : "badge badge-unplanned";
    badge.textContent = inc.classification === "planned" ? "Planned" : "Unplanned";
    tdClass.appendChild(badge);
    tr.appendChild(tdClass);

    const tdSite = document.createElement("td");
    tdSite.className = "tabular";
    tdSite.textContent = inc.site_id;
    tr.appendChild(tdSite);

    const tdCells = document.createElement("td");
    const chipList = document.createElement("div");
    chipList.className = "chip-list";
    for (const cellId of inc.affected_cells) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "cell-chip";
      chip.textContent = cellId;
      chip.addEventListener("click", (ev) => {
        ev.stopPropagation();
        navigateToHeatmap(cellId, inc.start_ts, inc.end_ts, `${inc.classification.toUpperCase()} — ${cellId}`);
      });
      chipList.appendChild(chip);
    }
    tdCells.appendChild(chipList);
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
    tdReason.textContent = inc.maintenance_ticket ? `${inc.maintenance_ticket} — ${inc.reason}` : inc.reason;
    tr.appendChild(tdReason);

    tbody.appendChild(tr);
  }
}

async function loadIncidents() {
  const stateEl = document.getElementById("incidents-state");
  const ovState = document.getElementById("overview-incidents-state");
  renderStateBanner(stateEl, "loading", "Loading incidents…");
  renderStateBanner(ovState, "loading", "Loading recent incidents…");
  try {
    const data = await fetchJson("/api/incidents");
    state.incidents = data.incidents || [];
    document.getElementById("inc-total-count").textContent = intFormatter.format(data.total_count ?? state.incidents.length);
    document.getElementById("inc-unplanned-count").textContent = intFormatter.format(data.unplanned_count ?? 0);
    document.getElementById("inc-planned-count").textContent = intFormatter.format(data.planned_count ?? 0);
    renderIncidentsTable();
    renderOverviewIncidents();
    return true;
  } catch (err) {
    renderStateBanner(stateEl, "error", `GET /api/incidents failed: ${err.message}`, loadIncidents);
    renderStateBanner(ovState, "error", `GET /api/incidents failed: ${err.message}`, loadIncidents);
    return false;
  }
}

// ---------- Sleeping Cells Page ----------
function buildDayComparisonChart(sc) {
  const width = 340;
  const height = 96;
  const maxBytes = Math.max(1, sc.day1_traffic_bytes, sc.day2_traffic_bytes);

  const svg = svgEl("svg", {
    viewBox: `0 0 ${width} ${height}`,
    class: "chart-svg",
    role: "img",
    "aria-label": `Day 1 vs Day 2 traffic comparison for ${sc.cell_id}`,
  });

  const rows = [
    { label: "Day 1", bytes: sc.day1_traffic_bytes, fill: "#6D28D9", y: 12 },
    { label: "Day 2", bytes: sc.day2_traffic_bytes, fill: "#EC4899", y: 54 },
  ];

  rows.forEach((r) => {
    const barW = Math.max(4, Math.round((r.bytes / maxBytes) * 195));
    const lbl = svgEl("text", { x: 0, y: r.y + 18, fill: "#5E5A75", "font-size": 12, "font-weight": 600 });
    lbl.textContent = r.label;
    svg.appendChild(lbl);

    const track = svgEl("rect", { x: 52, y: r.y + 4, width: 195, height: 18, rx: 6, fill: "#F1EFF9" });
    svg.appendChild(track);

    const bar = svgEl("rect", { x: 52, y: r.y + 4, width: barW, height: 18, rx: 6, fill: r.fill });
    svg.appendChild(bar);

    const val = svgEl("text", { x: 256, y: r.y + 18, fill: "#141124", "font-size": 11.5, class: "tabular" });
    val.textContent = formatMegabytes(r.bytes);
    svg.appendChild(val);
  });

  return svg;
}

function renderSleepingCells() {
  const grid = document.getElementById("sleeping-grid");
  const stateEl = document.getElementById("sleeping-state");
  clearElement(grid);

  if (state.sleepingCells.length === 0) {
    renderStateBanner(stateEl, "empty", "No confirmed sleeping cells detected.");
    renderOverviewHealth();
    return;
  }
  clearElement(stateEl);

  for (const sc of state.sleepingCells) {
    const card = document.createElement("article");
    card.className = "sleeping-card";

    const head = document.createElement("div");
    head.className = "sleeping-card-head";
    const left = document.createElement("div");
    const title = document.createElement("h3");
    title.className = "sleeping-title tabular";
    title.textContent = `${sc.cell_id} (Site ${sc.site_id})`;
    left.appendChild(title);

    const sub = document.createElement("p");
    sub.className = "sleeping-sub tabular";
    sub.textContent = `${formatIst(sc.first_start)} → ${formatIst(sc.last_end)} · Sleeping ${formatDuration(sc.total_sleeping_minutes)}`;
    left.appendChild(sub);
    head.appendChild(left);

    const badge = document.createElement("span");
    badge.className = "badge badge-sleeping tabular";
    badge.textContent = `Ratio ${(sc.traffic_ratio * 100).toFixed(2)}%`;
    head.appendChild(badge);
    card.appendChild(head);

    card.appendChild(buildDayComparisonChart(sc));

    const metrics = document.createElement("div");
    metrics.className = "sleeping-metrics";
    const maxPeerAvg =
      sc.peers && sc.peers.length > 0
        ? Math.max(...sc.peers.map((p) => p.avg_traffic_bytes || 0))
        : 0;
    const pairs = [
      ["RRC (Day 1 → Day 2)", `${intFormatter.format(sc.rrc_conn_day1_total)} → ${intFormatter.format(sc.rrc_conn_day2_total)}`],
      ["Calls (Day 1 → Day 2)", `${intFormatter.format(sc.call_attempts_day1_total)} → ${intFormatter.format(sc.call_attempts_day2_total)}`],
      ["Active Peers", `${intFormatter.format(sc.peer_active_count ?? 0)} / ${intFormatter.format(sc.peer_total_count ?? 0)} peers`],
      ["Max Peer Avg Traffic", sc.peers && sc.peers.length > 0 ? formatMegabytes(maxPeerAvg) : "—"],
    ];
    for (const [k, v] of pairs) {
      const box = document.createElement("div");
      box.className = "metric-box";
      const lbl = document.createElement("span");
      lbl.className = "metric-box-label";
      lbl.textContent = k;
      const val = document.createElement("span");
      val.className = "metric-box-value tabular";
      val.textContent = v;
      box.appendChild(lbl);
      box.appendChild(val);
      metrics.appendChild(box);
    }
    card.appendChild(metrics);

    const winRow = document.createElement("div");
    winRow.className = "chip-list";
    for (const w of sc.windows) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cell-chip tabular";
      btn.textContent = `${formatIstShort(w.start)}–${formatIstShort(w.end)} IST (${w.duration_minutes}m)`;
      btn.addEventListener("click", () => {
        navigateToHeatmap(sc.cell_id, w.start, w.end, `Sleeping Cell ${sc.cell_id}`);
      });
      winRow.appendChild(btn);
    }
    card.appendChild(winRow);

    const reason = document.createElement("p");
    reason.className = "sleeping-reason";
    reason.textContent = sc.reason;
    card.appendChild(reason);

    grid.appendChild(card);
  }
  renderOverviewHealth();
}

async function loadSleepingCells() {
  const stateEl = document.getElementById("sleeping-state");
  renderStateBanner(stateEl, "loading", "Loading sleeping-cell diagnostics…");
  try {
    const data = await fetchJson("/api/sleeping-cells");
    state.sleepingCells = data.cells || [];
    document.getElementById("sc-cell-count").textContent = intFormatter.format(data.cell_count ?? state.sleepingCells.length);
    document.getElementById("sc-window-count").textContent = intFormatter.format(data.window_count ?? 0);
    renderSleepingCells();
    return true;
  } catch (err) {
    renderStateBanner(stateEl, "error", `GET /api/sleeping-cells failed: ${err.message}`, loadSleepingCells);
    return false;
  }
}

// ---------- Data Gaps Page ----------
function renderDataGaps() {
  const tbody = document.getElementById("gaps-tbody");
  const tableWrap = document.getElementById("gaps-table-wrap");
  const stateEl = document.getElementById("gaps-state");
  clearElement(tbody);

  const affectedSites = new Set(state.dataGaps.map((g) => g.site_id)).size;
  document.getElementById("gaps-total-count").textContent = intFormatter.format(state.dataGapsMeta.total_gaps);
  document.getElementById("gaps-missing-slots").textContent = intFormatter.format(state.dataGapsMeta.total_missing_slots);
  document.getElementById("gaps-affected-sites").textContent = intFormatter.format(affectedSites);

  if (state.dataGaps.length === 0) {
    if (tableWrap) tableWrap.hidden = true;
    renderStateBanner(
      stateEl,
      "empty",
      "No site-wide telemetry gaps detected. All sites reported partial or complete slot coverage throughout the dataset window.",
    );
    renderOverviewHealth();
    return;
  }

  if (tableWrap) tableWrap.hidden = false;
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
        navigateToHeatmap(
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
  renderOverviewHealth();
}

async function loadDataGaps() {
  const stateEl = document.getElementById("gaps-state");
  renderStateBanner(stateEl, "loading", "Scanning site telemetry gaps…");
  try {
    const data = await fetchJson("/api/data-gaps");
    state.dataGaps = data.gaps || [];
    state.dataGapsMeta = {
      total_gaps: data.total_gaps ?? state.dataGaps.length,
      total_missing_slots: data.total_missing_slots ?? 0,
    };
    renderDataGaps();
    return true;
  } catch (err) {
    renderStateBanner(stateEl, "error", `GET /api/data-gaps failed: ${err.message}`, loadDataGaps);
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
  if (!ctx) return offscreen;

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
      ctx.fillStyle = "#CBD5E1";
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
  if (!ctx) return;
  ctx.scale(dpr, dpr);
  ctx.fillStyle = "#FAF8FF";
  ctx.fillRect(0, 0, width, AXIS_H);

  ctx.font = "11px Inter, system-ui, sans-serif";
  ctx.textBaseline = "middle";

  // Minor ticks every 12 slots (1h); text labels every 36 slots (3h = 180px apart) to prevent overlap
  for (let c = 0; c < heatmap.slot_count; c += 12) {
    const x = c * CELL_W;
    const isMajor = c % 36 === 0;
    ctx.strokeStyle = isMajor ? "#94A3B8" : "#E2E8F0";
    ctx.beginPath();
    ctx.moveTo(x + 0.5, isMajor ? AXIS_H - 12 : AXIS_H - 6);
    ctx.lineTo(x + 0.5, AXIS_H);
    ctx.stroke();

    if (isMajor && x + 108 <= width) {
      ctx.fillStyle = "#475569";
      const label = formatIst(heatmap.time_axis[c]);
      ctx.fillText(label, x + 5, 14);
    }
  }

  ctx.strokeStyle = "#D5D0E8";
  ctx.beginPath();
  ctx.moveTo(0, AXIS_H - 0.5);
  ctx.lineTo(width, AXIS_H - 0.5);
  ctx.stroke();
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
  if (!ctx) return;
  ctx.scale(dpr, dpr);
  ctx.fillStyle = "#FFFFFF";
  ctx.fillRect(0, 0, LABEL_W, height);

  ctx.font = "10.5px Inter, system-ui, sans-serif";
  ctx.textBaseline = "middle";

  let prevSite = null;
  for (let r = 0; r < heatmap.cell_count; r++) {
    const row = heatmap.rows[r];
    const y = r * ROW_H;
    const isNewSite = row.site_id !== prevSite;

    if (isNewSite && prevSite !== null) {
      ctx.strokeStyle = "#E2E8F0";
      ctx.beginPath();
      ctx.moveTo(0, y + 0.5);
      ctx.lineTo(LABEL_W, y + 0.5);
      ctx.stroke();
    }

    if (state.selection && state.selection.cellId === row.cell_id) {
      ctx.fillStyle = "#EDE9FE";
      ctx.fillRect(0, y, LABEL_W, ROW_H);
    }

    if (isNewSite) {
      ctx.fillStyle = "#6D28D9";
      ctx.fillText(row.site_id, 8, y + ROW_H / 2);
    }

    ctx.fillStyle = state.selection && state.selection.cellId === row.cell_id ? "#4C1D95" : "#334155";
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
  if (!ctx) return;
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

      ctx.fillStyle = "rgba(109, 40, 217, 0.16)";
      ctx.fillRect(0, y, width, ROW_H);
      ctx.strokeStyle = "#141124";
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
  const scrollTarget = () => {
    const viewport = document.getElementById("heatmap-viewport");
    const targetLeft = Math.max(0, startSlot * CELL_W - Math.floor(viewport.clientWidth * 0.25));
    const targetTop = Math.max(0, rowIdx * ROW_H - Math.floor(viewport.clientHeight * 0.35));
    if (typeof viewport.scrollTo === "function") {
      viewport.scrollTo({ left: targetLeft, top: targetTop, behavior: scrollBehavior });
    }
  };
  scrollTarget();
  if (typeof window.requestAnimationFrame === "function") {
    window.requestAnimationFrame(scrollTarget);
  }
}

function navigateToHeatmap(cellId, startIso, endIso, label) {
  if (state.route !== "heatmap") {
    applyRoute("heatmap", null, { updateHash: true });
  }
  focusHeatmapOnCellAndInterval(cellId, startIso, endIso, label);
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
    timeLine.className = "tabular";
    timeLine.textContent = `Time: ${formatIst(slotIso)}`;
    tooltip.appendChild(timeLine);

    const statusLine = document.createElement("div");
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
        incLine.textContent = `Incident: ${inc.reason}`;
        tooltip.appendChild(incLine);
      }
    } else if (code === 4) {
      const sc = state.sleepingCells.find((s) => s.cell_id === row.cell_id);
      if (sc) {
        const scLine = document.createElement("div");
        scLine.className = "tabular";
        scLine.textContent = `Sleeping ratio: ${(sc.traffic_ratio * 100).toFixed(2)}% vs Day 1`;
        tooltip.appendChild(scLine);
      }
    } else if (code === 0) {
      const missLine = document.createElement("div");
      missLine.textContent = "No reading — not counted as outage";
      tooltip.appendChild(missLine);
    }

    tooltip.hidden = false;
    tooltip.style.left = `${Math.min(window.innerWidth - 360, event.clientX + 14)}px`;
    tooltip.style.top = `${Math.min(window.innerHeight - 130, event.clientY + 14)}px`;
  });

  canvas.addEventListener("mouseleave", () => {
    tooltip.hidden = true;
  });
}

async function loadHeatmap() {
  const stateEl = document.getElementById("heatmap-state");
  renderStateBanner(stateEl, "loading", "Loading 480 × 576 network status matrix…");
  try {
    state.heatmap = await fetchJson("/api/heatmap");
    renderHeatmap();
    return true;
  } catch (err) {
    renderStateBanner(stateEl, "error", `GET /api/heatmap failed: ${err.message}`, loadHeatmap);
    return false;
  }
}

// ---------- Workers Page & Per-Worker Subviews ----------
function formatOptionalMetric(value, formatter) {
  if (value == null) return "Not recorded";
  return typeof formatter === "function" ? formatter(value) : String(value);
}

function renderWorkerSitesGrid(worker) {
  const grid = document.getElementById("worker-sites-grid");
  const searchInput = document.getElementById("worker-site-search");
  if (!grid || !worker) return;
  clearElement(grid);

  const q = searchInput ? searchInput.value.trim().toLowerCase() : "";
  const sites = worker.assigned_sites.filter((s) => !q || s.site_id.toLowerCase().includes(q));

  if (sites.length === 0) {
    const empty = document.createElement("p");
    empty.className = "panel-note";
    empty.textContent = "No assigned sites match that filter.";
    grid.appendChild(empty);
    return;
  }

  for (const site of sites) {
    const pill = document.createElement("div");
    pill.className = "worker-site-pill";
    const strong = document.createElement("strong");
    strong.textContent = site.site_id;
    const count = document.createElement("span");
    count.className = "tabular";
    count.textContent = `${intFormatter.format(site.stored_clean_readings)} rows`;
    pill.appendChild(strong);
    pill.appendChild(count);
    grid.appendChild(pill);
  }
}

function renderWorkers() {
  const data = state.workersData;
  if (!data) return;

  document.getElementById("wrk-count").textContent = intFormatter.format(data.configured_workers);
  document.getElementById("wrk-routing").textContent = data.routing_strategy;
  document.getElementById("wrk-total-sites").textContent = intFormatter.format(data.total_sites);
  document.getElementById("wrk-telemetry-status").textContent = data.telemetry_recorded ? "Recorded" : "Not recorded";
  document.getElementById("wrk-telemetry-sub").textContent = data.telemetry_recorded && data.last_run_at_utc
    ? formatIst(data.last_run_at_utc)
    : "Showing static routing + MongoDB counts";
  document.getElementById("wrk-total-duration").textContent =
    data.total_duration_seconds != null ? `${data.total_duration_seconds.toFixed(2)}s` : "Not recorded";
  document.getElementById("wrk-last-run-sub").textContent = data.last_run_source;

  const selectorBar = document.getElementById("worker-selector-bar");
  clearElement(selectorBar);

  const allTab = document.createElement("a");
  allTab.href = "#/workers";
  allTab.className = `worker-tab${state.workerNumber == null ? " is-active" : ""}`;
  allTab.textContent = "All Workers";
  selectorBar.appendChild(allTab);

  for (const w of data.workers) {
    const tab = document.createElement("a");
    tab.href = `#/workers/${w.worker_number}`;
    tab.className = `worker-tab${state.workerNumber === w.worker_number ? " is-active" : ""}`;
    tab.textContent = `Worker ${w.worker_number}`;
    selectorBar.appendChild(tab);
  }

  const overviewGrid = document.getElementById("workers-overview-grid");
  const detailPanel = document.getElementById("worker-detail-panel");
  const selectedWorker =
    state.workerNumber != null
      ? data.workers.find((w) => w.worker_number === state.workerNumber) || data.workers[0] || null
      : null;

  clearElement(overviewGrid);
  if (selectedWorker) {
    overviewGrid.hidden = true;
    detailPanel.hidden = false;

    document.getElementById("worker-detail-title").textContent = `Worker ${selectedWorker.worker_number} (Index ${selectedWorker.worker_index})`;
    document.getElementById("worker-detail-note").textContent = selectedWorker.telemetry_recorded
      ? "Persisted Stage 1 execution metrics combined with MongoDB stored site counts."
      : "Live worker execution telemetry was not persisted for the current MongoDB dataset; static routing & stored reading counts are genuine.";

    const metricsGrid = document.getElementById("worker-detail-metrics");
    clearElement(metricsGrid);

    const fields = [
      ["Worker ID", `worker-${selectedWorker.worker_index} (Worker ${selectedWorker.worker_number})`],
      ["Status", selectedWorker.status],
      ["Assigned Sites", intFormatter.format(selectedWorker.assigned_site_count)],
      ["Stored Clean Readings", intFormatter.format(selectedWorker.stored_clean_readings)],
      ["Rows Processed", formatOptionalMetric(selectedWorker.rows_processed, (v) => intFormatter.format(v))],
      ["Batches Processed", formatOptionalMetric(selectedWorker.batches_processed, (v) => intFormatter.format(v))],
      ["Duplicates Resolved", formatOptionalMetric(selectedWorker.duplicates_resolved, (v) => intFormatter.format(v))],
      ["Finalized Written", formatOptionalMetric(selectedWorker.finalized_written, (v) => intFormatter.format(v))],
      [
        "Processing Duration",
        formatOptionalMetric(selectedWorker.duration_seconds, (v) => `${Number(v).toFixed(2)}s`),
      ],
      [
        "Throughput (rows/sec)",
        formatOptionalMetric(selectedWorker.throughput_rows_per_sec, (v) => `${decimalFormatter.format(v)} rows/s`),
      ],
      [
        "Errors",
        selectedWorker.telemetry_recorded
          ? selectedWorker.errors || "0 errors"
          : "Not recorded",
      ],
    ];

    for (const [k, v] of fields) {
      const box = document.createElement("div");
      box.className = "metric-box";
      const lbl = document.createElement("span");
      lbl.className = "metric-box-label";
      lbl.textContent = k;
      const val = document.createElement("span");
      val.className = "metric-box-value tabular";
      val.textContent = v;
      box.appendChild(lbl);
      box.appendChild(val);
      metricsGrid.appendChild(box);
    }

    renderWorkerSitesGrid(selectedWorker);
  } else {
    detailPanel.hidden = true;
    overviewGrid.hidden = false;

    for (const w of data.workers) {
      const card = document.createElement("article");
      card.className = "worker-card";

      const head = document.createElement("div");
      head.className = "worker-card-head";
      const title = document.createElement("h3");
      title.className = "panel-title tabular";
      title.textContent = `Worker ${w.worker_number}`;
      head.appendChild(title);

      const badge = document.createElement("span");
      badge.className = w.telemetry_recorded ? "badge badge-ok" : "badge badge-gap";
      badge.textContent = w.status;
      head.appendChild(badge);
      card.appendChild(head);

      const stats = document.createElement("div");
      stats.className = "sleeping-metrics";
      const summaryPairs = [
        ["Assigned Sites", intFormatter.format(w.assigned_site_count)],
        ["Stored Readings", intFormatter.format(w.stored_clean_readings)],
        ["Rows Processed", formatOptionalMetric(w.rows_processed, (v) => intFormatter.format(v))],
        [
          "Throughput",
          formatOptionalMetric(w.throughput_rows_per_sec, (v) => `${decimalFormatter.format(v)} rows/s`),
        ],
      ];
      for (const [k, v] of summaryPairs) {
        const box = document.createElement("div");
        box.className = "metric-box";
        const lbl = document.createElement("span");
        lbl.className = "metric-box-label";
        lbl.textContent = k;
        const val = document.createElement("span");
        val.className = "metric-box-value tabular";
        val.textContent = v;
        box.appendChild(lbl);
        box.appendChild(val);
        stats.appendChild(box);
      }
      card.appendChild(stats);

      const link = document.createElement("a");
      link.href = `#/workers/${w.worker_number}`;
      link.className = "btn-secondary";
      link.textContent = `Open Worker ${w.worker_number} View`;
      card.appendChild(link);

      overviewGrid.appendChild(card);
    }
  }
}

async function loadWorkers() {
  const stateEl = document.getElementById("workers-state");
  renderStateBanner(stateEl, "loading", "Loading worker pool configuration & telemetry…");
  try {
    state.workersData = await fetchJson("/api/workers");
    clearElement(stateEl);
    renderWorkers();
    return true;
  } catch (err) {
    renderStateBanner(stateEl, "error", `GET /api/workers failed: ${err.message}`, loadWorkers);
    return false;
  }
}

// ---------- Bootstrapping ----------
async function loadAllData() {
  const statusPill = document.getElementById("global-status");
  statusPill.className = "status-pill status-loading";
  statusPill.textContent = "Loading dataset…";

  const results = await Promise.all([
    loadSummary(),
    loadAnalytics(),
    loadIncidents(),
    loadSleepingCells(),
    loadHeatmap(),
    loadDataGaps(),
    loadWorkers(),
  ]);

  const failures = results.filter((ok) => !ok).length;
  state.endpointErrors = failures;
  if (failures === 0) {
    statusPill.className = "status-pill status-ok";
    statusPill.textContent = "Processed Data Loaded";
  } else {
    statusPill.className = "status-pill status-error";
    statusPill.textContent = `${failures} section(s) failed`;
  }
}

function initConsole() {
  renderLegendSwatches();

  // Route handling & animated nav pill
  const initial = parseHash(window.location.hash);
  applyRoute(initial.route, initial.workerNumber);

  window.addEventListener("hashchange", () => {
    const parsed = parseHash(window.location.hash);
    applyRoute(parsed.route, parsed.workerNumber);
  });

  window.addEventListener("resize", () => {
    const active = document.querySelector(".nav-link.is-active");
    positionNavPill(active);
  });

  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(() => {
      const active = document.querySelector(".nav-link.is-active");
      positionNavPill(active);
    });
  }

  document.querySelectorAll(".nav-link").forEach((link) => {
    link.addEventListener("click", (ev) => {
      ev.preventDefault();
      applyRoute(link.dataset.route, null, { updateHash: true });
    });
  });

  document.getElementById("refresh-all-btn").addEventListener("click", loadAllData);

  // Incidents filter/sort
  document.getElementById("incident-filter-class").addEventListener("change", renderIncidentsTable);
  document.getElementById("incident-sort").addEventListener("change", renderIncidentsTable);
  document.getElementById("incident-search").addEventListener("input", renderIncidentsTable);

  // Analytics table filter/sort
  document.getElementById("analytics-cell-search").addEventListener("input", renderAnalyticsCellsTable);
  document.getElementById("analytics-vendor-filter").addEventListener("change", renderAnalyticsCellsTable);
  document.getElementById("analytics-cell-sort").addEventListener("change", renderAnalyticsCellsTable);

  // Heatmap locate & tooltip
  document.getElementById("heatmap-jump-btn").addEventListener("click", locateCellOrSiteFromInput);
  document.getElementById("heatmap-search").addEventListener("keydown", (event) => {
    if (event.key === "Enter") locateCellOrSiteFromInput();
  });
  document.getElementById("heatmap-clear-btn").addEventListener("click", clearHeatmapSelection);
  setupHeatmapHoverTooltip();

  // Worker assigned site search
  document.getElementById("worker-site-search").addEventListener("input", () => {
    if (!state.workersData || state.workerNumber == null) return;
    const w = state.workersData.workers.find((item) => item.worker_number === state.workerNumber);
    if (w) renderWorkerSitesGrid(w);
  });

  loadAllData();
}

document.addEventListener("DOMContentLoaded", initConsole);
