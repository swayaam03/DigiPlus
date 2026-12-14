"""Stage 5 frontend verification tests (static delivery, safety checks, and Node.js DOM behavior)."""

import json
from pathlib import Path
import subprocess

from fastapi.testclient import TestClient

from api.main import create_app


def test_console_html_and_static_assets_served():
    client = TestClient(create_app())
    r_index = client.get("/")
    assert r_index.status_code == 200
    assert "DigiPlus" in r_index.text
    assert 'id="heatmap-canvas"' in r_index.text
    assert 'id="incidents-tbody"' in r_index.text
    assert 'id="sleeping-grid"' in r_index.text
    assert 'id="gaps-tbody"' in r_index.text

    r_css = client.get("/static/styles.css")
    assert r_css.status_code == 200
    assert "color-scheme: dark" in r_css.text

    r_js = client.get("/static/app.js")
    assert r_js.status_code == 200
    # Security check: never inject API strings via innerHTML
    assert "innerHTML" not in r_js.text


def test_frontend_js_behavior_in_node():
    """Execute static/app.js inside Node with lightweight DOM/Canvas/Fetch mocks."""
    app_js_path = Path(__file__).resolve().parent.parent / "static" / "app.js"
    node_script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

class MockElement {
  constructor(tag, id = "") {
    this.tagName = tag.toUpperCase();
    this.id = id;
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.dataset = {};
    this.className = "";
    this.value = "all";
    this.hidden = false;
    this.disabled = false;
    this.style = {};
    this.clientWidth = 800;
    this.clientHeight = 400;
    this.scrolledTo = null;
    this.scrolledIntoView = false;
    this._textContent = "";
  }
  get firstChild() { return this.children[0] || null; }
  get textContent() {
    if (this.children.length === 0) return this._textContent;
    return this._textContent + this.children.map(c => c.textContent).join(" ");
  }
  set textContent(v) { this.children = []; this._textContent = String(v); }
  appendChild(child) { this.children.push(child); return child; }
  removeChild(child) {
    const idx = this.children.indexOf(child);
    if (idx !== -1) this.children.splice(idx, 1);
  }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  dispatchEvent(evt) { (this.listeners[evt.type] || []).forEach(fn => fn(evt)); }
  setAttribute(k, v) { this.attributes[k] = String(v); }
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
  "dataset-window", "last-updated", "global-status", "refresh-all-btn",
  "summary-error-slot", "kpi-clean-readings", "kpi-clean-sub", "kpi-total-traffic",
  "kpi-traffic-sub", "kpi-unplanned", "kpi-unplanned-sub", "kpi-planned",
  "kpi-planned-sub", "kpi-mean-prb", "kpi-sleeping", "kpi-sleeping-sub",
  "incident-filter-class", "incident-sort", "incident-search", "incidents-state", "incidents-tbody",
  "heatmap-section", "heatmap-dimensions", "heatmap-search", "heatmap-jump-btn",
  "heatmap-clear-btn", "heatmap-selection-banner", "heatmap-state", "heatmap-viewport",
  "heatmap-inner", "heatmap-time-axis", "heatmap-row-labels", "heatmap-canvas",
  "sleeping-state", "sleeping-grid", "gaps-state", "gaps-tbody", "heatmap-tooltip",
];
for (const id of requiredIds) byId.set(id, new MockElement("div", id));
byId.get("incident-filter-class").value = "all";
byId.get("incident-sort").value = "default";
byId.get("incident-search").value = "";

const swatches = [0, 1, 2, 3, 4].map(code => {
  const el = new MockElement("canvas");
  el.dataset.status = String(code);
  return el;
});

const docListeners = {};
const document = {
  getElementById: (id) => byId.get(id) || new MockElement("div", id),
  querySelectorAll: (sel) => (sel === ".legend-swatch" ? swatches : []),
  createElement: (tag) => new MockElement(tag),
  createElementNS: (_ns, tag) => new MockElement(tag),
  addEventListener: (t, fn) => { (docListeners[t] ||= []).push(fn); },
};

const samplePayloads = {
  "/api/summary": {
    clean_readings: 273563,
    total_traffic_gb: 69178.45,
    unplanned_incidents: 19,
    planned_incidents: 7,
    total_site_incidents: 26,
    mean_prb: 42.08,
    prb_readings_included: 272150,
    counter_restarts: 88,
    sleeping_cells_count: 1,
    sleeping_windows_count: 1,
    dataset_start_utc: "2026-12-07T00:00:00Z",
    dataset_end_utc: "2026-12-09T00:00:00Z",
    last_updated_utc: "2026-12-14T06:45:52Z",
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
        day1_average_traffic_bytes: 253514771.82,
        day2_average_traffic_bytes: 0,
        traffic_ratio: 0,
        rrc_conn_day1_total: 1807,
        rrc_conn_day2_total: 0,
        call_attempts_day1_total: 3540,
        call_attempts_day2_total: 0,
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
};

const window = {
  devicePixelRatio: 1,
  innerWidth: 1280,
  innerHeight: 800,
  matchMedia: () => ({ matches: false }),
  addEventListener: () => {},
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
  for (const fn of docListeners["DOMContentLoaded"] || []) {
    fn();
  }
  await new Promise((r) => setTimeout(r, 20));

  // 1. IST formatting (00:55Z -> 06:25 IST)
  const ist = context.formatIst("2026-12-07T00:55:00Z");
  assert(ist.includes("06:25") && ist.includes("IST"), "Expected IST formatting, got: " + ist);

  // 2. Summary cards populated
  assert.strictEqual(byId.get("kpi-total-traffic").textContent, "69,178.45\u00A0GB");
  assert.strictEqual(byId.get("kpi-unplanned").textContent, "19");
  assert.strictEqual(byId.get("global-status").textContent, "Dataset loaded (5/5 endpoints)");

  // 3. Incident-to-heatmap navigation
  const incRows = byId.get("incidents-tbody").children;
  assert.strictEqual(incRows.length, 1);
  const inspectBtn = incRows[0].children[7].children[0];
  inspectBtn.dispatchEvent({ type: "click" });
  assert.strictEqual(byId.get("heatmap-selection-banner").hidden, false);
  assert(byId.get("heatmap-selection-banner").textContent.includes("MH7628"));
  assert(byId.get("heatmap-viewport").scrolledTo !== null);

  // 4. Sleeping-cell-to-heatmap navigation
  const scCards = byId.get("sleeping-grid").children;
  assert.strictEqual(scCards.length, 1);
  const locateBtn = scCards[0].children[0].children[1];
  locateBtn.dispatchEvent({ type: "click" });
  assert(byId.get("heatmap-selection-banner").textContent.includes("MH2400-1"));

  // 5. Data gap labelling (separate from incidents)
  const gapRows = byId.get("gaps-tbody").children;
  assert.strictEqual(gapRows.length, 1);
  assert(gapRows[0].textContent.includes("No data — not counted as an outage"));

  // 6. Heatmap status rendering supports all 5 status codes without throwing
  const tileCtx = new MockElement("canvas").getContext("2d");
  for (let codeVal = 0; codeVal <= 4; codeVal++) {
    context.drawStatusTile(tileCtx, codeVal, 0, 0, 5, 11);
  }
  assert(tileCtx._ops.length > 5);

  // 7. Partial endpoint failure resilience: /api/data-gaps failing leaves summary intact
  context.fetch = async (url) => {
    if (url === "/api/data-gaps") {
      return { ok: false, status: 503, json: async () => ({ detail: "Simulated failure" }) };
    }
    return { ok: true, status: 200, json: async () => samplePayloads[url] };
  };
  await context.loadAllData();
  assert(byId.get("global-status").textContent.includes("Partial load (4/5"));
  assert.strictEqual(byId.get("kpi-total-traffic").textContent, "69,178.45\u00A0GB");
  assert(byId.get("gaps-state").textContent.includes("Simulated failure"));
})();
"""
    proc = subprocess.run(
        ["node", "-e", node_script, str(app_js_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Node frontend check failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
