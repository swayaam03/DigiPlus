RECEIPT: <GENERATE_AFTER_COMPLETION>

# Mobile Network KPI Analytics & Incident Detection Pipeline

## 1. Project Title and Overview

**Mobile Network KPI Analytics & Incident Detection Pipeline** processes 48 hours of 5-minute mobile network KPI telemetry across 480 cells (160 sites), deduplicates late-arriving and duplicate readings, computes traffic and vendor-normalized PRB metrics, detects cell/site incidents against maintenance windows, identifies suspected sleeping cells, and presents results via FastAPI and an HTML/CSS/JS monitoring console.

The project is built incrementally across six stages. **Stage 1 (current)** implements streaming CSV ingestion, site-partitioned multiprocessing with bounded queues, 2-hour watermark slot buffering and duplicate resolution, and idempotent MongoDB persistence.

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
- **R3 — Traffic calculation:** Running `dl_bytes_total` counter delta per cell with counter-restart handling (`1 GB = 1,000,000,000 bytes`). *(Pending Stage 2)*
- **R4 — Availability:** Cell is down only when `avail_sec == 0`; missing slots are not downtime. *(Pending Stage 3)*
- **R5 — Incidents:** At least 2 consecutive down slots for the same cell; overlapping same-site intervals `[start, end)` merge. *(Pending Stage 3)*
- **R6 — Maintenance:** Incidents completely inside a maintenance window (IST converted to UTC via `- 5h30m`) are `planned`; others are `unplanned`. *(Pending Stage 3)*
- **R7 — PRB utilization:** Vendor-based conversion (`CHARLIE` multiplied by 100; `ALPHA` and `BRAVO` already `0–100`), excluding empty `prb_util` values from mean. *(Pending Stage 2)*

## 6. Project Folder Structure

```text
DigiPlus/
├── .env.example
├── .gitignore
├── docker-compose.yml
├── requirements.txt
├── README.md
├── scripts/
│   └── run_pipeline.py       # CLI entrypoint for running the pipeline
├── src/
│   ├── __init__.py
│   ├── config.py             # Pydantic settings (workers, queues, MongoDB, CSV paths)
│   ├── models.py             # Dataclasses and UTC/float parsing helpers
│   ├── metadata.py           # cells.csv loader
│   ├── reader.py             # Streaming csv.DictReader (no pandas)
│   ├── router.py             # Deterministic CRC32 site_id -> worker routing
│   ├── deduplicator.py       # SlotBuffer, R1 duplicate resolution, R2 2-hour watermark
│   ├── storage.py            # MongoDB index setup and bulk idempotent upserts
│   ├── worker.py             # Multiprocessing worker process loop
│   └── pipeline.py           # Coordinator orchestrating reader, queues, and workers
└── tests/
    ├── __init__.py
    └── test_stage1.py        # Stage 1 unit and integration tests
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

### `readings` collection (Stage 1)

- **Unique compound index:** `{ cell_id: 1, ts: 1 }` (`uniq_cell_ts`)
- **Secondary index:** `{ site_id: 1, ts: 1 }` (`idx_site_ts`)
- **Document fields (Stage 1):** `cell_id`, `site_id`, `cluster`, `vendor`, `band_mhz`, `ts` (UTC BSON Date), `ingest_seq`, `dl_bytes_total`, `prb_util_raw`, `rrc_conn`, `drop_calls`, `call_attempts`, `avail_sec`.

### `incidents` & `sleeping_cells` collections

Pending Stage 3 (`incidents`) and Stage 4 (`sleeping_cells`).

## 14. API Documentation

Pending Stage 5 (FastAPI endpoints).

## 15. Dashboard Screenshots

Pending Stage 5 (HTML/CSS/JS monitoring console).

## 16. Data Dictionary Correction

- The original data dictionary incorrectly implied uniform PRB scaling across vendors.
- Inspection of `kpi_5min.csv` paired with `cells.csv` confirms:
  - `ALPHA` and `BRAVO` report `prb_util` on a `0–100` percentage scale.
  - `CHARLIE` reports `prb_util` as a `0–1` ratio and will be multiplied by `100` in Stage 2 based on the cell's `vendor` field.

## 17. Assumptions and Edge Cases

- **Watermark rule (R2):** A slot is finalized only when `(newest_observed_ts - slot_ts).total_seconds() > 7200` (strictly greater than 2 hours), ensuring late arrivals up to `1h55m` (and exact `2h00m` boundaries) stay buffered until deduplicated.
- **Per-worker watermark:** Each worker tracks `newest_observed_ts` across the sites assigned to it (`worker_newest_ts <= global_newest_ts`), guaranteeing a worker never finalizes a slot earlier than the global stream watermark, and `EOF` flushes all remaining buffered slots in chronological order.
- **Site-based routing:** `zlib.crc32(site_id.encode("utf-8")) % workers` is used instead of Python's `hash()` so routing is deterministic across runs regardless of `PYTHONHASHSEED`.
- **Empty PRB values:** Parsed as `None` in Stage 1 (`prb_util_raw: null` in MongoDB) rather than `0.0`.
- **Incident intervals (Stage 3 note):** Will be modeled as half-open `[start, end)` intervals; overlapping intervals merge while touching intervals remain separate.

## 18. Features Implemented

- **Stage 1:**
  - Streaming `csv.DictReader` ingestion (`src/reader.py`) with zero pandas usage and constant memory footprint.
  - Cell metadata lookup (`src/metadata.py`).
  - Deterministic site-based routing (`src/router.py`).
  - Configurable multiprocessing with bounded queues and ~1,000-row batches (`src/pipeline.py`, `src/worker.py`).
  - Per-worker `SlotBuffer` with R1 highest-`ingest_seq` deduplication, R2 2-hour watermark finalization, chronological emission, and EOF flush (`src/deduplicator.py`).
  - Per-worker `MongoClient` and idempotent bulk upserts (`src/storage.py`).
  - Stage 1 unit & integration tests (`tests/test_stage1.py`).

## 19. Features Not Implemented / Cut

- Stage 2: Traffic counter deltas, counter-restart handling, vendor PRB normalization, mean PRB & total traffic outputs.
- Stage 3: Down-slot & consecutive incident detection, site-level interval merging, IST-to-UTC maintenance classification, decommissioning rules.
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

*(Final full-pipeline benchmarks across all stages will be updated in Stage 6.)*
