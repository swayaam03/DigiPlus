DGP1.eyJ2IjoxLCJyIjoiMjMxMDUwIiwibiI6IlN3YXlhbSBLYW5kYXJrYXIiLCJzIjoxNzk3MjI3MTczNzAxLCJhIjp7ImExIjoiMjczNTYzIiwiYTIiOiIyNzM1NjMiLCJhMyI6IjE5IiwiYTQiOiI0Mi4wOCIsImE1IjoiTUgyNDAwLTEsTUgzMjczLTMsTUg1Nzc1LTEsTUg2NDk5LTIsTUg3MTI2LTIsTUg5Nzc0LTEiLCJhNiI6IjI3Myw2MjkiLCJhNyI6IjE3In0sInQiOnsiYTEiOls2NTA3NTg0LDY1MDc1ODRdLCJhMiI6WzY1MTczMDksNjUxNzMwOV0sImEzIjpbNjUyNjczMyw2NTI2NzMzXSwiYTQiOls2NTMyMzA4LDY1MzIzMDhdLCJhNSI6WzY1Mzg2ODksNjUzODY4OV0sImE2IjpbNzU4MDA0OSw3NTgwMDQ5XSwiYTciOls3NTg2MDUxLDc1ODYwNTFdfSwiY3IiOjU0MDQ3NzAsImciOjkxNjk3MDV9.16mlhfg


 A1=273629 | A2=69186.05 | A3=17 | A4=42.08 | A5=MH2400-1,MH3273-3,MH5775-1,MH6499-2,MH7126-2,MH9774-1 | A6=273629 | A7=17 | SHA256=bcebd5575e5ef9b0

# Mobile Network KPI Analytics & Incident Detection Pipeline

## 1. Project Title and Overview

**Mobile Network KPI Analytics & Incident Detection Pipeline** processes 48 hours of 5-minute mobile network KPI telemetry across 480 cells (160 sites), deduplicates late-arriving and duplicate readings, computes traffic and vendor-normalized PRB metrics, detects cell/site incidents against maintenance windows, identifies suspected sleeping cells, and presents results via FastAPI and an HTML/CSS/JS monitoring console.

The project is built incrementally across six stages. **Stage 1** implements streaming CSV ingestion, site-partitioned multiprocessing with bounded queues, 2-hour watermark slot buffering and duplicate resolution, and idempotent MongoDB persistence. **Stage 2** adds chronological per-cell download traffic delta calculations (including counter restarts), vendor-specific PRB normalization, and persistent analytics summary metrics. **Stage 3** detects cell outages, merges overlapping site-level incidents under half-open `[start, end)` semantics, classifies incidents against IST-to-UTC maintenance windows, and enforces decommissioning boundaries. **Stage 4** detects Day 2 sleeping cells against Day 1 baselines with strict 5-minute traffic validity, same-site peer validation, near-miss inspection reporting, and a single `run_all.py` end-to-end runner for Stages 1–4. **Stage 5** adds a read-only FastAPI backend and a dark-mode HTML/CSS/JavaScript NOC engineer console with a 480 × 576 Canvas heatmap, IST display, sleeping-cell charts, and site-wide data-gap reporting. **Stage 6 (final)** completes full-dataset 1-worker vs 4-worker parity validation, idempotency hash verification, worker-crash recovery hardening, repeated performance benchmarking, and business-rule traceability.

## 2. Architecture Diagram

```text
Python CSV Reader (streaming, no pandas)
       |
       v
Site-Based Router (deterministic CRC32 % N)
       |
       v
Bounded Multiprocessing Queues (batch ~1,000 rows)
       |
       v
Worker 1 | Worker 2 | ... | Worker N
  - Per-worker SlotBuffer (2-hour watermark)
  - Duplicate resolution (highest ingest_seq)
  - Chronological slot finalization + EOF flush
       |
       v
MongoDB (1 MongoClient per worker, bulk upserts)
       |
       v
FastAPI (Stage 5)
       |
       v
HTML Dashboard (Stage 5)
```

## 3. Technology Stack

- **Language:** Python 3.14
- **Concurrency:** `multiprocessing` (`spawn` context, bounded `Queue`)
- **Configuration:** `pydantic`, `pydantic-settings`, `python-dotenv`
- **Database:** MongoDB 8.x (`pymongo` 4.x) via Docker Compose or local MongoDB service
- **Testing:** `pytest`, `httpx` (`TestClient`), Node.js (optional JS DOM harness)
- **Web / UI (Stage 5):** `fastapi`, `uvicorn`, plain HTML/CSS/vanilla JavaScript (Canvas & SVG)

## 4. Dataset Description

Input CSVs live in the project root (excluded from Git via `.gitignore`):

| File | Rows | Columns | Notes |
| --- | --- | --- | --- |
| `kpi_5min.csv` | 279,007 | `ingest_seq`, `ts`, `cell_id`, `dl_bytes_total`, `prb_util`, `rrc_conn`, `drop_calls`, `call_attempts`, `avail_sec` | UTC ISO-8601 `Z` timestamps (`2026-12-07T00:00:00Z` to `2026-12-08T23:55:00Z`), sorted by `ingest_seq`; 5,444 duplicate `(cell_id, ts)` rows; max out-of-order lag 6,900s (1.92 hours); 1,452 empty `prb_util` values. |
| `cells.csv` | 480 | `cell_id`, `site_id`, `cluster`, `vendor`, `band_mhz`, `status`, `decommissioned_at` | 160 sites × 3 cells (`700`, `1800`, `2300` MHz); vendors `ALPHA` (201), `BRAVO` (162), `CHARLIE` (117); 4 decommissioned cells. |
| `maintenance.csv` | 10 | `ticket`, `site_id`, `activity`, `start_ist`, `end_ist` | Maintenance windows in IST (`YYYY-MM-DD HH:MM`). |

## 5. Business Rules

- **R1 — Duplicate readings:** Retain at most one reading per `(cell_id, ts)` slot, selecting the row with the highest `ingest_seq`. *(Implemented in Stage 1)*
- **R2 — Late arrivals:** Rows can arrive up to 2 hours after their slot timestamp; finalize a slot only when `(newest_observed_ts - slot_ts) > 7200s`, and flush all remaining buffered slots at EOF in chronological order. *(Implemented in Stage 1)*
- **R3 — Traffic calculation:** Running `dl_bytes_total` counter delta per cell processed chronologically (`ts`), with `0` on the cell's first reading, `current - previous` on normal increments, and `current` on counter restarts (`current < previous`). Converted at aggregation using `1 GB = 1,000,000,000 bytes`. *(Implemented in Stage 2)*
- **R4 — Availability:** Cell is down only when `avail_sec == 0`; missing slots or `avail_sec > 0` are not downtime and break any consecutive down run. *(Implemented in Stage 3)*
- **R5 — Incidents:** Originally `>= 2` consecutive 5-minute down slots; **updated by Change Request A7 to `>= 3` consecutive 5-minute down slots** (`[ts, ts + 5 min)`) for the same cell. Overlapping same-site intervals `[start, end)` merge (`start_a < end_b and start_b < end_a`), while touching intervals remain separate. *(Implemented in Stage 3, updated in A7)*
- **R6 — Maintenance:** Site-level merged incidents completely inside a matching `site_id` maintenance window (`incident_start >= maint_start` and `incident_end <= maint_end`, after converting IST to UTC via `- 5h30m`) are `planned`; all others are `unplanned`. *(Implemented in Stage 3)*
- **R7 — PRB utilization:** Vendor-based conversion (`CHARLIE` multiplied by 100; `ALPHA` and `BRAVO` kept as `0–100`), preserving empty `prb_util` as `None` and excluding missing values from the mean PRB denominator. *(Implemented in Stage 2)*

## 6. Project Folder Structure

```text
DigiPlus/
├── .env.example
├── .gitignore
├── docker-compose.yml
├── requirements.txt
├── README.md
├── Design.md                 # Visual system, colour palette, navigation, and component guide
├── run_all.py                # Single command to run Stages 1-4 sequentially
├── api/
│   ├── __init__.py
│   ├── main.py               # FastAPI app & static console mounting
│   ├── routes.py             # Read-only /api/* endpoints & DB dependency injection
│   ├── schemas.py            # Pydantic response schemas
│   ├── services.py           # Read-only MongoDB query & aggregation services
│   └── time_utils.py         # UTC ISO formatting & 5-minute time-axis helpers
├── static/
│   ├── index.html            # Light-mode 7-page SaaS analytics console shell
│   ├── styles.css            # Lavender/purple/pink design system, pill nav, responsive grid
│   └── app.js                # Hash router, gliding nav pill, pure-DOM SVG charts, Canvas heatmap
├── scripts/
│   ├── run_pipeline.py       # CLI entrypoint for Stage 1 ingestion
│   ├── run_stage2.py         # CLI entrypoint for Stage 2 traffic & PRB analytics
│   ├── run_stage3.py         # CLI entrypoint for Stage 3 incident detection
│   ├── run_stage4.py         # CLI entrypoint for Stage 4 sleeping-cell detection
│   ├── recover_late.py       # CLI entrypoint for A6/A7 late-row recovery & 3-slot incidents
│   ├── generate_receipt.py   # Generates RECEIPT.txt and README line 1 receipt
│   └── verify_stage6.py      # Stage 6 1-vs-4 worker parity, idempotency, & benchmark suite
├── src/
│   ├── __init__.py
│   ├── config.py             # Pydantic settings (workers, queues, MongoDB, Stage 4 thresholds)
│   ├── models.py             # Dataclasses and UTC/float parsing helpers
│   ├── metadata.py           # cells.csv loader
│   ├── reader.py             # Streaming csv.DictReader (no pandas)
│   ├── router.py             # Deterministic CRC32 site_id -> worker routing
│   ├── deduplicator.py       # SlotBuffer, R1 duplicate resolution, R2 2-hour watermark
│   ├── metrics.py            # Pure R3 traffic delta and R7 PRB normalization rules
│   ├── incidents.py          # Pure R4/R5/R6 down-slot, merging, and maintenance rules
│   ├── late_recovery.py      # Authorised A6 late-row recovery & targeted recomputation
│   ├── sleeping_cells.py     # Pure Stage 4 sleeping-cell & near-miss detection rules
│   ├── storage.py            # MongoDB index setup, bulk upserts, incidents/sleeping sync
│   ├── worker.py             # Multiprocessing worker process loop
│   ├── pipeline.py           # Coordinator orchestrating reader, queues, and workers
│   ├── stage2_processor.py   # Streaming MongoDB cursor -> bulk Stage 2 updater
│   ├── stage3_processor.py   # Streaming Stage 3 incident detector & classifier
│   └── stage4_processor.py   # Streaming Stage 4 sleeping-cell detector & reporter
└── tests/
    ├── __init__.py
    ├── test_stage1.py        # Stage 1 unit and integration tests
    ├── test_stage2.py        # Stage 2 unit and integration tests
    ├── test_stage3.py        # Stage 3 unit and integration tests
    ├── test_stage4.py        # Stage 4 unit and integration tests
    ├── test_stage5_api.py    # Stage 5 FastAPI endpoint & edge-case tests
    ├── test_stage5_frontend.py # Stage 5 static asset & JS DOM behavior tests
    ├── test_stage6.py        # Stage 6 worker-crash recovery, abort, & canonical parity tests
    └── test_change_request_a6_a7.py # A6 late-row recovery & A7 3-slot incident tests
```

## 7. Installation Instructions

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## 8. Environment Setup

Copy `.env.example` to `.env` and adjust values if needed:

```bash
copy .env.example .env
```

Default settings connect to `mongodb://localhost:27017` using database `digiplus_kpi`.

## 9. MongoDB Docker Setup

A `docker-compose.yml` is provided to run MongoDB 8.0 locally:

```bash
docker compose up -d
```

If MongoDB is already installed and running as a local service on port `27017` (as on the current development machine), the pipeline connects to `mongodb://localhost:27017` directly without Docker.

## 10. How to Run the Pipeline

Run Stage 1 on the full dataset (`kpi_5min.csv` and `cells.csv`):

```bash
python scripts/run_pipeline.py --workers 4 --drop-existing
```

To verify idempotent rerun behavior without dropping existing documents:

```bash
python scripts/run_pipeline.py --workers 4
```

Run Stage 2 (traffic calculation and PRB normalization on MongoDB `readings`):

```bash
python scripts/run_stage2.py
```

Stage 2 is idempotent and can be rerun safely (replaces `traffic_bytes`, `normalized_prb`, and the `analytics_summary` document without double-counting).

Run Stage 3 (incident detection, site-level merging, and maintenance classification):

```bash
python scripts/run_stage3.py
```

Stage 3 is idempotent and cleans up any stale incident documents safely while preserving `readings` and Stage 2 `analytics_summary` metrics.

Run Stage 4 (sleeping-cell detection, candidate & near-miss console inspection, and MongoDB sync):

```bash
python scripts/run_stage4.py
```

Run all Stages 1–4 sequentially in one command:

```bash
python run_all.py --drop-existing
```

To run Stages 1–4 idempotently without dropping existing `readings`:

```bash
python run_all.py
```

Start the Stage 5 FastAPI backend and NOC Engineer Console:

```bash
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Apply Change Request A6/A7 incremental late-row recovery (`kpi_late.csv`, without re-reading `kpi_5min.csv`):

```bash
python scripts/recover_late.py
python scripts/generate_receipt.py
```

Open the console at `http://127.0.0.1:8000/` (interactive API docs at `http://127.0.0.1:8000/docs`).

## 11. How to Configure Workers

Set `WORKERS` in `.env` or pass `--workers N` on the CLI:

```bash
python scripts/run_pipeline.py --workers 1
python scripts/run_pipeline.py --workers 4
```

Optional tuning flags:
- `--batch-size` (default `1000`): rows buffered per worker before enqueueing.
- `--queue-maxsize` (default `16`): max batches queued per worker for backpressure.

## 12. How to Run Tests

```bash
python -m pytest -v
```

## 13. Database Schema

### `readings` collection (Stage 1 + Stage 2)

- **Unique compound index:** `{ cell_id: 1, ts: 1 }` (`uniq_cell_ts`)
- **Secondary index:** `{ site_id: 1, ts: 1 }` (`idx_site_ts`)
- **Stage 1 fields:** `cell_id`, `site_id`, `cluster`, `vendor`, `band_mhz`, `ts` (UTC BSON Date), `ingest_seq`, `dl_bytes_total`, `prb_util_raw`, `rrc_conn`, `drop_calls`, `call_attempts`, `avail_sec`.
- **Stage 2 fields added:**
  - `traffic_bytes` (`int`): download bytes carried during the 5-minute slot (`0` on first reading, `current - previous` normally, `current` on counter restart).
  - `normalized_prb` (`float | null`): vendor-normalized PRB utilization (`0–100`), or `null` when `prb_util_raw` is missing.

### `analytics_summary` collection (Stage 2 + Stage 3 + Stage 4)

- **Document `_id`:** `"kpi_summary"`
- **Stage 2 fields:** `total_traffic_bytes`, `total_traffic_gb`, `mean_prb`, `readings_processed`, `prb_readings_included`, `counter_restarts`, `updated_at`.
- **Stage 3 fields added (via `$set`, preserving Stage 2 fields):** `cell_incidents_count`, `site_incidents_count`, `planned_incidents_count`, `unplanned_incidents_count` (A3), `decommissioned_cells_count`, `stage3_updated_at`.
- **Stage 4 fields added (via `$set`, preserving Stage 2–3 fields):** `sleeping_cells_count`, `sleeping_cell_ids`, `sleeping_cells_csv` (A5), `sleeping_windows_count`, `near_miss_windows_count`, `stage4_updated_at`.

### `incidents` collection (Stage 3)

- **Unique indexes:** `{ incident_id: 1 }` (`uniq_incident_id`) and `{ site_id: 1, start_ts: 1, end_ts: 1 }` (`uniq_site_interval`).
- **Secondary index:** `{ classification: 1 }` (`idx_classification`).
- **Document fields:** `incident_id`, `site_id`, `start_ts` (UTC), `end_ts` (UTC), `duration_minutes`, `classification` (`"planned"` or `"unplanned"`), `maintenance_ticket` (`str | null`), `contributing_cell_ids`, `cell_incidents` (list of contributing cell-level `{ cell_id, start_ts, end_ts, duration_minutes, slot_count }`), `created_at`, `updated_at`.

### `sleeping_cells` collection (Stage 4)

- **Primary key `_id`:** Deterministic `"{cell_id}_{YYYYMMDDTHHMMSSZ}_{YYYYMMDDTHHMMSSZ}"`.
- **Secondary indexes:** `{ cell_id: 1, start: 1 }` (`idx_cell_start`) and `{ site_id: 1 }` (`idx_sleeping_site`).
- **Document fields:** `cell_id`, `site_id`, `start` (UTC), `end` (UTC), `duration_minutes`, `consecutive_slots`, `day1_traffic_bytes`, `day2_traffic_bytes`, `day1_average_traffic_bytes`, `day2_average_traffic_bytes`, `traffic_ratio`, `rrc_conn_evidence` (`day1_total`, `day2_total`, `day1_avg`, `day2_avg`, `day1_values`, `day2_values`), `call_attempts_evidence` (`day1_total`, `day2_total`, `day1_avg`, `day2_avg`, `day1_values`, `day2_values`), `peer_evidence` (`total_peers`, `active_peers`, `active_peer_ratio`, `passed`, `peers`), `is_decommissioned`, `reason`, `thresholds`, `created_at`, `updated_at`.

### `worker_runs` collection (Optional Stage 1 Execution Telemetry)

- **Document `_id`:** `"latest_run"` (persisted on Stage 1 pipeline completion by `src/pipeline.py`).
- **Document fields:** `workers_count`, `recorded_at_utc`, `total_duration_seconds`, `raw_rows_read`, `workers` (list of `{ worker_id, raw_received, batches_processed, duplicates_resolved, finalized_written, late_after_finalize, duration_seconds, throughput_rows_per_sec, status, errors }`).
- **Missing telemetry behaviour:** When `worker_runs._id == "latest_run"` is absent or mismatches `Settings.workers`, `/api/workers` and the Workers console pages display `"Not recorded"` honestly for execution metrics while showing real deterministic `CRC32(site_id) % workers` assignments and MongoDB `readings` counts per site.

## 14. API Documentation

The FastAPI backend (`api/`) is strictly **read-only**—it reads precomputed Stage 1–4 MongoDB collections without modifying data or rerunning detection rules. All API timestamps are machine-readable UTC ISO-8601 strings (`Z`) while the console formats every timestamp in **IST (`Asia/Kolkata`)**.

| Endpoint | MongoDB Collections Used | Purpose & Response Behavior |
| --- | --- | --- |
| `GET /api/summary` | `analytics_summary`, `readings` (min/max `ts`) | Returns stored clean reading count, total traffic (bytes & GB), unplanned/planned incident counts, mean PRB, sleeping cell counts/IDs, and dataset/freshness timestamps. Returns HTTP `404` if summary has not been generated yet. |
| `GET /api/analytics` | `analytics_summary`, `readings` | Returns 48-hour IST/UTC hourly traffic & mean PRB series, vendor breakdown (`ALPHA`, `BRAVO`, `CHARLIE`), 10%-bucket PRB histogram, counter restart leaders, and per-cell analytics table. |
| `GET /api/incidents` | `incidents` | Returns stored site-level incidents sorted **unplanned first**, then **planned**, ordered chronologically by `start_ts`, including affected cell IDs, duration, and maintenance ticket/reason. |
| `GET /api/sleeping-cells` | `sleeping_cells` | Aggregates stored Stage 4 window documents into **one entry per sleeping cell**, summing total sleeping duration (excluding gaps between separate windows) and merging Day 1 vs Day 2 traffic, `rrc_conn`, `call_attempts`, and peer evidence. |
| `GET /api/heatmap` | `readings`, `incidents`, `sleeping_cells`, `cells.csv` | Returns compact 576-character status strings for all 480 cells (`cell_count`, `slot_count`, `dimensions_valid`, `time_axis`, `rows`) for the HTML Canvas matrix. |
| `GET /api/data-gaps` | `readings`, `cells.csv` | Finds consecutive 5-minute slots where **all** cells of a site lack readings, grouping them into intervals labeled `"No data — not counted as an outage"`. Never classified or counted as outages. |
| `GET /api/workers` | `readings`, `worker_runs`, `cells.csv` | Returns configured worker count (`Settings.workers`), deterministic `CRC32(site_id) % workers` site allocations, stored clean reading counts per site, and persisted execution telemetry (or `"Not recorded"` when absent). |

Database connectivity errors return HTTP `503 Service Unavailable`.

## 15. Console Features & Heatmap Semantics

- **Redesigned 7-Page Analytics Console (`static/index.html`, `static/styles.css`, `static/app.js`, documented in `Design.md`):**
  - **Visual System:** Light-mode telecom SaaS interface (`#F7F7FB` near-white background, `#FFFFFF` and `#F3F0FF` lavender cards, `#6D28D9` purple primary accent, `#EC4899` pink comparison accent, `Inter` typography, `18px` rounded corners, zero `innerHTML`).
  - **Top Pill Navigation & Routing:** Horizontal 7-page pill navigation bar (`Overview`, `Analytics`, `Incidents`, `Sleeping Cells`, `Heatmap`, `Data Gaps`, `Workers`) with an animated gliding active indicator pill (`#nav-pill-indicator`), URL hash routing (`#/overview`, `#/analytics`, `#/incidents`, `#/sleeping-cells`, `#/heatmap`, `#/data-gaps`, `#/workers`, `#/workers/<n>`), browser Back/Forward support via `hashchange`, and `prefers-reduced-motion` support.
  - **Overview (`#/overview`):** 6 KPI cards, hourly traffic bar chart (purple), hourly mean PRB line+area chart (pink/purple), priority outage digest, sleeping-cell summary, and telemetry completeness status.
  - **Analytics (`#/analytics`):** Full 48h hourly traffic chart, vendor-level grouped Traffic vs PRB chart (`ALPHA`, `BRAVO`, `CHARLIE`), 10%-bucket PRB histogram, counter restart chips, and searchable/sortable 480-cell table jumping to `#/heatmap`.
  - **Incidents (`#/incidents`):** Summary counters + unplanned-first filterable/sortable queue with clickable cell chips jumping directly to `#/heatmap`.
  - **Sleeping Cells (`#/sleeping-cells`):** One merged card per confirmed cell, Day 1 (purple) vs Day 2 (pink) comparison chart, RRC/Calls/Peers evidence, clickable window chips -> `#/heatmap`.
  - **Heatmap (`#/heatmap`):** Offscreen-cached HTML Canvas `480 × 576` matrix with sticky site-grouped labels, IST time axis, hover tooltip with evidence, selection highlight box, and 5 color + pattern-coded statuses (accessible for color-vision deficiency):
    1. `0` — **Missing** (neutral slate `#E5E7EB` + hollow horizontal tick): no reading exists for `(cell_id, slot_ts)`. Never treated as Down.
    2. `3` — **Planned** (indigo/purple `#4F46E5` + diagonal stripe): reading exists inside a stored planned maintenance incident.
    3. `2` — **Down** (crimson `#DC2626` + white X crosshatch): reading exists with `avail_sec == 0` outside planned maintenance.
    4. `4` — **Sleeping** (amber `#F59E0B` + dark dotted pattern): reading exists inside a confirmed Stage 4 sleeping-cell window.
    5. `1` — **Up** (emerald green `#10B981` solid): reading exists and is none of the above.
  - **Data Gaps (`#/data-gaps`):** Dedicated policy & gap inspection page showing site-wide missing telemetry intervals labeled `No data — not counted as an outage`, or a clear continuity confirmation banner when 0 gaps exist.
  - **Workers (`#/workers` & `#/workers/<n>`):** Dynamic overview cards and dedicated `Worker 1` … `Worker N` views driven by `Settings.workers`, showing deterministic `CRC32` site assignments, per-site stored MongoDB counts, and genuine execution telemetry (`"Not recorded"` when unpersisted).

*(Browser screenshots were not captured during verification because Chrome remote debugging was not active on the host; endpoint and JS DOM/Canvas verification were executed via `httpx`, FastAPI `TestClient`, and Node.js.)*

## 16. Data Dictionary Correction

- The original data dictionary incorrectly implied uniform `0–100` PRB scaling across all vendors.
- Inspection of `kpi_5min.csv` paired with `cells.csv` (and verified on the 272,150 non-empty clean readings in MongoDB) confirms why it was wrong:
  - `ALPHA` (114,305 readings): `0.0` to `99.5` -> already `0–100` percentage.
  - `BRAVO` (91,808 readings): `0.0` to `99.5` -> already `0–100` percentage.
  - `CHARLIE` (66,037 readings): `0.0` to `0.995` -> stored as a `0–1` ratio, so `CHARLIE` values are multiplied by `100` using the cell's `vendor` field (never guessed from the magnitude of individual readings).

## 17. Assumptions and Edge Cases

- **Watermark rule (R2):** A slot is finalized only when `(newest_observed_ts - slot_ts).total_seconds() > 7200` (strictly greater than 2 hours), ensuring late arrivals up to `1h55m` (and exact `2h00m` boundaries) stay buffered until deduplicated.
- **Per-worker watermark:** Each worker tracks `newest_observed_ts` across the sites assigned to it (`worker_newest_ts <= global_newest_ts`), guaranteeing a worker never finalizes a slot earlier than the global stream watermark, and `EOF` flushes all remaining buffered slots in chronological order.
- **Site-based routing:** `zlib.crc32(site_id.encode("utf-8")) % workers` is used instead of Python's `hash()` so routing is deterministic across runs regardless of `PYTHONHASHSEED`.
- **Empty PRB values:** Parsed as `None` in Stage 1 (`prb_util_raw: null`), preserved as `normalized_prb: null` in Stage 2, and excluded from the mean PRB denominator (1,413 clean readings excluded out of 273,563).
- **Counter restarts (R3):** Because `dl_bytes_total` is a cumulative per-cell counter, whenever `current_counter < previous_counter` in chronological `ts` order, the counter is assumed to have reset to `0` before counting up to `current_counter`, so that slot's traffic equals `current_counter` (88 restarts observed across the dataset).
- **Decommissioned cells in Stage 2:** Readings for decommissioned cells are retained for traffic and PRB calculations per Stage 2 rules.
- **Incident intervals & touching boundary (R5):** Every 5-minute down slot covers `[ts, ts + 5 minutes)`. Consecutive down slots merge into a cell incident `[start, end)` when there are at least 2 consecutive slots with exact 5-minute spacing; normal slots (`avail_sec > 0`) or missing slots (timestamp gap != 5 minutes) break the run. At the site level, two intervals merge if and only if `start_a < end_b and start_b < end_a`; intervals that only touch (`end_a == start_b`) remain separate incidents.
- **Maintenance IST-to-UTC conversion (R6):** `maintenance.csv` timestamps (`YYYY-MM-DD HH:MM`) are naive IST and converted to timezone-aware UTC by subtracting `5 hours 30 minutes`. A merged site incident is `planned` only if `[incident_start, incident_end)` falls completely inside a maintenance window for the same `site_id` (`incident_start >= window.start_utc` and `incident_end <= window.end_utc`).
- **Decommissioned cells in Stage 3:** Readings with `ts >= decommissioned_at` do not start or extend incidents (checked via `cells.csv`, where all 4 decommissioned cells have 0 readings at/after `decommissioned_at` and 0 down slots overall), while historical readings, traffic, and PRB are preserved.

## 18. Features Implemented

- **Stage 1:**
  - Streaming `csv.DictReader` ingestion (`src/reader.py`) with zero pandas usage and constant memory footprint.
  - Cell metadata lookup (`src/metadata.py`).
  - Deterministic site-based routing (`src/router.py`).
  - Configurable multiprocessing with bounded queues and ~1,000-row batches (`src/pipeline.py`, `src/worker.py`).
  - Per-worker `SlotBuffer` with R1 highest-`ingest_seq` deduplication, R2 2-hour watermark finalization, chronological emission, and EOF flush (`src/deduplicator.py`).
  - Per-worker `MongoClient` and idempotent bulk upserts (`src/storage.py`).
  - Stage 1 unit & integration tests (`tests/test_stage1.py`).

- **Stage 2:**
  - Pure business-rule functions (`src/metrics.py`): `calculate_traffic_delta` (R3, including first reading `0` and counter restarts) and `normalize_prb` (R7, vendor-based `CHARLIE × 100` with validation).
  - Streaming MongoDB cursor sorted by `(cell_id, ts)` using the existing `uniq_cell_ts` index and bulk `_id` updates (`src/stage2_processor.py`).
  - Idempotent `analytics_summary` persistence (`src/storage.py`) and CLI runner (`scripts/run_stage2.py`).
  - Stage 2 unit & integration tests (`tests/test_stage2.py`; 14/14 total tests passing across Stage 1 & Stage 2).

- **Stage 3:**
  - Pure incident and maintenance functions (`src/incidents.py`): `is_down_slot` (R4), `detect_cell_down_runs`, `finalize_down_run`, `is_valid_incident`, `merge_site_incidents` (R5 half-open `[start, end)` merging), `convert_ist_to_utc`, `load_maintenance_windows`, `is_fully_inside_maintenance`, `classify_incident` (R6), and decommissioning boundary checks.
  - Streaming MongoDB cursor sorted by `(cell_id, ts)` with deterministic incident IDs, stale-record cleanup, and preserved Stage 2 summary fields (`src/stage3_processor.py`, `src/storage.py`, `scripts/run_stage3.py`).
  - Comprehensive Stage 3 unit & integration tests (`tests/test_stage3.py`; 29/29 total tests passing across Stages 1–3).

- **Stage 4:**
  - **Valid 5-minute traffic:** `compute_valid_five_minute_traffic()` computes counter deltas using `calculate_traffic_delta` **only** when the immediately preceding 5-minute slot exists (`ts - prev_ts == 5 min`). Slots missing their predecessor (or immediately following a gap) have `valid_traffic_bytes = None` and never produce multi-slot averages or sleeping-cell evidence, while leaving Stage 2 `readings.traffic_bytes` untouched.
  - **Day 1 vs Day 2 comparison:** Each Day 2 slot (`avail_sec == 300`, before `decommissioned_at`) is paired with the exact same cell and time-of-day slot on Day 1. Both slots must have valid 5-minute traffic, `day1_traffic >= sleeping_min_day1_busy_traffic_bytes` (`50,000,000` B), and `day2_traffic < sleeping_traffic_ratio_threshold * day1_traffic` (`0.05`).
  - **Consecutive-slot & peer validation:** Requires at least `6` consecutive qualifying 5-minute slots (`30` minutes, stored as `[start, end)`), broken by missing slots, invalid traffic, `avail_sec != 300`, or decommissioning. Non-self peers on the same `site_id` must satisfy `sleeping_min_active_peers >= 1` and `sleeping_min_active_peer_ratio >= 0.5` with `avg_traffic >= sleeping_peer_min_avg_traffic_bytes` (`25,000,000` B/slot).
  - **Configuration defaults (`src/config.py`):**

| Parameter | Default | Purpose |
| --- | --- | --- |
| `sleeping_slot_minutes` | `5` | Slot duration in minutes |
| `sleeping_traffic_ratio_threshold` | `0.05` | Max Day 2 / Day 1 traffic ratio (`< 5%`) |
| `sleeping_min_day1_busy_traffic_bytes` | `50,000,000` | Min Day 1 valid 5-min traffic (50 MB; dataset Day 1 p25 = 25.2 MB, median = 146.7 MB, quiet night slots ~4 MB, sleeping baselines 225–658 MB) |
| `sleeping_min_consecutive_slots` | `6` | Min consecutive qualifying slots (30 min) |
| `sleeping_min_near_miss_slots` | `2` | Min busy-baseline slots grouped for near-miss inspection |
| `sleeping_peer_min_avg_traffic_bytes` | `25,000,000` | Min peer avg 5-min traffic (25 MB) to count as active |
| `sleeping_min_active_peers` | `1` | Min active non-self peers on site |
| `sleeping_min_active_peer_ratio` | `0.5` | Min fraction of site peers active |

  - **Confirmed vs near misses & supporting evidence:** Both confirmed windows and near misses (with exact failure reasons: `insufficient consecutive slots`, `Day 1 not busy enough`, or `insufficient peer activity`) are printed to the console along with Day 1/Day 2 `rrc_conn`, `call_attempts`, and peer traffic evidence. Example output:

```text
[1] CONFIRMED | cell=MH2400-1 site=MH2400 | 2026-12-08 03:35Z -> 07:45Z (50 slots, 250 min) | decommissioned=False
    Traffic: Day1 total=12,675,738,591 B (avg=253,514,771.82 B/slot) | Day2 total=0 B (avg=0.00 B/slot) | ratio=0.000000
    RRC Conn: Day1 total=1807 (avg=36.14) -> Day2 total=0 (avg=0.0) | Call Attempts: Day1 total=3540 (avg=70.8) -> Day2 total=0 (avg=0.0)
    Peers (2/2 active): MH2400-2: avg=236,649,091 B (ACTIVE, 50 slots), MH2400-3: avg=178,348,788 B (ACTIVE, 50 slots)
    Reason: Confirmed sleeping cell: 50 consecutive slots, Day2/Day1 ratio below 5%, 2/2 peers active
```

  - **End-to-end runner & tests:** `run_all.py` executes Stages 1–4 sequentially; 42/42 tests pass across `tests/test_stage1.py`–`tests/test_stage4.py`.

- **Stage 5:**
  - Read-only FastAPI backend (`api/main.py`, `api/routes.py`, `api/services.py`, `api/schemas.py`, `api/time_utils.py`) exposing `/api/summary`, `/api/incidents`, `/api/sleeping-cells`, `/api/heatmap`, and `/api/data-gaps`.
  - Dark NOC engineer console (`static/index.html`, `static/styles.css`, `static/app.js`) with 6 summary cards, filterable/sortable incident queue, high-DPI Canvas 480 × 576 heatmap with 5 color+pattern states, merged sleeping-cell diagnostics with SVG traffic drop charts, and site-wide data-gap reporting in IST (`Asia/Kolkata`).
  - Stage 5 API and frontend tests (`tests/test_stage5_api.py`, `tests/test_stage5_frontend.py`; 47/47 total tests passing across Stages 1–5).

- **Stage 6:**
  - Hardened worker-crash detection in `src/pipeline.py` (`_put_or_abort_on_worker_failure`, join-before-drain `stats_queue`, queue cleanup) so dead workers fail fast instead of hanging.
  - Reproducible full-dataset Stage 6 validation & benchmarking script (`scripts/verify_stage6.py`) and regression tests (`tests/test_stage6.py`; 50/50 total tests passing across Stages 1–6).

## 19. Known Limitations & Features Cut

- **Docker CLI unavailable on test host:** `docker-compose.yml` is provided and verified structurally, while all live execution/benchmarks ran against the local MongoDB `8.2.1` Windows service on `localhost:27017`.
- **Automated live Chrome screenshots:** Chrome DevTools remote debugging was not active on the host during verification, so frontend rendering/interaction was verified via `FastAPI TestClient`, live HTTP checks, and a Node.js DOM/Canvas execution harness rather than headless Chrome screenshots.
- **Change-request outputs (A6/A7):** Implemented and verified via `scripts/recover_late.py` and `tests/test_change_request_a6_a7.py` (see Change Request section below).

## 20. Performance Benchmark, Parity & Traceability

### Environment
- **OS / CPU:** Windows, `AMD64`, `12` logical CPU cores
- **Python:** `3.14.3`
- **MongoDB:** `8.2.1` (`mongodb://localhost:27017`)
- **Dataset:** `kpi_5min.csv` (`279,007` raw rows, `18,707,692` bytes -> `273,563` clean readings), `cells.csv` (`480` cells / `160` sites), `maintenance.csv` (`10` windows)

### Pipeline Performance (Real Dataset, `scripts/verify_stage6.py`)

*Throughput formula: `processed_rows / elapsed_seconds`. Cold runs drop the database/collections before execution; warm rerun runs over existing collections and indexes without dropping.*

| Stage / Run | Workers | Cache State | Input / Processed Rows | Elapsed (Median / Run) | Throughput |
| --- | ---: | --- | ---: | ---: | ---: |
| Stage 1 (clean drop) | 1 | Cold drop | 279,007 raw (273,563 clean) | 43.88s | 6,358.5 raw rows/s |
| Stage 1 (clean drop, median of 2) | 4 | Cold drop | 279,007 raw (273,563 clean) | 15.18s (14.63s, 15.72s) | 18,385.8 raw rows/s |
| Stage 1 (idempotent rerun) | 4 | Warm upsert | 279,007 raw (273,563 clean) | 12.05s | 23,152.2 raw rows/s |
| Stage 2 (clean run, median of 2) | — | Cold drop | 273,563 readings | 18.05s (17.31s, 18.78s) | 15,156.8 rows/s |
| Stage 2 (idempotent rerun) | — | Warm update | 273,563 readings | 13.18s | 20,762.0 rows/s |
| Stage 3 (clean run, median of 2) | — | Cold drop | 273,563 readings | 1.28s (1.27s, 1.30s) | 212,982.7 rows/s |
| Stage 4 (clean run, median of 2) | — | Cold drop | 273,563 readings | 2.19s (2.15s, 2.23s) | 125,057.9 rows/s |
| **Full Stages 1–4 (median of 2)** | **4** | **Cold drop** | **279,007 -> 273,563** | **36.73s** (35.39s, 38.06s) | — |
| **Full Stages 1–4 (1 worker)** | **1** | **Cold drop** | **279,007 -> 273,563** | **63.61s** | — |
| **Full Stages 1–4 (idempotent rerun)** | **4** | **Warm** | **279,007 -> 273,563** | **28.53s** | — |

### API & Frontend Load Benchmarks (Production MongoDB, 3-Run Median)

| Endpoint / Operation | HTTP Status | Median Latency | Payload Size |
| --- | ---: | ---: | ---: |
| `GET /` (`static/index.html`) | 200 | 3.89 ms | 10,244 bytes |
| `GET /api/summary` | 200 | 120.35 ms | 584 bytes |
| `GET /api/incidents` | 200 | 5.40 ms | 15,474 bytes |
| `GET /api/sleeping-cells` | 200 | 4.52 ms | 8,906 bytes |
| `GET /api/data-gaps` | 200 | 833.93 ms | 447 bytes |
| `GET /api/heatmap` (480 × 576 matrix) | 200 | 1,252.40 ms | 364,912 bytes |
| Frontend parallel 5-API load (`uvicorn` on localhost) | 200 | 1,313.47 ms | — |
| Frontend full initial load (HTML/CSS/JS + 5 APIs) | 200 | 1,320.03 ms | — |

### 1-Worker vs 4-Worker Consistency (Full Dataset, Isolated DBs)

| Metric | 1 Worker | 4 Workers | Match |
| --- | ---: | ---: | --- |
| Clean readings (A1) | 273,563 | 273,563 | PASS |
| Total traffic GB (A2) | 69,178.45 | 69,178.45 | PASS |
| Mean PRB % (A4) | 42.08 | 42.08 | PASS |
| Counter restarts | 88 | 88 | PASS |
| Cell incidents | 54 | 54 | PASS |
| Merged site incidents | 26 | 26 | PASS |
| Planned incidents | 7 | 7 | PASS |
| Unplanned incidents (A3) | 19 | 19 | PASS |
| Sleeping cells (A5) | 6 | 6 | PASS |
| Sleeping windows | 8 | 8 | PASS |
| Site-wide data gaps | 2 | 2 | PASS |

Canonical SHA-256 verification (`scripts/verify_stage6.py`): `readings_hash` (`aefc56c47ae3`), `incidents_hash` (`752e932f6989`), `sleeping_hash` (`a916aa0020e4`), `summary_hash` (`191e11d10d17`), `incidents_api_hash` (`a387a2775f2d`), `sleeping_api_hash` (`40ffb4b7e1e6`), `gaps_api_hash` (`0fe01ed37e82`), and `heatmap_hash` (`4aaf54e25dd7`) all matched identically (`match=True`) between 1 worker, 4 workers, and the idempotent rerun without dropping collections.

### Configuration Reference (`src/config.py` / `.env`)

| Variable | Default | Description |
| --- | --- | --- |
| `MONGO_URI` | `mongodb://localhost:27017` | MongoDB connection string |
| `MONGO_DB_NAME` | `digiplus_kpi` | Target MongoDB database |
| `WORKERS` | `4` | Stage 1 worker process count |
| `BATCH_SIZE` | `1000` | Rows per site-routed worker batch |
| `QUEUE_MAXSIZE` | `16` | Max queued batches per worker |
| `WATERMARK_SECONDS` | `7200` | 2-hour slot finalization watermark |
| `KPI_CSV_PATH` / `CELLS_CSV_PATH` / `MAINTENANCE_CSV_PATH` | `*.csv` | Input dataset paths |
| `LATE_KPI_CSV_PATH` | `kpi_late.csv` | Authorised incremental late-row CSV path (A6) |
| `INCIDENT_MIN_CONSECUTIVE_SLOTS` | `3` | Minimum consecutive down slots per cell incident (A7) |
| `SLEEPING_SLOT_MINUTES` | `5` | Slot width in minutes |
| `SLEEPING_TRAFFIC_RATIO_THRESHOLD` | `0.05` | Max Day 2 / Day 1 ratio (`< 5%`) |
| `SLEEPING_MIN_DAY1_BUSY_TRAFFIC_BYTES` | `50000000` | Min Day 1 valid 5-min traffic (50 MB) |
| `SLEEPING_MIN_CONSECUTIVE_SLOTS` | `6` | Min consecutive qualifying slots (30 min) |
| `SLEEPING_MIN_NEAR_MISS_SLOTS` | `2` | Min slots grouped for near-miss inspection |
| `SLEEPING_PEER_MIN_AVG_TRAFFIC_BYTES` | `25000000` | Min peer avg traffic/slot (25 MB) |
| `SLEEPING_MIN_ACTIVE_PEERS` | `1` | Min active non-self site peers |
| `SLEEPING_MIN_ACTIVE_PEER_RATIO` | `0.5` | Min active fraction of site peers |

### Business-Rule Traceability Checklist

| Area | Rule | Status | Supporting Verification |
| --- | --- | --- | --- |
| Ingestion | R1: Deduplicate `(cell_id, ts)` by highest `ingest_seq` | PASS | `src/deduplicator.py`, `tests/test_stage1.py`, `scripts/verify_stage6.py` (5,444 duplicates resolved) |
| Ingestion | R2: 2-hour watermark (`> 7200s`) for late rows | PASS | `src/deduplicator.py::is_slot_finalized`, `tests/test_stage1.py` |
| Ingestion | Deterministic site routing, bounded queues, ~1,000 batches, EOF flush | PASS | `src/router.py`, `src/pipeline.py`, `tests/test_stage1.py`, `tests/test_stage6.py` |
| Traffic | R3: First reading `0`, normal delta, counter restart = current, decimal GB (`1e9`) | PASS | `src/metrics.py`, `tests/test_stage2.py`, `scripts/verify_stage6.py` (`69,178.45 GB`, `88` restarts) |
| Incidents | R4: Down only when `avail_sec == 0`; missing is not down | PASS | `src/incidents.py::is_down_slot`, `tests/test_stage3.py` |
| Incidents | R5: `>= 3` consecutive slots (updated from 2 by A7); missing breaks run; overlapping site merge; touching kept separate | PASS | `src/incidents.py`, `tests/test_stage3.py`, `tests/test_change_request_a6_a7.py` (`54` cell -> `24` merged site incidents) |
| Incidents | R6: IST (`-5h30m`) to UTC; planned iff fully inside maintenance window | PASS | `src/incidents.py`, `tests/test_stage3.py` (`7` planned, `17` unplanned after A6/A7) |
| PRB | R7: Vendor-based (`CHARLIE * 100`, `ALPHA`/`BRAVO` unchanged), 0–100 bounds, empty excluded | PASS | `src/metrics.py::normalize_prb`, `tests/test_stage2.py` (`272,216` valid after A6, `42.08%`) |
| Decommissioning | Readings kept in traffic/counts; incidents & sleeping detections excluded at/after `decommissioned_at` | PASS | `src/incidents.py`, `src/sleeping_cells.py`, `tests/test_stage2.py`, `tests/test_stage3.py`, `tests/test_stage4.py`, `tests/test_change_request_a6_a7.py` |
| Sleeping Cells | Strict 5-min delta (no gap interpolation), Day 1 vs Day 2, `< 5%`, Day 1 busy, `>= 6` slots, active peers, quiet cells excluded, RRC & call-attempts evidence | PASS | `src/sleeping_cells.py`, `tests/test_stage4.py` (`6` confirmed cells, `8` windows, `3` near misses) |
| API & Console | Read-only 5 endpoints, 480 × 576 heatmap, 5 distinct color+pattern states, missing != down, site-wide data gaps excluded from outages, IST display, merged sleeping windows | PASS | `api/services.py`, `static/app.js`, `tests/test_stage5_api.py`, `tests/test_stage5_frontend.py`, `scripts/verify_stage6.py` |
| Change Request A6/A7 | Authorised late-row recovery (`kpi_late.csv`, R1 vs DB, bypassing R2 watermark without altering ordinary R2) + targeted traffic/PRB/sleeping recomputation + 3-slot incident recomputation | PASS | `src/late_recovery.py`, `scripts/recover_late.py`, `tests/test_change_request_a6_a7.py` (`A6=273629`, `A7=17`, `0` data gaps) |

### Change Request A6 & A7 Summary (`kpi_late.csv` + 3-Slot Incident Rule)

- **A6 Late-Row Recovery Method (`src/late_recovery.py`):** Validates `kpi_late.csv` (`81` rows) against the `kpi_5min.csv` header without re-reading the full original CSV, explicitly bypasses the 2-hour R2 watermark for this authorised recovery file (leaving ordinary `SlotBuffer` R2 enforcement intact), applies R1 `(cell_id, ts)` highest-`ingest_seq` deduplication against existing MongoDB `readings` (`66` inserted, `15` replaced, `0` ignored on Run 1; `0` inserted, `0` replaced, `81` ignored on Run 2), recomputes `traffic_bytes` and `normalized_prb` chronologically for the `21` affected cells and refreshes `analytics_summary`, recomputes sleeping cells for the `8` affected sites, and recomputes all incidents from updated MongoDB readings.
- **A7 Incident Rule (`MIN_CONSECUTIVE_DOWN_SLOTS = 3`):** Updated `src/incidents.py` and `Settings.incident_min_consecutive_slots` to require at least **3 consecutive 5-minute down slots** (`15` minutes) per cell while keeping all other incident, site-merge, maintenance, and decommissioning rules unchanged.

| Metric | Baseline (Stages 1–6) | After A6 & A7 |
| --- | ---: | ---: |
| Clean readings (A1 / A6) | 273,563 | **273,629** |
| Total traffic GB (A2) | 69,178.45 GB | **69,186.05 GB** |
| Mean PRB % (A4) | 42.08% (272,150 valid) | **42.08%** (272,216 valid) |
| Counter restarts | 88 | 88 |
| Unplanned incidents (A3 / A7) | 19 | **17** |
| Planned incidents | 7 | 7 |
| Merged site incidents | 26 | 24 |
| Sleeping cells (A5) | 6 (`MH2400-1,MH3273-3,MH5775-1,MH6499-2,MH7126-2,MH9774-1`) | 6 (`MH2400-1,MH3273-3,MH5775-1,MH6499-2,MH7126-2,MH9774-1`) |
| Site-wide data gaps | 2 (`22` slots) | **0** (`0` slots) |

- **Receipt:** Saved to `RECEIPT.txt` and line 1 of `README.md` (`RECEIPT: A1=273629 | A2=69186.05 | A3=17 | A4=42.08 | A5=MH2400-1,MH3273-3,MH5775-1,MH6499-2,MH7126-2,MH9774-1 | A6=273629 | A7=17 | SHA256=bcebd5575e5ef9b0`).
