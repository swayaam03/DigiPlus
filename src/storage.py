"""MongoDB persistence helpers and index management."""

from pymongo import ASCENDING, MongoClient, UpdateOne
from pymongo.collection import Collection
from pymongo.database import Database

from src.models import CleanReading


def get_mongo_client(mongo_uri: str) -> MongoClient:
    """Create a MongoClient instance (one per worker process)."""
    return MongoClient(mongo_uri)


def ensure_stage1_indexes(db: Database) -> None:
    """Create required indexes for Stage 1 collections idempotently."""
    readings = db["readings"]
    readings.create_index(
        [("cell_id", ASCENDING), ("ts", ASCENDING)],
        unique=True,
        name="uniq_cell_ts",
    )
    readings.create_index([("site_id", ASCENDING), ("ts", ASCENDING)], name="idx_site_ts")


def bulk_upsert_readings(
    collection: Collection,
    readings: list[CleanReading],
    chunk_size: int = 2000,
) -> int:
    """Idempotently upsert finalized clean readings into MongoDB in bulk."""
    if not readings:
        return 0

    total_written = 0
    for start in range(0, len(readings), chunk_size):
        chunk = readings[start : start + chunk_size]
        operations = [
            UpdateOne(
                {"cell_id": reading.cell_id, "ts": reading.ts},
                {"$set": reading.to_mongo_doc()},
                upsert=True,
            )
            for reading in chunk
        ]
        collection.bulk_write(operations, ordered=False)
        total_written += len(chunk)

    return total_written


def save_analytics_summary(db: Database, summary_doc: dict) -> None:
    """Idempotently store or replace the Stage 2 analytics summary document."""
    db["analytics_summary"].replace_one(
        {"_id": "kpi_summary"},
        summary_doc,
        upsert=True,
    )


def save_worker_run_stats(db: Database, run_doc: dict) -> None:
    """Idempotently store the latest Stage 1 worker execution telemetry."""
    db["worker_runs"].replace_one(
        {"_id": "latest_run"},
        run_doc,
        upsert=True,
    )


def ensure_stage3_indexes(db: Database) -> None:
    """Create indexes on the incidents collection idempotently."""
    incidents = db["incidents"]
    incidents.create_index(
        [("incident_id", ASCENDING)],
        unique=True,
        name="uniq_incident_id",
    )
    incidents.create_index(
        [("site_id", ASCENDING), ("start_ts", ASCENDING), ("end_ts", ASCENDING)],
        unique=True,
        name="uniq_site_interval",
    )
    incidents.create_index([("classification", ASCENDING)], name="idx_classification")


def sync_incidents(db: Database, incident_docs: list[dict], now_utc) -> int:
    """Idempotently upsert current site-level incidents and delete any stale records."""
    incidents = db["incidents"]
    ensure_stage3_indexes(db)

    current_ids = [doc["incident_id"] for doc in incident_docs]
    if incident_docs:
        operations = [
            UpdateOne(
                {"incident_id": doc["incident_id"]},
                {
                    "$set": {**doc, "updated_at": now_utc},
                    "$setOnInsert": {"created_at": now_utc},
                },
                upsert=True,
            )
            for doc in incident_docs
        ]
        incidents.bulk_write(operations, ordered=False)
        delete_result = incidents.delete_many({"incident_id": {"$nin": current_ids}})
    else:
        delete_result = incidents.delete_many({})

    return delete_result.deleted_count


def update_summary_stage3(db: Database, stage3_fields: dict) -> None:
    """Update analytics_summary with Stage 3 incident counts while preserving Stage 2 fields."""
    db["analytics_summary"].update_one(
        {"_id": "kpi_summary"},
        {"$set": stage3_fields},
        upsert=True,
    )


def ensure_stage4_indexes(db: Database) -> None:
    """Create indexes on the sleeping_cells collection idempotently."""
    sleeping = db["sleeping_cells"]
    sleeping.create_index([("cell_id", ASCENDING), ("start", ASCENDING)], name="idx_cell_start")
    sleeping.create_index([("site_id", ASCENDING)], name="idx_sleeping_site")


def sync_sleeping_cells(db: Database, sleeping_docs: list[dict], now_utc) -> int:
    """Idempotently upsert confirmed sleeping-cell detections and remove stale ones."""
    sleeping = db["sleeping_cells"]
    ensure_stage4_indexes(db)

    current_ids = [doc["_id"] for doc in sleeping_docs]
    if sleeping_docs:
        operations = [
            UpdateOne(
                {"_id": doc["_id"]},
                {
                    "$set": {**doc, "updated_at": now_utc},
                    "$setOnInsert": {"created_at": now_utc},
                },
                upsert=True,
            )
            for doc in sleeping_docs
        ]
        sleeping.bulk_write(operations, ordered=False)
        delete_result = sleeping.delete_many({"_id": {"$nin": current_ids}})
    else:
        delete_result = sleeping.delete_many({})

    return delete_result.deleted_count


def update_summary_stage4(db: Database, stage4_fields: dict) -> None:
    """Update analytics_summary with Stage 4 sleeping-cell metrics while preserving Stage 2-3 fields."""
    db["analytics_summary"].update_one(
        {"_id": "kpi_summary"},
        {"$set": stage4_fields},
        upsert=True,
    )
