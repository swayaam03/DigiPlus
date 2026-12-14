"""Generate verification receipt from actual MongoDB results and update README line 1."""

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from pymongo import ASCENDING

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from api.services import get_data_gaps, get_heatmap, get_incidents, get_sleeping_cells, get_summary
from src.config import get_settings
from src.metadata import load_cell_metadata
from src.storage import get_mongo_client


def _canonical_hash(obj) -> str:
    encoded = json.dumps(obj, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_receipt(db_name: str | None = None) -> tuple[str, dict]:
    """Build deterministic verification receipt from actual MongoDB state."""
    settings = get_settings()
    target_db = db_name or settings.mongo_db_name
    cell_meta = load_cell_metadata(settings.cells_csv_path)
    client = get_mongo_client(settings.mongo_uri)
    try:
        db = client[target_db]
        summary = get_summary(db).model_dump()
        summary.pop("last_updated_utc", None)
        incidents = get_incidents(db).model_dump()
        sleeping = get_sleeping_cells(db).model_dump()
        gaps = get_data_gaps(db, cell_meta).model_dump()
        heatmap = get_heatmap(db, cell_meta).model_dump()

        readings_hasher = hashlib.sha256()
        for doc in (
            db["readings"]
            .find({}, {"_id": 0})
            .sort([("cell_id", ASCENDING), ("ts", ASCENDING)])
            .batch_size(5000)
        ):
            readings_hasher.update(
                json.dumps(doc, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
            )
            readings_hasher.update(b"\n")

        canonical_payload = {
            "summary": summary,
            "incidents": incidents,
            "sleeping_cells": sleeping,
            "data_gaps": gaps,
            "readings_sha256": readings_hasher.hexdigest(),
            "heatmap_sha256": _canonical_hash(heatmap),
        }
        overall_sha = _canonical_hash(canonical_payload)

        a1 = summary["clean_readings"]
        a2 = f"{summary['total_traffic_gb']:.2f}"
        a4 = f"{summary['mean_prb']:.2f}"
        a5 = ",".join(summary["sleeping_cell_ids"])
        a6 = summary["clean_readings"]
        a7 = summary["unplanned_incidents"]

        receipt_line = (
            f"RECEIPT: A1={a1} | A2={a2} | A3={a7} | A4={a4} | "
            f"A5={a5} | A6={a6} | A7={a7} | SHA256={overall_sha[:16]}"
        )
        details = {
            "receipt_line": receipt_line,
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "database": target_db,
            "answers": {
                "A1_clean_readings": a1,
                "A2_total_traffic_gb": float(a2),
                "A3_unplanned_incidents_updated": a7,
                "A4_mean_prb_pct": float(a4),
                "A5_sleeping_cell_ids": a5,
                "A6_clean_readings_after_late_recovery": a6,
                "A7_unplanned_incidents_3slot_rule": a7,
            },
            "counts": {
                "planned_incidents": summary["planned_incidents"],
                "total_site_incidents": summary["total_site_incidents"],
                "cell_incidents": summary["cell_incidents_count"],
                "counter_restarts": summary["counter_restarts"],
                "sleeping_windows": summary["sleeping_windows_count"],
                "data_gaps": gaps["total_gaps"],
                "data_gap_missing_slots": gaps["total_missing_slots"],
            },
            "hashes": {
                "overall_sha256": overall_sha,
                "readings_sha256": canonical_payload["readings_sha256"],
                "heatmap_sha256": canonical_payload["heatmap_sha256"],
                "incidents_sha256": _canonical_hash(incidents),
                "sleeping_sha256": _canonical_hash(sleeping),
                "gaps_sha256": _canonical_hash(gaps),
            },
        }
        return receipt_line, details
    finally:
        client.close()


def main() -> None:
    """Generate RECEIPT.txt and update line 1 of README.md."""
    receipt_line, details = build_receipt()

    receipt_path = PROJECT_ROOT / "RECEIPT.txt"
    receipt_path.write_text(json.dumps(details, indent=2) + "\n", encoding="utf-8")

    readme_path = PROJECT_ROOT / "README.md"
    lines = readme_path.read_text(encoding="utf-8").splitlines()
    if lines and lines[0].startswith("RECEIPT:"):
        lines[0] = receipt_line
    else:
        lines.insert(0, receipt_line)
    readme_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(receipt_line)
    print(f"Saved detailed receipt to {receipt_path}")


if __name__ == "__main__":
    main()
