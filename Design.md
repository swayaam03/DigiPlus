# DigiPlus RAN Analytics — Design System (`Design.md`)

This document specifies the visual system, interaction architecture, layout rules, and reusable CSS/DOM conventions of the DigiPlus Mobile Network KPI Analytics Console.

---

## 1. Project Visual Identity

DigiPlus is a **telecom Radio Access Network (RAN) operations & analytics console** built for shift handover and engineering triage. Its visual language pairs calm, near-white daylight clarity with lavender analytical surfaces, structured purple series accents, and restrained pink comparison highlights—balancing high-density network telemetry with zero visual clutter.

---

## 2. Design Goals

- **Operational clarity over decoration:** Present real MongoDB KPI totals, outage severity, vendor load, and cell-level anomalies without generic landing-page bloat or fabricated numbers.
- **High information density without fatigue:** Near-white canvas (`#F7F7FB`) and subtle borders (`#E7E5F2`) keep tables, 480 × 576 matrices, and multi-series SVGs comfortable during shift reviews.
- **Zero frontend build friction:** Pure semantic HTML5, CSS custom properties, vanilla JavaScript (`static/app.js`), HTML Canvas, and inline SVG DOM construction—served directly by FastAPI.
- **Colour-vision safety & explicit empty semantics:** Every heatmap state pairs colour with geometry/pattern, and missing telemetry never looks like equipment downtime (`avail_sec = 0`).

---

## 3. Colour Palette (HEX Tokens)

Defined in `:root` inside `static/styles.css` with `color-scheme: light`:

| Token | HEX | Usage |
|---|---|---|
| `--bg-page` | `#F7F7FB` | Global page background, input base, `<meta name="theme-color">` |
| `--bg-surface` | `#FFFFFF` | Primary cards, table surfaces, nav track, sticky heatmap labels |
| `--bg-lavender` | `#F3F0FF` | Highlight KPI card, loading banners, active chips, gap policy box |
| `--bg-lavender-soft` | `#FAF8FF` | Table sticky header, heatmap time axis, vendor chip cards |
| `--bg-muted` | `#F1EFF9` | Chart track backgrounds |
| `--text-primary` | `#141124` | Primary headings, KPI numerals, active nav pill background, tooltips |
| `--text-secondary` | `#5E5A75` | Descriptions, labels, secondary chart axes |
| `--text-muted` | `#76708E` | Metadata captions, axis ticks |
| `--border-subtle` | `#E7E5F2` | Card hairlines, table borders, chart gridlines |
| `--border-strong` | `#D5D0E8` | Form control borders, viewport frame, secondary buttons |
| `--accent-purple` | `#6D28D9` | Primary brand mark, primary buttons, primary chart series, focus ring |
| `--accent-purple-dark` | `#4C1D95` | Selected row/banner emphasis |
| `--accent-purple-hover` | `#5B21B6` | Primary button hover state |
| `--accent-purple-soft` | `#EDE9FE` | Chip borders and active highlight fills |
| `--accent-pink` | `#EC4899` | Secondary chart accent (Mean PRB line, Vendor PRB bar, Day 2 comparison, 80–100% PRB buckets) |
| `--accent-pink-soft` | `#FCE7F3` | Sleeping-cell badge fill |
| `--status-danger` | `#DC2626` | Unplanned outage KPI top border, unplanned badges, Down tiles |
| `--status-planned` | `#4F46E5` | Planned maintenance KPI top border, planned badges, Planned tiles |
| `--status-sleeping` | `#D97706` | Sleeping heatmap amber tile |
| `--status-ok` | `#059669` | API loaded status pill & healthy worker completion badge |

---

## 4. Typography and Hierarchy

- **Font stack:** `--font-sans: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif` (loaded via Google Fonts `<link rel="preconnect">` + `display=swap`).
- **Monospace stack:** `--font-mono: ui-monospace, "Cascadia Code", "Segoe UI Mono", monospace` (for site/cell chips and ID pills).
- **Scale & Weights:**
  - Brand Title (`.brand-title`): `18px`, `700`, letter-spacing `-0.02em`.
  - Page Title (`.page-title`): `22px`, `700`, letter-spacing `-0.025em`, `text-wrap: balance`.
  - Page Lead (`.page-lead`): `13.5px`, `400`, `--text-secondary`, `max-width: 78ch`.
  - Section / Panel Title (`.panel-title`): `16px`, `600`, letter-spacing `-0.015em`.
  - KPI Numeral (`.kpi-value`): `26px`, `700`, line-height `1.15`, `tabular-nums`.
  - Body & Table Cells: `14px` base, `13px` dense tables/inputs, `12px` labels, `11px` metadata captions.
- **Numeric Precision:** `.tabular` (`font-variant-numeric: tabular-nums`) is applied to all counts, GB values, percentages, timestamps, and table columns so digits never jitter.

---

## 5. Spacing System

Layout uses a consistent `4px`-based rhythm:
- Outer workspace container (`max-width: 1480px`): `24px` horizontal padding (`14px` on mobile `<=720px`).
- Header stack gap: `12px` vertical (`14px 24px 12px` padding).
- Page stack gap (`.page-view`): `20px` between header, KPI grid, chart grids, and tables.
- Grid gutters: `14px` (KPI cards), `18px` (2-column chart/digest grids), `16px` (worker overview cards).
- Panel padding: `20px`; KPI card padding: `16px 18px`; inner metric boxes: `9px 12px`; table cell padding: `11px 14px`.

---

## 6. Card and Container Styles

- **Surface & Corners:** `--radius-card: 18px` on all `.panel`, `.kpi-card`, `.sleeping-card`, and `.worker-card` containers (within the 16–22px SaaS range); `--radius-inner: 12px` for nested digest/metric boxes; `14px` for tables and viewport frames.
- **Elevation:** Restrained dual-layer ambient shadow `--shadow-card: 0 1px 2px rgba(20, 17, 36, 0.04), 0 8px 24px rgba(109, 40, 217, 0.05)` rising subtly on hover to `--shadow-hover`.
- **Card Variants:**
  - `.kpi-card-lavender`: tinted `#F3F0FF` fill for primary volume/hero cards.
  - `.kpi-card-danger` / `.kpi-card-planned` / `.kpi-card-sleeping`: subtle `3px` top accent stripe preserving white clarity.

---

## 7. Navigation Design and Animation Behaviour

- **Single Horizontal Bar (`.primary-nav` -> `.nav-track`):** Houses all 7 top-level routes inside a white pill track:
  1. `Overview` (`#/overview`)
  2. `Analytics` (`#/analytics`)
  3. `Incidents` (`#/incidents`)
  4. `Sleeping Cells` (`#/sleeping-cells`)
  5. `Heatmap` (`#/heatmap`)
  6. `Data Gaps` (`#/data-gaps`)
  7. `Workers` (`#/workers` + dynamic `#/workers/<n>`)
- **Gliding Active Pill (`#nav-pill-indicator`):** Absolutely positioned behind links (`z-index: 0`), coloured `--text-primary` (`#141124`) with white active label (`#FFFFFF`). On route switch, `positionNavPill(activeLink)` updates `width` and `transform: translateX(offsetLeft)` transitioned over `240ms cubic-bezier(0.22, 1, 0.36, 1)`.
- **State Preservation & History:** Uses URL hash routing (`window.location.hash` + `hashchange` listener), supporting browser Back/Forward without page reloads, updating `aria-current="page"` and `document.title`, and snapping again on `window.resize` and `document.fonts.ready`.
- **Reduced Motion:** `@media (prefers-reduced-motion: reduce)` removes all pill/page/hover transitions cleanly.

---

## 8. Page-by-Page Layout Descriptions

1. **Overview (`#/overview`):**
   - 6-column KPI row (`Clean Readings`, `Total Traffic`, `Unplanned Incidents`, `Planned Incidents`, `Mean PRB`, `Sleeping Cells`).
   - 2-column chart row: Hourly Download Traffic (purple bars) + Hourly Mean PRB (pink line with soft area fill).
   - 2-column shift digest: top 5 Priority Incidents + Confirmed Sleeping Cells & Telemetry Completeness callout.
2. **Analytics (`#/analytics`):**
   - 4-card summary row (`48h Total Traffic`, `Mean PRB Load`, `Counter Restarts`, `Telemetry Completeness`).
   - Full-width tall 48h Hourly Traffic SVG bar chart.
   - 2-column breakdown: Traffic & Mean PRB by Vendor (grouped bar chart + `ALPHA`/`BRAVO`/`CHARLIE` cards) alongside 10%-bucket PRB Distribution histogram.
   - Top Counter-Restart cell chips + searchable, vendor-filterable, sortable 480-cell explorer table with click/button navigation to `#/heatmap`.
3. **Incidents (`#/incidents`):**
   - 3-card header (`Total Site Incidents`, `Unplanned Outages`, `Planned Maintenance`).
   - Filterable & sortable Incident Queue keeping unplanned outages first by default, with clickable cell chips jumping directly to `#/heatmap`.
4. **Sleeping Cells (`#/sleeping-cells`):**
   - 3-card summary (`Confirmed Sleeping Cells`, `Confirmed Windows`, `Near-Miss Windows`).
   - Responsive card grid showing **one merged card per sleeping cell**, proportional Day 1 (purple) vs Day 2 (pink) traffic bar SVG, RRC & Call Attempts comparison, Peer Activity summary, clickable window chips -> `#/heatmap`, and detection reason.
5. **Heatmap (`#/heatmap`):**
   - Search/Locate input + Clear Selection button.
   - 5-state accessible legend + selection banner.
   - 480 × 576 Canvas viewport with sticky `Site / Cell` corner, sticky IST time axis (1-hour minor ticks every `12` slots / `60px` and non-overlapping 3-hour major IST labels every `36` slots / `180px`), sticky row labels, offscreen matrix cache (`baseMatrixCanvas`), DPR scaling, and hover tooltip showing live evidence.
6. **Data Gaps (`#/data-gaps`):**
   - 3-card summary (`Site-Wide Gaps`, `Total Missing Slots`, `Affected Sites`).
   - Telemetry Quality Policy banner explaining why missing readings are never outages.
   - Clean empty banner when `total_gaps === 0`, or site gap table with explicit `No data — not counted as an outage` badges and `Inspect Gap` buttons -> `#/heatmap`.
7. **Workers (`#/workers` and `#/workers/<n>`):**
   - 4 summary cards (`Configured Workers`, `Sites Routed`, `Run Telemetry`, `Last Run Duration`).
   - Dynamic selector tabs (`All Workers`, `Worker 1` … `Worker N`) driven strictly by `configured_workers` from `/api/workers`.
   - Card grid for all workers + dedicated per-worker detail panel displaying genuine stored metrics or `"Not recorded"` for unpersisted execution stats, plus a searchable grid of deterministically assigned sites (`CRC32(site_id) % workers`) and per-site stored reading counts.

---

## 9. Chart Design Rules

- **Primary series:** `#6D28D9` (purple) / `#8B5CF6` (secondary day/period tint), rounded bar tops (`rx: 4`–`6`).
- **Secondary / Comparison series:** `#EC4899` (pink) with `rgba(236, 72, 153, 0.14)` area fills or high-utilization bucket emphasis (`>= 80%`).
- **Gridlines & Axes:** `1px` `#E7E5F2` horizontal rules, `--text-muted` `#76708E` tabular numeric axis labels, and native SVG `<title>` hover tooltips.
- **No fabricated time series:** Charts render strictly from MongoDB-backed arrays returned by `/api/analytics` and `/api/sleeping-cells`.

---

## 10. Heatmap Status Representation

All five statuses combine high-contrast colour with a distinct tile pattern on the 5×12 px tile (`drawStatusTile`):

| Code | Status | Fill | Pattern / Stroke | Meaning |
|---|---|---|---|---|
| `1` | Up | `#10B981` | Solid | Reading exists, normal operation |
| `2` | Down | `#DC2626` | `#FFFFFF` X crosshatch | Reading exists with `avail_sec == 0` |
| `3` | Planned | `#4F46E5` | `#E0E7FF` 45° forward stripe | Planned maintenance incident |
| `4` | Sleeping | `#F59E0B` | `#141124` double dark dots | Stage 4 confirmed sleeping window |
| `0` | Missing | `#E5E7EB` | `#9CA3AF` horizontal center tick | No reading stored (never counted as Down) |

Precedence for existing readings: `Planned (3) > Down (2) > Sleeping (4) > Up (1)`.

---

## 11. Worker Page Structure

- Driven dynamically by `GET /api/workers`: renders `Worker 1` through `Worker N` matching `Settings.workers` (default `4`).
- Deterministic site membership uses `route_site_to_worker(site_id, workers)` (`zlib.crc32(site_id.encode("utf-8")) % workers`).
- Stored reading counts per site and per worker are aggregated live from MongoDB `readings`.
- Run telemetry (`rows_processed`, `batches_processed`, `duplicates_resolved`, `finalized_written`, `duration_seconds`, `throughput_rows_per_sec`, `status`, `errors`) is read from `worker_runs._id == "latest_run"` only when present and matching `configured_workers`; otherwise every unrecorded execution field renders `"Not recorded"` honestly.

---

## 12. Responsive Behaviour

- **Desktop (`> 1120px`):** 6-column Overview KPI row, 2-column chart/digest grids, multi-column Worker & Sleeping Cell grids.
- **Tablet (`<= 1120px`):** Overview KPIs wrap cleanly to 3 columns; 2-column chart/digest/analytics grids collapse to single-column full width.
- **Mobile (`<= 720px`):** Horizontal padding narrows to `14px`; KPI grids stack into 2 columns; nav bar scrolls horizontally smoothly (`overflow-x: auto`); form inputs expand to `100%` width without horizontal page overflow (`overflow-x: clip` + `min-width: 0`).

---

## 13. Interaction and Animation Guidelines

- **Allowed transitions:** Explicit properties only (`transform`, `width`, `opacity`, `color`, `background-color`, `border-color`, `box-shadow`). Never `transition: all`.
- **Smooth navigation:** Nav pill glide (`240ms cubic-bezier(0.22, 1, 0.36, 1)`), subtle page fade-in (`180ms ease-out`), subtle `-2px` card hover lift.
- **Cross-view navigation:** Clicking any Incident row/cell chip, Overview alert, Analytics cell row/restart chip, Sleeping Cell window chip, or Data Gap Inspect button automatically switches to `#/heatmap`, updates URL hash for Back navigation, highlights both row label and exact time-slot rectangle, and scrolls `#heatmap-viewport` cleanly into view.

---

## 14. Accessibility Requirements

- Skip link (`.skip-link`) jumps straight to `#main-content` (`scroll-margin-top: 120px`).
- Distinct `:focus-visible` `2px solid #6D28D9` outline on every link, button, tab, input, and select.
- Semantic landmarks (`<header>`, `<nav aria-label="...">`, `<main>`, `<section aria-labelledby="...">`) and `aria-current="page"` on the active tab.
- Every `<input>` and `<select>` has a paired `<label for="...">`, `autocomplete="off"`, and `spellcheck="false"` on technical cell/site filters.
- Live status announcements use `aria-live="polite"`.
- Zero `innerHTML` usage anywhere in `static/app.js`; all API strings and SVGs use safe DOM APIs (`textContent`, `createElement`, `createElementNS`).

---

## 15. Frontend File Structure

```
static/
├── index.html   # Semantic 7-page shell, Google Fonts preconnect, header + nav track + containers
├── styles.css   # Light-mode design tokens, pill track, KPI cards, tables, responsive & reduced-motion rules
└── app.js       # Hash router, animated pill logic, Fetch loader, pure-DOM SVG charts, Canvas heatmap, Workers view
```

---

## 16. API Integration Conventions

All endpoints are read-only JSON (`GET`) backed by MongoDB:
- `/api/summary` — Shift KPI summary (`analytics_summary`).
- `/api/analytics` — Hourly time series, vendor totals, PRB 10% histogram, counter restarts, and per-cell table (`readings` + `analytics_summary`).
- `/api/incidents` — Unplanned-first site outages (`incidents`).
- `/api/sleeping-cells` — Cell-merged sleeping diagnostics (`sleeping_cells`).
- `/api/heatmap` — Compact `480 × 576` slot status matrix (`readings`, `incidents`, `sleeping_cells`, `cells.csv`).
- `/api/data-gaps` — Full-site missing slot intervals (`readings`, `cells.csv`).
- `/api/workers` — Deterministic site routing + stored counts + optional `worker_runs._id == "latest_run"` telemetry.

Every endpoint loads independently (`Promise.all`), so failure in one endpoint shows a scoped `.error-banner` with a `Retry` button without hiding other functioning views.

---

## 17. Components and Reusable CSS Classes

| Class | Purpose |
|---|---|
| `.nav-track`, `.nav-pill-indicator`, `.nav-link` | Top pill navigation container, animated dark indicator, and route links |
| `.page-view`, `.page-header`, `.page-title`, `.page-lead` | Hash-routed page section wrapper and consistent page header hierarchy |
| `.kpi-grid`, `.kpi-card`, `.kpi-card-lavender`, `.kpi-card-danger`, `.kpi-card-planned`, `.kpi-card-sleeping` | Standardized metric cards and semantic top-accent variants |
| `.panel`, `.panel-header`, `.panel-title`, `.panel-note` | Rounded `18px` content surface containers |
| `.chart-stage`, `.chart-svg`, `.chart-legend` | Responsive SVG chart container and purple/pink legend bar |
| `.data-table`, `.table-wrap`, `.clickable-row` | Sticky-header scrollable tables with interactive row hover |
| `.badge`, `.badge-unplanned`, `.badge-planned`, `.badge-sleeping`, `.badge-gap`, `.badge-ok`, `.cell-chip` | Semantic classification badges and interactive cell matrix jump chips |
| `.loading-banner`, `.empty-banner`, `.error-banner`, `.selection-banner`, `.gap-policy-banner` | Consistent loading, empty, error-retry, heatmap selection, and policy banners |
| `.worker-selector-bar`, `.worker-tab`, `.worker-card`, `.worker-site-pill` | Dynamic Worker 1..N switcher tabs, summary cards, and site allocation grid |
