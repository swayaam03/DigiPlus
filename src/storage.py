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
