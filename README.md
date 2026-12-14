RECEIPT: <GENERATE_AFTER_COMPLETION>

# Mobile Network KPI Analytics & Incident Detection Pipeline

## 1. Project Title and Overview

**Mobile Network KPI Analytics & Incident Detection Pipeline** processes 48 hours of 5-minute mobile network KPI telemetry across 480 cells (160 sites), deduplicates late-arriving and duplicate readings, computes traffic and vendor-normalized PRB metrics, detects cell/site incidents against maintenance windows, identifies suspected sleeping cells, and presents results via FastAPI and an HTML/CSS/JS monitoring console.

The project is built incrementally across six stages. **Stage 1** implements streaming CSV ingestion, site-partitioned multiprocessing with bounded queues, 2-hour watermark slot buffering and duplicate resolution, and idempotent MongoDB persistence. **Stage 2** adds chronological per-cell download traffic delta calculations (including counter restarts), vendor-specific PRB normalization, and persistent analytics summary metrics. **Stage 3 (current)** detects cell outages, merges overlapping site-level incidents under half-open `[start, end)` semantics, classifies incidents against IST-to-UTC maintenance windows, and enforces decommissioning boundaries.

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
- **Testing:** `pytest`
- **Web / UI (Stage 5):** FastAPI, Uvicorn, HTML/CSS/JavaScript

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
- **R5 — Incidents:** At least 2 consecutive 5-minute down slots (`[ts, ts + 5 min)`) for the same cell form a cell incident; overlapping same-site intervals `[start, end)` merge (`start_a < end_b and start_b < end_a`), while touching intervals remain separate. *(Implemented in Stage 3)*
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
├── scripts/
│   ├── run_pipeline.py       # CLI entrypoint for Stage 1 ingestion
│   ├── run_stage2.py         # CLI entrypoint for Stage 2 traffic & PRB analytics
│   └── run_stage3.py         # CLI entrypoint for Stage 3 incident detection
├── src/
│   ├── __init__.py
│   ├── config.py             # Pydantic settings (workers, queues, MongoDB, CSV paths)
│   ├── models.py             # Dataclasses and UTC/float parsing helpers
│   ├── metadata.py           # cells.csv loader
│   ├── reader.py             # Streaming csv.DictReader (no pandas)
│   ├── router.py             # Deterministic CRC32 site_id -> worker routing
│   ├── deduplicator.py       # SlotBuffer, R1 duplicate resolution, R2 2-hour watermark
│   ├── metrics.py            # Pure R3 traffic delta and R7 PRB normalization rules
│   ├── incidents.py          # Pure R4/R5/R6 down-slot, merging, and maintenance rules
│   ├── storage.py            # MongoDB index setup, bulk upserts, incidents & summary sync
│   ├── worker.py             # Multiprocessing worker process loop
│   ├── pipeline.py           # Coordinator orchestrating reader, queues, and workers
│   ├── stage2_processor.py   # Streaming MongoDB cursor -> bulk Stage 2 updater
│   └── stage3_processor.py   # Streaming Stage 3 incident detector & classifier
└── tests/
    ├── __init__.py
    ├── test_stage1.py        # Stage 1 unit and integration tests
    ├── test_stage2.py        # Stage 2 unit and integration tests
    └── test_stage3.py        # Stage 3 unit and integration tests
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

### `analytics_summary` collection (Stage 2 + Stage 3)

- **Document `_id`:** `"kpi_summary"`
- **Stage 2 fields:** `total_traffic_bytes`, `total_traffic_gb`, `mean_prb`, `readings_processed`, `prb_readings_included`, `counter_restarts`, `updated_at`.
- **Stage 3 fields added (via `$set`, preserving Stage 2 fields):** `cell_incidents_count`, `site_incidents_count`, `planned_incidents_count`, `unplanned_incidents_count` (A3), `decommissioned_cells_count`, `stage3_updated_at`.

### `incidents` collection (Stage 3)

- **Unique indexes:** `{ incident_id: 1 }` (`uniq_incident_id`) and `{ site_id: 1, start_ts: 1, end_ts: 1 }` (`uniq_site_interval`).
- **Secondary index:** `{ classification: 1 }` (`idx_classification`).
- **Document fields:** `incident_id`, `site_id`, `start_ts` (UTC), `end_ts` (UTC), `duration_minutes`, `classification` (`"planned"` or `"unplanned"`), `maintenance_ticket` (`str | null`), `contributing_cell_ids`, `cell_incidents` (list of contributing cell-level `{ cell_id, start_ts, end_ts, duration_minutes, slot_count }`), `created_at`, `updated_at`.

### `sleeping_cells` collection

Pending Stage 4 (`sleeping_cells`).

## 14. API Documentation

Pending Stage 5 (FastAPI endpoints).

## 15. Dashboard Screenshots

Pending Stage 5 (HTML/CSS/JS monitoring console).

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

## 19. Features Not Implemented / Cut

- Stage 4: Sleeping cell detection & evidence generation.
- Stage 5: FastAPI REST endpoints and dark-mode HTML/CSS/JS dashboard with 480 × 576 heatmap.
- Stage 6: Full end-to-end test suite, final benchmark comparison, and final verification.

## 20. Performance Benchmark

Actual measured **Stage 1** runs on `kpi_5min.csv` (279,007 raw rows -> 273,563 clean readings, 5,444 duplicates resolved, `batch_size=1000`, `queue_maxsize=16`, local MongoDB 8.2.1):

| Configuration | Elapsed Time | Throughput | Clean Readings in MongoDB |
| --- | --- | --- | --- |
| 1 worker (clean drop) | 44.94s | 6,208.7 rows/s | 273,563 |
| 4 workers (clean drop) | 14.11s | 19,777.3 rows/s | 273,563 |
| 4 workers (idempotent rerun) | 12.13s | 22,992.3 rows/s | 273,563 |

Actual measured **Stage 2** run on `digiplus_kpi.readings` (273,563 clean readings, `batch_size=2000`):

- **Readings processed:** `273,563` (run 1: `18.55s`; idempotent rerun: `12.63s`)
- **Valid PRB readings included:** `272,150` (`1,413` empty PRB values excluded)
- **Counter restarts detected:** `88`
- **A2 — Total traffic:** `69,178.45 GB` (`69,178,451,261,132 bytes`)
- **A4 — Mean PRB:** `42.08%`

Actual measured **Stage 3** run on `digiplus_kpi` (273,563 clean readings, 480 cells, 10 maintenance windows):

- **Processing time:** `1.17s` (run 1), `1.13s` (idempotent rerun, `0` stale removed)
- **Cell-level incidents detected:** `54`
- **Merged site-level incidents:** `26`
- **Planned maintenance incidents:** `7`
- **A3 — Unplanned incidents:** `19`
- **Decommissioned cells in metadata:** `4` (0 incidents generated at/after decommissioning)

*(Final full-pipeline benchmarks across all stages will be updated in Stage 6.)*
