"""Stage 5 FastAPI backend tests using FastAPI TestClient and isolated MongoDB test data."""

from datetime import datetime, timezone

from fastapi.testclient import TestClient
from pymongo.errors import PyMongoError

from api.main import create_app
from api.routes import get_cell_meta, get_db, get_settings
from src.config import Settings
from src.models import CellMetadata
from src.router import route_site_to_worker
from src.storage import get_mongo_client


def _ts(hh: int, mm: int, day: int = 8) -> datetime:
    return datetime(2026, 12, day, hh, mm, tzinfo=timezone.utc)


def _sample_metadata() -> dict[str, CellMetadata]:
    return {
        "MH0001-1": CellMetadata("MH0001-1", "MH0001", "CL-01", "ALPHA", 700, "active", None),
        "MH0001-2": CellMetadata("MH0001-2", "MH0001", "CL-01", "ALPHA", 1800, "active", None),
        "MH0002-1": CellMetadata("MH0002-1", "MH0002", "CL-02", "CHARLIE", 700, "active", None),
    }


def _make_client_with_db(db_handle, cell_meta):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_handle
    app.dependency_overrides[get_cell_meta] = lambda: cell_meta
    return TestClient(app)


def test_stage5_api_endpoints_against_isolated_dataset():
    test_db_name = "digiplus_kpi_test_stage5"
    mongo_client = get_mongo_client("mongodb://localhost:27017")
    mongo_client.drop_database(test_db_name)
    db = mongo_client[test_db_name]

    try:
        # 1. Seed stored analytics_summary (API must read without recalculating)
        db["analytics_summary"].insert_one(
            {
                "_id": "kpi_summary",
                "readings_processed": 15,
                "total_traffic_bytes": 12_340_000_000,
                "total_traffic_gb": 12.34,
                "unplanned_incidents_count": 1,
                "planned_incidents_count": 1,
                "site_incidents_count": 2,
                "cell_incidents_count": 2,
                "mean_prb": 44.55,
                "prb_readings_included": 14,
                "counter_restarts": 1,
                "sleeping_cells_count": 1,
                "sleeping_windows_count": 2,
                "near_miss_windows_count": 0,
                "decommissioned_cells_count": 0,
                "sleeping_cell_ids": ["MH0002-1"],
                "stage4_updated_at": _ts(12, 0),
            }
        )

        # 2. Seed readings across 6 slots [01:00..01:25]
        #    - 01:00: all 3 cells up
        #    - 01:05: MH0001-1 down (planned), MH0001-2 up, MH0002-1 sleeping
        #    - 01:10: MH0001-1 down (unplanned), MH0001-2 missing (NOT site-wide gap), MH0002-1 up (gap between sleeping windows)
        #    - 01:15: ALL MH0001 cells missing (site-wide gap 1/2), MH0002-1 sleeping
        #    - 01:20: ALL MH0001 cells missing (site-wide gap 2/2 -> 10 min), MH0002-1 sleeping
        #    - 01:25: MH0001-1 up, MH0001-2 up, MH0002-1 up
        readings = [
            {"cell_id": "MH0001-1", "site_id": "MH0001", "ts": _ts(1, 0), "avail_sec": 300},
            {"cell_id": "MH0001-2", "site_id": "MH0001", "ts": _ts(1, 0), "avail_sec": 300},
            {"cell_id": "MH0002-1", "site_id": "MH0002", "ts": _ts(1, 0), "avail_sec": 300},
            {"cell_id": "MH0001-1", "site_id": "MH0001", "ts": _ts(1, 5), "avail_sec": 0},
            {"cell_id": "MH0001-2", "site_id": "MH0001", "ts": _ts(1, 5), "avail_sec": 300},
            {"cell_id": "MH0002-1", "site_id": "MH0002", "ts": _ts(1, 5), "avail_sec": 300},
            {"cell_id": "MH0001-1", "site_id": "MH0001", "ts": _ts(1, 10), "avail_sec": 0},
            {"cell_id": "MH0002-1", "site_id": "MH0002", "ts": _ts(1, 10), "avail_sec": 300},
            {"cell_id": "MH0002-1", "site_id": "MH0002", "ts": _ts(1, 15), "avail_sec": 300},
            {"cell_id": "MH0002-1", "site_id": "MH0002", "ts": _ts(1, 20), "avail_sec": 300},
            {"cell_id": "MH0001-1", "site_id": "MH0001", "ts": _ts(1, 25), "avail_sec": 300},
            {"cell_id": "MH0001-2", "site_id": "MH0001", "ts": _ts(1, 25), "avail_sec": 300},
            {"cell_id": "MH0002-1", "site_id": "MH0002", "ts": _ts(1, 25), "avail_sec": 300},
        ]
        db["readings"].insert_many(readings)

        # 3. Seed incidents (insert planned BEFORE unplanned to verify sorting)
        db["incidents"].insert_many(
            [
                {
                    "incident_id": "MH0001_PLANNED",
                    "site_id": "MH0001",
                    "start_ts": _ts(1, 5),
                    "end_ts": _ts(1, 10),
                    "duration_minutes": 5,
                    "classification": "planned",
                    "maintenance_ticket": "CHG-101",
                    "contributing_cell_ids": ["MH0001-1"],
                    "cell_incidents": [
                        {
                            "cell_id": "MH0001-1",
                            "start_ts": _ts(1, 5),
                            "end_ts": _ts(1, 10),
                            "duration_minutes": 5,
                            "slot_count": 1,
                        }
                    ],
                },
                {
                    "incident_id": "MH0001_UNPLANNED",
                    "site_id": "MH0001",
                    "start_ts": _ts(1, 10),
                    "end_ts": _ts(1, 15),
                    "duration_minutes": 5,
                    "classification": "unplanned",
                    "maintenance_ticket": None,
                    "contributing_cell_ids": ["MH0001-1"],
                    "cell_incidents": [
                        {
                            "cell_id": "MH0001-1",
                            "start_ts": _ts(1, 10),
                            "end_ts": _ts(1, 15),
                            "duration_minutes": 5,
                            "slot_count": 1,
                        }
                    ],
                },
            ]
        )

        # 4. Seed 2 separate sleeping windows for MH0002-1:
        #    [01:05, 01:10) (5 min) and [01:15, 01:25) (10 min) -> total = 15 min (gap at 01:10 excluded!)
        db["sleeping_cells"].insert_many(
            [
                {
                    "_id": "MH0002-1_W1",
                    "cell_id": "MH0002-1",
                    "site_id": "MH0002",
                    "start": _ts(1, 5),
                    "end": _ts(1, 10),
                    "duration_minutes": 5,
                    "consecutive_slots": 1,
                    "day1_traffic_bytes": 100_000_000,
                    "day2_traffic_bytes": 0,
                    "traffic_ratio": 0.0,
                    "rrc_conn_evidence": {"day1_total": 10, "day2_total": 0},
                    "call_attempts_evidence": {"day1_total": 20, "day2_total": 0},
                    "peer_evidence": {"peers": [{"cell_id": "MH0002-2", "valid_slots": 1, "total_traffic_bytes": 80_000_000, "is_active": True}]},
                    "reason": "Window 1",
                },
                {
                    "_id": "MH0002-1_W2",
                    "cell_id": "MH0002-1",
                    "site_id": "MH0002",
                    "start": _ts(1, 15),
                    "end": _ts(1, 25),
                    "duration_minutes": 10,
                    "consecutive_slots": 2,
                    "day1_traffic_bytes": 200_000_000,
                    "day2_traffic_bytes": 0,
                    "traffic_ratio": 0.0,
                    "rrc_conn_evidence": {"day1_total": 20, "day2_total": 0},
                    "call_attempts_evidence": {"day1_total": 40, "day2_total": 0},
                    "peer_evidence": {"peers": [{"cell_id": "MH0002-2", "valid_slots": 2, "total_traffic_bytes": 160_000_000, "is_active": True}]},
                    "reason": "Window 2",
                },
            ]
        )

        client = _make_client_with_db(db, _sample_metadata())

        # /api/summary
        r_sum = client.get("/api/summary")
        assert r_sum.status_code == 200
        s_json = r_sum.json()
        assert s_json["clean_readings"] == 15
        assert s_json["total_traffic_gb"] == 12.34
        assert s_json["unplanned_incidents"] == 1
        assert s_json["planned_incidents"] == 1
        assert s_json["mean_prb"] == 44.55
        assert s_json["sleeping_cells_count"] == 1

        # /api/incidents -> unplanned first, UTC ISO 'Z' timestamps preserved
        r_inc = client.get("/api/incidents")
        assert r_inc.status_code == 200
        inc_json = r_inc.json()
        assert inc_json["total_count"] == 2
        assert [i["classification"] for i in inc_json["incidents"]] == ["unplanned", "planned"]
        assert inc_json["incidents"][0]["start_ts"] == "2026-12-08T01:10:00Z"
        assert inc_json["incidents"][1]["maintenance_ticket"] == "CHG-101"

        # /api/sleeping-cells -> 1 merged entry, total_sleeping_minutes = 15 (excludes 01:10 gap)
        r_sc = client.get("/api/sleeping-cells")
        assert r_sc.status_code == 200
        sc_json = r_sc.json()
        assert sc_json["cell_count"] == 1
        assert sc_json["window_count"] == 2
        cell_entry = sc_json["cells"][0]
        assert cell_entry["cell_id"] == "MH0002-1"
        assert cell_entry["first_start"] == "2026-12-08T01:05:00Z"
        assert cell_entry["last_end"] == "2026-12-08T01:25:00Z"
        assert cell_entry["total_sleeping_minutes"] == 15
        assert cell_entry["day1_traffic_bytes"] == 300_000_000
        assert cell_entry["rrc_conn_day1_total"] == 30
        assert cell_entry["call_attempts_day1_total"] == 60

        # /api/heatmap -> 3 cells x 6 slots, checks all 5 statuses & precedence
        r_hm = client.get("/api/heatmap")
        assert r_hm.status_code == 200
        hm_json = r_hm.json()
        assert hm_json["cell_count"] == 3
        assert hm_json["slot_count"] == 6
        rows_by_id = {r["cell_id"]: r["statuses"] for r in hm_json["rows"]}
        # MH0001-1: 01:00=Up(1), 01:05=Planned(3 over Down), 01:10=Down(2), 01:15=Missing(0), 01:20=Missing(0), 01:25=Up(1)
        assert rows_by_id["MH0001-1"] == "132001"
        # MH0001-2: 01:00=Up(1), 01:05=Up(1), 01:10=Missing(0), 01:15=Missing(0), 01:20=Missing(0), 01:25=Up(1)
        assert rows_by_id["MH0001-2"] == "110001"
        # MH0002-1: 01:00=Up(1), 01:05=Sleeping(4), 01:10=Up(1), 01:15=Sleeping(4), 01:20=Sleeping(4), 01:25=Up(1)
        assert rows_by_id["MH0002-1"] == "141441"

        # /api/data-gaps -> ONLY MH0001 [01:15, 01:25) (2 slots, 10 min); 01:10 single-cell missing NOT a site gap
        r_gaps = client.get("/api/data-gaps")
        assert r_gaps.status_code == 200
        gaps_json = r_gaps.json()
        assert gaps_json["total_gaps"] == 1
        assert gaps_json["total_missing_slots"] == 2
        gap = gaps_json["gaps"][0]
        assert gap["site_id"] == "MH0001"
        assert gap["start_ts"] == "2026-12-08T01:15:00Z"
        assert gap["end_ts"] == "2026-12-08T01:25:00Z"
        assert gap["missing_slots"] == 2
        assert gap["duration_minutes"] == 10
        assert gap["label"] == "No data — not counted as an outage"
        # Gaps do not alter incident counts
        assert r_inc.json()["unplanned_count"] == 1
    finally:
        mongo_client.drop_database(test_db_name)
        mongo_client.close()


def test_stage5_empty_database_and_missing_summary_handled_safely():
    test_db_name = "digiplus_kpi_test_stage5_empty"
    mongo_client = get_mongo_client("mongodb://localhost:27017")
    mongo_client.drop_database(test_db_name)
    db = mongo_client[test_db_name]

    try:
        client = _make_client_with_db(db, _sample_metadata())

        r_sum = client.get("/api/summary")
        assert r_sum.status_code == 404
        assert "not found" in r_sum.json()["detail"].lower()

        assert client.get("/api/incidents").json()["total_count"] == 0
        assert client.get("/api/sleeping-cells").json()["cell_count"] == 0
        assert client.get("/api/data-gaps").json()["total_gaps"] == 0

        r_hm = client.get("/api/heatmap")
        assert r_hm.status_code == 200
        assert r_hm.json()["slot_count"] == 0
        assert r_hm.json()["dimensions_valid"] is False
    finally:
        mongo_client.drop_database(test_db_name)
        mongo_client.close()


def test_stage5_database_error_returns_503():
    class _BrokenCollection:
        def find_one(self, *args, **kwargs):
            raise PyMongoError("Simulated connection failure")

        def find(self, *args, **kwargs):
            raise PyMongoError("Simulated connection failure")

        def aggregate(self, *args, **kwargs):
            raise PyMongoError("Simulated connection failure")

    class _BrokenDB:
        def __getitem__(self, name):
            return _BrokenCollection()

    client = _make_client_with_db(_BrokenDB(), _sample_metadata())
    for path in [
        "/api/summary",
        "/api/incidents",
        "/api/sleeping-cells",
        "/api/heatmap",
        "/api/data-gaps",
        "/api/analytics",
        "/api/workers",
    ]:
        res = client.get(path)
        assert res.status_code == 503
        assert "detail" in res.json()


def test_analytics_and_workers_endpoints_with_unrecorded_and_recorded_telemetry():
    test_db_name = "digiplus_kpi_test_redesign_api"
    mongo_client = get_mongo_client("mongodb://localhost:27017")
    mongo_client.drop_database(test_db_name)
    db = mongo_client[test_db_name]

    try:
        meta = _sample_metadata()
        db["analytics_summary"].insert_one(
            {
                "_id": "kpi_summary",
                "readings_processed": 5,
                "total_traffic_bytes": 2_500_000_000,
                "total_traffic_gb": 2.50,
                "mean_prb": 42.5,
                "counter_restarts": 1,
            }
        )
        db["readings"].insert_many(
            [
                {
                    "cell_id": "MH0001-1",
                    "site_id": "MH0001",
                    "vendor": "ALPHA",
                    "band_mhz": 700,
                    "ts": _ts(1, 0),
                    "dl_bytes_total": 1_000,
                    "traffic_bytes": 0,
                    "normalized_prb": 25.0,
                    "avail_sec": 300,
                },
                {
                    "cell_id": "MH0001-1",
                    "site_id": "MH0001",
                    "vendor": "ALPHA",
                    "band_mhz": 700,
                    "ts": _ts(1, 5),
                    "dl_bytes_total": 1_000_001_000,
                    "traffic_bytes": 1_000_000_000,
                    "normalized_prb": 45.0,
                    "avail_sec": 300,
                },
                {
                    "cell_id": "MH0001-1",
                    "site_id": "MH0001",
                    "vendor": "ALPHA",
                    "band_mhz": 700,
                    "ts": _ts(1, 10),
                    "dl_bytes_total": 500_000_000,
                    "traffic_bytes": 500_000_000,
                    "normalized_prb": None,
                    "avail_sec": 0,
                },
                {
                    "cell_id": "MH0002-1",
                    "site_id": "MH0002",
                    "vendor": "CHARLIE",
                    "band_mhz": 700,
                    "ts": _ts(2, 0),
                    "dl_bytes_total": 1_000_000_000,
                    "traffic_bytes": 1_000_000_000,
                    "normalized_prb": 57.5,
                    "avail_sec": 300,
                },
            ]
        )

        test_settings = Settings(workers=2, mongo_db_name=test_db_name)
        app = create_app()
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_cell_meta] = lambda: meta
        app.dependency_overrides[get_settings] = lambda: test_settings
        client = TestClient(app)

        # /api/analytics assertions
        r_ana = client.get("/api/analytics")
        assert r_ana.status_code == 200
        ana = r_ana.json()
        assert ana["total_traffic_gb"] == 2.5
        assert ana["mean_prb"] == 42.5
        assert ana["valid_prb_count"] == 3
        assert ana["empty_prb_count"] == 1
        assert ana["counter_restarts"] == 1
        assert len(ana["hourly_series"]) == 2
        assert [v["vendor"] for v in ana["by_vendor"]] == ["ALPHA", "CHARLIE"]
        assert sum(b["count"] for b in ana["prb_histogram"]) == 3
        assert ana["top_restart_cells"][0]["cell_id"] == "MH0001-1"
        assert ana["top_restart_cells"][0]["counter_restarts"] == 1

        # /api/workers without worker_runs -> genuine "Not recorded" fallback + real site routing
        r_wrk = client.get("/api/workers")
        assert r_wrk.status_code == 200
        wrk = r_wrk.json()
        assert wrk["configured_workers"] == 2
        assert wrk["telemetry_recorded"] is False
        assert wrk["total_sites"] == 2
        assert len(wrk["workers"]) == 2
        for item in wrk["workers"]:
            assert item["telemetry_recorded"] is False
            assert item["status"] == "Not recorded"
            assert item["rows_processed"] is None
            assert item["batches_processed"] is None
            assert item["duration_seconds"] is None
            assert item["throughput_rows_per_sec"] is None

        expected_w_mh0001 = route_site_to_worker("MH0001", 2)
        expected_w_mh0002 = route_site_to_worker("MH0002", 2)
        worker_map = {w["worker_index"]: w for w in wrk["workers"]}
        assert any(s["site_id"] == "MH0001" for s in worker_map[expected_w_mh0001]["assigned_sites"])
        assert any(s["site_id"] == "MH0002" for s in worker_map[expected_w_mh0002]["assigned_sites"])

        # Now seed worker_runs._id == "latest_run" matching 2 workers
        db["worker_runs"].insert_one(
            {
                "_id": "latest_run",
                "workers_count": 2,
                "recorded_at_utc": _ts(3, 0),
                "total_duration_seconds": 1.25,
                "workers": [
                    {
                        "worker_id": 0,
                        "raw_received": 3,
                        "batches_processed": 1,
                        "duplicates_resolved": 0,
                        "finalized_written": 3,
                        "duration_seconds": 0.45,
                        "throughput_rows_per_sec": 6.7,
                        "status": "Completed",
                        "errors": 0,
                    },
                    {
                        "worker_id": 1,
                        "raw_received": 1,
                        "batches_processed": 1,
                        "duplicates_resolved": 0,
                        "finalized_written": 1,
                        "duration_seconds": 0.35,
                        "throughput_rows_per_sec": 2.9,
                        "status": "Completed",
                        "errors": 0,
                    },
                ],
            }
        )
        r_wrk_rec = client.get("/api/workers")
        assert r_wrk_rec.status_code == 200
        wrk_rec = r_wrk_rec.json()
        assert wrk_rec["telemetry_recorded"] is True
        assert wrk_rec["total_duration_seconds"] == 1.25
        assert wrk_rec["workers"][0]["status"] == "Completed"
        assert wrk_rec["workers"][0]["rows_processed"] == 3
        assert wrk_rec["workers"][0]["batches_processed"] == 1
        assert wrk_rec["workers"][1]["throughput_rows_per_sec"] == 2.9
    finally:
        mongo_client.drop_database(test_db_name)
        mongo_client.close()
