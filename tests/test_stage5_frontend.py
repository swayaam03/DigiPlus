"""Frontend verification tests (static assets, security checks, and Node.js 7-page DOM/router tests)."""

import re
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import create_app


def test_console_html_and_static_assets_served():
    app = create_app()
    client = TestClient(app)
    r_index = client.get("/")
    assert r_index.status_code == 200
    assert "DigiPlus" in r_index.text
    for expected_id in [
        'id="nav-pill-indicator"',
        'id="page-overview"',
        'id="page-analytics"',
        'id="page-incidents"',
        'id="page-sleeping-cells"',
        'id="page-heatmap"',
        'id="page-data-gaps"',
        'id="page-workers"',
        'id="heatmap-canvas"',
        'id="incidents-tbody"',
        'id="sleeping-grid"',
        'id="gaps-tbody"',
        'id="worker-detail-panel"',
    ]:
        assert expected_id in r_index.text

    for expected_route in [
        "#/overview",
        "#/analytics",
        "#/incidents",
        "#/sleeping-cells",
        "#/heatmap",
        "#/data-gaps",
        "#/workers",
    ]:
        assert expected_route in r_index.text

    r_css = client.get("/static/styles.css")
    assert r_css.status_code == 200
    assert "color-scheme: light" in r_css.text
    assert "#6D28D9" in r_css.text
    assert "#EC4899" in r_css.text

    r_js = client.get("/static/app.js")
    assert r_js.status_code == 200
    # Security check: never inject API strings via innerHTML
    assert "innerHTML" not in r_js.text

    # Every frontend fetchJson("/api/...") URL must match a registered FastAPI route
    registered_paths = {getattr(route, "path", None) for route in app.routes}
    frontend_urls = set(re.findall(r'fetchJson\("(/api/[^"]+)"\)', r_js.text))
    assert frontend_urls, "Expected frontend API calls in static/app.js"
    assert frontend_urls.issubset(registered_paths), (
        f"Unregistered frontend API paths: {sorted(frontend_urls - registered_paths)}"
    )


def test_frontend_js_behavior_in_node():
    """Execute static/app.js inside Node with lightweight DOM, Canvas, SVG, HashRouter, and Fetch mocks."""
    app_js_path = Path(__file__).resolve().parent.parent / "static" / "app.js"
    node_script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

class ClassListMock {
  constructor(el) { this.el = el; this._set = new Set(); }
  add(...names) { names.forEach(n => this._set.add(n)); }
  remove(...names) { names.forEach(n => this._set.delete(n)); }
  toggle(name, force) {
    if (force === undefined) {
      if (this._set.has(name)) { this._set.delete(name); return false; }
      this._set.add(name); return true;
    }
    if (force) { this._set.add(name); return true; }
    this._set.delete(name); return false;
  }
  contains(name) { return this._set.has(name); }
}

class MockElement {
  constructor(tag, id = "") {
    this.tagName = tag.toUpperCase();
    this.id = id;
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.dataset = {};
    this._className = "";
    this.classList = new ClassListMock(this);
    this.value = "all";
    this.hidden = false;
    this.disabled = false;
    this.style = {};
    this.href = "";
    this.offsetWidth = 96;
    this.offsetLeft = 0;
    this.clientWidth = 800;
    this.clientHeight = 400;
    this.scrolledTo = null;
    this.scrolledIntoView = false;
    this._textContent = "";
  }
  get className() { return this._className; }
  set className(val) {
    this._className = String(val);
    this.classList = new ClassListMock(this);
    this._className.split(/\s+/).filter(Boolean).forEach(n => this.classList.add(n));
  }
  get firstChild() { return this.children[0] || null; }
  get textContent() {
    if (this.children.length === 0) return this._textContent;
    const parts = [this._textContent, ...this.children.map(c => c.textContent)].filter(Boolean);
    return parts.join(" ");
  }
  set textContent(v) { this.children = []; this._textContent = String(v); }
  appendChild(child) { this.children.push(child); return child; }
  removeChild(child) {
    const idx = this.children.indexOf(child);
    if (idx !== -1) this.children.splice(idx, 1);
  }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  dispatchEvent(evt) {
    if (!evt.preventDefault) evt.preventDefault = () => {};
    if (!evt.stopPropagation) evt.stopPropagation = () => {};
    (this.listeners[evt.type] || []).forEach(fn => fn(evt));
  }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  removeAttribute(k) { delete this.attributes[k]; }
  getAttribute(k) { return this.attributes[k] ?? null; }
  closest() { return null; }
  scrollTo(opts) { this.scrolledTo = opts; }
  scrollIntoView() { this.scrolledIntoView = true; }
  getBoundingClientRect() { return { left: 0, top: 0, width: 100, height: 100 }; }
  getContext() {
    const ops = [];
    return {
      _ops: ops,
      fillStyle: "",
      strokeStyle: "",
      lineWidth: 1,
      font: "",
      textBaseline: "",
      scale() {},
      setTransform() {},
      fillRect(...a) { ops.push(["fillRect", ...a]); },
      strokeRect(...a) { ops.push(["strokeRect", ...a]); },
      beginPath() {},
      moveTo() {},
      lineTo() {},
      stroke() { ops.push(["stroke"]); },
      fillText() {},
      drawImage() { ops.push(["drawImage"]); },
    };
  }
}

const byId = new Map();
const requiredIds = [
  "nav-track", "nav-pill-indicator", "dataset-window", "last-updated",
  "global-status", "refresh-all-btn", "summary-error-slot",
  "kpi-clean-readings", "kpi-clean-sub", "kpi-total-traffic", "kpi-traffic-sub",
  "kpi-unplanned", "kpi-unplanned-sub", "kpi-planned", "kpi-planned-sub",
  "kpi-mean-prb", "kpi-prb-sub", "kpi-sleeping", "kpi-sleeping-sub",
  "overview-traffic-state", "overview-traffic-chart", "overview-prb-state",
  "overview-prb-chart", "overview-incidents-state", "overview-incidents-list",
  "overview-health-state", "overview-sleeping-summary", "overview-gaps-summary",
  "analytics-state", "ana-traffic-gb", "ana-mean-prb", "ana-valid-prb-sub",
  "ana-restarts", "ana-completeness", "ana-empty-prb-sub",
  "analytics-hourly-chart", "analytics-vendor-chart", "analytics-vendor-cards",
  "analytics-prb-hist", "analytics-cell-search", "analytics-vendor-filter",
  "analytics-cell-sort", "analytics-restarts-pills", "analytics-cells-tbody",
  "inc-total-count", "inc-unplanned-count", "inc-planned-count",
  "incident-filter-class", "incident-sort", "incident-search",
  "incidents-state", "incidents-tbody",
  "sc-cell-count", "sc-window-count", "sc-near-miss-count",
  "sleeping-state", "sleeping-grid",
  "heatmap-dimensions", "heatmap-search", "heatmap-jump-btn",
  "heatmap-clear-btn", "heatmap-selection-banner", "heatmap-state",
  "heatmap-viewport", "heatmap-inner", "heatmap-time-axis",
  "heatmap-row-labels", "heatmap-canvas", "heatmap-tooltip",
  "gaps-total-count", "gaps-missing-slots", "gaps-affected-sites",
  "gaps-state", "gaps-table-wrap", "gaps-tbody",
  "workers-state", "wrk-count", "wrk-routing", "wrk-total-sites",
  "wrk-telemetry-status", "wrk-telemetry-sub", "wrk-total-duration",
  "wrk-last-run-sub", "worker-selector-bar", "workers-overview-grid",
  "worker-detail-panel", "worker-detail-title", "worker-detail-note",
  "worker-detail-metrics", "worker-site-search", "worker-sites-grid",
];
for (const id of requiredIds) byId.set(id, new MockElement("div", id));
["incident-filter-class", "analytics-vendor-filter"].forEach(id => { byId.get(id).value = "all"; });
byId.get("incident-sort").value = "default";
byId.get("analytics-cell-sort").value = "traffic_desc";
["incident-search", "analytics-cell-search", "heatmap-search", "worker-site-search"].forEach(id => {
  byId.get(id).value = "";
});

const routes = ["overview", "analytics", "incidents", "sleeping-cells", "heatmap", "data-gaps", "workers"];
const navLinks = routes.map((route, idx) => {
  const a = new MockElement("a");
  a.className = idx === 0 ? "nav-link is-active" : "nav-link";
  a.dataset.route = route;
  a.offsetLeft = idx * 110 + 5;
  a.offsetWidth = 104;
  return a;
});
const pageSections = routes.map((route, idx) => {
  const sec = new MockElement("section", `page-${route}`);
  sec.className = idx === 0 ? "page-view is-active" : "page-view";
  sec.dataset.page = route;
  sec.hidden = idx !== 0;
  return sec;
});
const swatches = [0, 1, 2, 3, 4].map(code => {
  const el = new MockElement("canvas");
  el.dataset.status = String(code);
  return el;
});

const docListeners = {};
const winListeners = {};
const document = {
  title: "DigiPlus RAN Analytics Console",
  getElementById: (id) => byId.get(id) || new MockElement("div", id),
  querySelector: (sel) => {
    if (sel === ".nav-link.is-active") return navLinks.find(l => l.classList.contains("is-active")) || null;
    return null;
  },
  querySelectorAll: (sel) => {
    if (sel === ".legend-swatch") return swatches;
    if (sel === ".nav-link") return navLinks;
    if (sel === ".page-view") return pageSections;
    return [];
  },
  createElement: (tag) => new MockElement(tag),
  createElementNS: (_ns, tag) => new MockElement(tag),
  createTextNode: (txt) => { const n = new MockElement("#text"); n.textContent = txt; return n; },
  addEventListener: (t, fn) => { (docListeners[t] ||= []).push(fn); },
};

const samplePayloads = {
  "/api/summary": {
    clean_readings: 273629,
    total_traffic_gb: 69186.05,
    unplanned_incidents: 17,
    planned_incidents: 7,
    total_site_incidents: 24,
    cell_incidents_count: 55,
    mean_prb: 42.08,
    prb_readings_included: 272216,
    counter_restarts: 88,
    sleeping_cells_count: 1,
    sleeping_windows_count: 1,
    near_miss_windows_count: 42,
    decommissioned_cells_count: 4,
    dataset_start_utc: "2026-12-07T00:00:00Z",
    dataset_end_utc: "2026-12-09T00:00:00Z",
    last_updated_utc: "2026-12-14T06:45:52Z",
  },
  "/api/analytics": {
    total_traffic_gb: 69186.05,
    mean_prb: 42.08,
    clean_readings: 273629,
    valid_prb_count: 272216,
    empty_prb_count: 1413,
    counter_restarts: 88,
    expected_slot_capacity: 276480,
    hourly_series: [
      { hour_utc: "2026-12-07T00:00:00Z", traffic_bytes: 1200000000000, traffic_gb: 1200.0, mean_prb: 41.2, reading_count: 5760, down_slots: 4 },
      { hour_utc: "2026-12-07T01:00:00Z", traffic_bytes: 1350000000000, traffic_gb: 1350.0, mean_prb: 43.8, reading_count: 5760, down_slots: 0 },
    ],
    by_vendor: [
      { vendor: "ALPHA", cell_count: 160, reading_count: 91200, valid_prb_count: 90800, traffic_bytes: 23000000000000, traffic_gb: 23000.0, mean_prb: 41.5 },
      { vendor: "BRAVO", cell_count: 160, reading_count: 91200, valid_prb_count: 90800, traffic_bytes: 23000000000000, traffic_gb: 23000.0, mean_prb: 42.1 },
      { vendor: "CHARLIE", cell_count: 160, reading_count: 91229, valid_prb_count: 90616, traffic_bytes: 23186050000000, traffic_gb: 23186.05, mean_prb: 42.6 },
    ],
    prb_histogram: Array.from({ length: 10 }, (_, i) => ({
      label: `${i * 10}–${(i + 1) * 10}%`,
      min_pct: i * 10,
      max_pct: (i + 1) * 10,
      count: i === 4 ? 50000 : 10000,
    })),
    top_restart_cells: [
      { cell_id: "MH7628-1", site_id: "MH7628", vendor: "ALPHA", band_mhz: 700, traffic_bytes: 140000000000, traffic_gb: 140.0, mean_prb: 44.0, reading_count: 576, empty_prb_count: 0, down_slots: 3, counter_restarts: 2 },
    ],
    cells: [
      { cell_id: "MH2400-1", site_id: "MH2400", vendor: "CHARLIE", band_mhz: 700, traffic_bytes: 95000000000, traffic_gb: 95.0, mean_prb: 38.2, reading_count: 576, empty_prb_count: 2, down_slots: 0, counter_restarts: 0 },
      { cell_id: "MH7628-1", site_id: "MH7628", vendor: "ALPHA", band_mhz: 700, traffic_bytes: 140000000000, traffic_gb: 140.0, mean_prb: 44.0, reading_count: 576, empty_prb_count: 0, down_slots: 3, counter_restarts: 2 },
    ],
  },
  "/api/incidents": {
    total_count: 1,
    unplanned_count: 1,
    planned_count: 0,
    incidents: [
      {
        incident_id: "MH7628_1",
        site_id: "MH7628",
        affected_cells: ["MH7628-1", "MH7628-2"],
        start_ts: "2026-12-07T00:55:00Z",
        end_ts: "2026-12-07T01:45:00Z",
        duration_minutes: 50,
        classification: "unplanned",
        maintenance_ticket: null,
        reason: "Unplanned outage affecting 2 cell(s)",
        cell_incidents: [],
      },
    ],
  },
  "/api/sleeping-cells": {
    cell_count: 1,
    window_count: 1,
    cells: [
      {
        cell_id: "MH2400-1",
        site_id: "MH2400",
        first_start: "2026-12-08T03:35:00Z",
        last_end: "2026-12-08T07:45:00Z",
        total_sleeping_minutes: 250,
        total_sleeping_slots: 50,
        window_count: 1,
        windows: [{ window_id: "w1", start: "2026-12-08T03:35:00Z", end: "2026-12-08T07:45:00Z", duration_minutes: 250, consecutive_slots: 50 }],
        day1_traffic_bytes: 12000000000,
        day2_traffic_bytes: 0,
        day1_average_traffic_bytes: 253514771.82,
        day2_average_traffic_bytes: 0,
        traffic_ratio: 0,
        rrc_conn_day1_total: 1807,
        rrc_conn_day2_total: 0,
        call_attempts_day1_total: 3540,
        call_attempts_day2_total: 0,
        peer_active_count: 2,
        peer_total_count: 2,
        peers: [{ cell_id: "MH2400-2", avg_traffic_bytes: 236649090, is_active: true, valid_slots: 50 }],
        reason: "Confirmed sleeping cell",
      },
    ],
  },
  "/api/data-gaps": {
    total_gaps: 1,
    total_missing_slots: 12,
    label: "No data — not counted as an outage",
    gaps: [
      {
        site_id: "MH7913",
        start_ts: "2026-12-08T04:15:00Z",
        end_ts: "2026-12-08T05:15:00Z",
        missing_slots: 12,
        duration_minutes: 60,
        label: "No data — not counted as an outage",
      },
    ],
  },
  "/api/heatmap": {
    cell_count: 2,
    slot_count: 4,
    dimensions_valid: false,
    time_axis: [
      "2026-12-07T00:55:00Z",
      "2026-12-07T01:00:00Z",
      "2026-12-08T03:35:00Z",
      "2026-12-08T04:15:00Z",
    ],
    rows: [
      { cell_id: "MH2400-1", site_id: "MH2400", cluster: "CL-07", vendor: "CHARLIE", band_mhz: 700, cell_status: "active", statuses: "1140" },
      { cell_id: "MH7628-1", site_id: "MH7628", cluster: "CL-07", vendor: "ALPHA", band_mhz: 700, cell_status: "active", statuses: "2310" },
    ],
  },
  "/api/workers": {
    configured_workers: 2,
    routing_strategy: "CRC32(site_id) % workers",
    total_sites: 2,
    telemetry_recorded: false,
    last_run_source: "Static routing + MongoDB stored readings",
    last_run_at_utc: null,
    total_duration_seconds: null,
    workers: [
      {
        worker_number: 1,
        worker_index: 0,
        assigned_site_count: 1,
        assigned_sites: [{ site_id: "MH2400", stored_clean_readings: 576 }],
        stored_clean_readings: 576,
        telemetry_recorded: false,
        rows_processed: null,
        batches_processed: null,
        duplicates_resolved: null,
        finalized_written: null,
        duration_seconds: null,
        throughput_rows_per_sec: null,
        status: "Not recorded",
        errors: null,
      },
      {
        worker_number: 2,
        worker_index: 1,
        assigned_site_count: 1,
        assigned_sites: [{ site_id: "MH7628", stored_clean_readings: 576 }],
        stored_clean_readings: 576,
        telemetry_recorded: false,
        rows_processed: null,
        batches_processed: null,
        duplicates_resolved: null,
        finalized_written: null,
        duration_seconds: null,
        throughput_rows_per_sec: null,
        status: "Not recorded",
        errors: null,
      },
    ],
  },
};

const window = {
  location: { hash: "" },
  devicePixelRatio: 1,
  innerWidth: 1280,
  innerHeight: 800,
  matchMedia: () => ({ matches: false }),
  addEventListener: (t, fn) => { (winListeners[t] ||= []).push(fn); },
  requestAnimationFrame: (fn) => { fn(); return 1; },
  cancelAnimationFrame: () => {},
};

const context = {
  window,
  document,
  Intl,
  Date,
  Math,
  Number,
  Set,
  Map,
  Promise,
  console,
  fetch: async (url) => ({
    ok: true,
    status: 200,
    json: async () => samplePayloads[url],
  }),
};

const code = fs.readFileSync(process.argv[1], "utf-8");
vm.runInNewContext(code, context);

(async () => {
  for (const fn of docListeners["DOMContentLoaded"] || []) fn();
  await new Promise((r) => setTimeout(r, 30));

  // 1. IST formatting & Overview KPIs
  const ist = context.formatIst("2026-12-07T00:55:00Z");
  assert(ist.includes("06:25") && ist.includes("IST"), "Expected IST formatting, got: " + ist);
  assert.strictEqual(byId.get("kpi-clean-readings").textContent, "2,73,629");
  assert.strictEqual(byId.get("kpi-total-traffic").textContent, "69,186.05\u00A0GB");
  assert.strictEqual(byId.get("kpi-unplanned").textContent, "17");
  assert.strictEqual(byId.get("global-status").textContent, "Processed Data Loaded");
  assert(byId.get("overview-traffic-chart").children.length > 0, "Expected Overview SVG traffic chart");
  assert(byId.get("overview-prb-chart").children.length > 0, "Expected Overview SVG PRB chart");

  // 2. Gliding pill position + Hash navigation + Back/Forward hashchange
  const pill = byId.get("nav-pill-indicator");
  assert.strictEqual(pill.style.width, "104px");
  assert.strictEqual(pill.style.transform, "translateX(5px)");

  navLinks[1].dispatchEvent({ type: "click" }); // Analytics
  assert.strictEqual(window.location.hash, "#/analytics");
  assert.strictEqual(pageSections[1].hidden, false);
  assert.strictEqual(pageSections[0].hidden, true);
  assert(pill.style.transform.includes("translateX(115px)"));
  assert.strictEqual(byId.get("analytics-cells-tbody").children.length, 2);

  // Back via hashchange -> #/workers/2
  window.location.hash = "#/workers/2";
  (winListeners["hashchange"] || []).forEach(fn => fn());
  assert.strictEqual(pageSections[6].hidden, false);
  assert.strictEqual(byId.get("worker-detail-panel").hidden, false);
  assert(byId.get("worker-detail-title").textContent.includes("Worker 2"));
  assert(byId.get("worker-detail-metrics").textContent.includes("Not recorded"), "Unrecorded telemetry must say Not recorded");
  assert(byId.get("worker-sites-grid").textContent.includes("MH7628"));

  // 3. Incident-to-heatmap navigation switches route and scrolls matrix
  window.location.hash = "#/incidents";
  (winListeners["hashchange"] || []).forEach(fn => fn());
  assert.strictEqual(pageSections[2].hidden, false);
  const incRows = byId.get("incidents-tbody").children;
  assert.strictEqual(incRows.length, 1);
  incRows[0].dispatchEvent({ type: "click" });
  assert.strictEqual(window.location.hash, "#/heatmap");
  assert.strictEqual(pageSections[4].hidden, false);
  assert.strictEqual(byId.get("heatmap-selection-banner").hidden, false);
  assert(byId.get("heatmap-selection-banner").textContent.includes("MH7628"));
  assert(byId.get("heatmap-viewport").scrolledTo !== null);

  // 4. Sleeping-cell card renders valid peer metrics (never NaN/undefined) + chip navigation
  const scCards = byId.get("sleeping-grid").children;
  assert.strictEqual(scCards.length, 1);
  assert(!scCards[0].textContent.includes("NaN") && !scCards[0].textContent.includes("undefined"), "Unexpected NaN/undefined in sleeping card");
  assert(scCards[0].textContent.includes("2 / 2 peers"));
  assert(scCards[0].textContent.includes("236.65"));
  const winChip = scCards[0].children[3].children[0];
  winChip.dispatchEvent({ type: "click" });
  assert(byId.get("heatmap-selection-banner").textContent.includes("MH2400-1"));

  // 5. Data gap labelling (separate from incidents)
  const gapRows = byId.get("gaps-tbody").children;
  assert.strictEqual(gapRows.length, 1);
  assert(gapRows[0].textContent.includes("No data — not counted as an outage"));

  // 6. Heatmap status rendering supports all 5 status codes
  const tileCtx = new MockElement("canvas").getContext("2d");
  for (let codeVal = 0; codeVal <= 4; codeVal++) {
    context.drawStatusTile(tileCtx, codeVal, 0, 0, 5, 11);
  }
  assert(tileCtx._ops.length > 5);

  // 7. Partial endpoint failure resilience + recorded worker telemetry rendering
  samplePayloads["/api/workers"].telemetry_recorded = true;
  samplePayloads["/api/workers"].total_duration_seconds = 14.11;
  samplePayloads["/api/workers"].workers[1].telemetry_recorded = true;
  samplePayloads["/api/workers"].workers[1].status = "Completed";
  samplePayloads["/api/workers"].workers[1].rows_processed = 139500;
  samplePayloads["/api/workers"].workers[1].batches_processed = 140;
  samplePayloads["/api/workers"].workers[1].throughput_rows_per_sec = 9886.6;

  context.fetch = async (url) => {
    if (url === "/api/data-gaps") {
      return { ok: false, status: 503, json: async () => ({ detail: "Simulated failure" }) };
    }
    return { ok: true, status: 200, json: async () => samplePayloads[url] };
  };
  await context.loadAllData();
  assert.strictEqual(byId.get("global-status").textContent, "1 section(s) failed");
  assert.strictEqual(byId.get("kpi-total-traffic").textContent, "69,186.05\u00A0GB");
  assert(byId.get("gaps-state").textContent.includes("GET /api/data-gaps failed"));
  assert(byId.get("gaps-state").textContent.includes("Simulated failure"));

  window.location.hash = "#/workers/2";
  (winListeners["hashchange"] || []).forEach(fn => fn());
  assert(byId.get("worker-detail-metrics").textContent.includes("9,886.60 rows/s"));
  assert(byId.get("worker-detail-metrics").textContent.includes("Completed"));
})();
"""
    proc = subprocess.run(
        ["node", "-e", node_script, str(app_js_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Node frontend check failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
