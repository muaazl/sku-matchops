import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.router import api_router
from scripts.ops import sync_sheets


def test_parse_csv_to_upload_skus_filters_and_cleans():
    csv_text = (
        "Name,RefID,Price,Generic keywords,basictype,region,ExtraIgnoredCol\n"
        'Chicken Kottu,SKU-1,1200,"rice,  kottu, spicy ",Kottu,Sri Lankan,drop_me\n'
        ",SKU-EMPTY,500,ignored,Kottu,Sri Lankan,drop_me\n"
    )
    rows = sync_sheets.parse_csv_to_upload_skus(csv_text)
    assert len(rows) == 1
    row = rows[0]
    assert tuple(row.keys()) == sync_sheets.ALLOWED_UPLOAD_COLUMNS
    assert row["Name"] == "Chicken Kottu"
    assert row["RefID"] == "SKU-1"
    assert row["Generic keywords"] == "rice,kottu,spicy "
    assert row["basictype"] == "Kottu"
    assert row["region"] == "Sri Lankan"
    assert "ExtraIgnoredCol" not in row


def test_parse_csv_to_upload_skus_rejects_html_or_missing_headers():
    with pytest.raises(ValueError, match="Name"):
        sync_sheets.parse_csv_to_upload_skus("<!DOCTYPE html><html>Sign in</html>")


def test_fetch_queue_gviz_reads_type_and_infers_fallback(monkeypatch):
    csv_data = (
        "Job ID,Spreadsheet ID,Sheet Name,Type,Domain,Task,Status,Created At\n"
        "j1,ss_tag,Outlet A,tagging,food,pipeline,PENDING,2026-11-09T10:00:00Z\n"
        "j2,ss_up,91212_Outlet A,uploading,food,upload,PENDING,2026-11-09T10:01:00Z\n"
        "j3,ss_up,91213_Outlet B,,food,upload,PENDING,2026-11-09T10:02:00Z\n"
        "j4,ss_up,91214_Outlet C,uploading,food,upload,DONE,2026-11-09T10:03:00Z\n"
    )
    monkeypatch.setattr(sync_sheets, "fetch_sheet_csv_gviz", lambda *a, **kw: csv_data)

    pending = sync_sheets.fetch_queue_gviz("catalog_id")
    assert [p["job_id"] for p in pending] == ["j1", "j2", "j3"]
    assert pending[0]["type"] == "tagging"
    assert pending[1]["type"] == "uploading"
    assert pending[2]["type"] == "uploading"


def test_run_upload_job_executes_host_playwright_and_marks_done(monkeypatch, capsys):
    statuses: list[str] = []
    uploaded_calls: list[dict] = []

    monkeypatch.setattr(
        sync_sheets,
        "update_queue_status",
        lambda _url, _sid, _jid, status: statuses.append(status),
    )
    monkeypatch.setattr(
        sync_sheets,
        "fetch_upload_skus",
        lambda _sid, _sname, _url: [
            {"Name": "Burger", "RefID": "R1", "Generic keywords": "beef,bun"}
        ],
    )
    monkeypatch.setattr(
        sync_sheets,
        "check_backend_health",
        lambda _url: (_ for _ in ()).throw(AssertionError("backend should not be called")),
    )
    monkeypatch.setattr(
        sync_sheets._session,
        "post",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("backend POST not expected")),
    )
    monkeypatch.setattr(
        sync_sheets._session,
        "patch",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("backend PATCH not expected")),
    )

    import engine.pipelines.upload_pipeline as uploader

    def fake_process_upload(
        skus, outlet_id, job_id, progress_callback, is_cancelled, has_more_jobs=False
    ):
        progress_callback("uploading", 50.0)
        assert not is_cancelled()
        uploaded_calls.append(
            {"skus": skus, "outlet_id": outlet_id, "job_id": job_id, "has_more_jobs": has_more_jobs}
        )
        return {
            "results": [{"status": "High (Uploaded)", "sku_name": "Burger"}],
            "pages_processed": 1,
        }

    monkeypatch.setattr(uploader, "process_upload", fake_process_upload)

    ok = sync_sheets.run_upload_job(
        sheet_name="91212_Burger Hub",
        sheet_id="upload_ss_id",
        catalog_sheet_id="catalog_ss_id",
        job_id="uuid-123",
        has_more_jobs=True,
    )
    assert ok is True
    assert statuses == ["UPLOADING", "DONE"]
    assert len(uploaded_calls) == 1
    assert uploaded_calls[0]["outlet_id"] == "91212"
    assert uploaded_calls[0]["has_more_jobs"] is True
    captured = capsys.readouterr().out
    assert "[PROGRESS] uploading: 50%" in captured


def test_run_upload_job_rejects_invalid_outlet_prefix(monkeypatch):
    statuses: list[str] = []
    monkeypatch.setattr(
        sync_sheets,
        "update_queue_status",
        lambda _url, _sid, _jid, status: statuses.append(status),
    )
    ok = sync_sheets.run_upload_job(sheet_name="NoIdTabName", job_id="uuid-bad")
    assert ok is False
    assert statuses == ["FAILED (Invalid Outlet ID)"]


def test_target_page_size_thresholds():
    from engine.pipelines.upload_pipeline import _target_page_size

    assert _target_page_size(1) is None
    assert _target_page_size(10) is None
    assert _target_page_size(11) == "20"
    assert _target_page_size(20) == "20"
    assert _target_page_size(21) == "50"
    assert _target_page_size(50) == "50"
    assert _target_page_size(51) == "100"
    assert _target_page_size(250) == "100"


def test_host_managed_upload_endpoints_unit(monkeypatch):
    import backend.api.endpoints.upload_router as upload_ep
    from backend.schemas.upload_schema import UploadJobStateUpdate, UploadRequest

    dispatched = []
    db_calls = []
    monkeypatch.setattr(
        "backend.services.engine_gateway_service.dispatch_upload_job",
        lambda **kw: dispatched.append(kw),
    )
    monkeypatch.setattr(
        "backend.services.job_service.register_and_dispatch_job",
        lambda **kw: db_calls.append(kw),
    )
    monkeypatch.setattr(
        "backend.services.job_callback_service.record_job_completion",
        lambda **kw: db_calls.append(kw),
    )
    monkeypatch.setattr(
        "backend.repositories.job_progress_repository.set_job_progress",
        lambda *a, **kw: db_calls.append(a),
    )
    monkeypatch.setattr(
        "backend.repositories.job_progress_repository.publish_job_event",
        lambda *a, **kw: db_calls.append(a),
    )

    created = upload_ep.trigger_upload(
        UploadRequest(
            outlet_id_or_name="91212",
            sheet_name="91212_Outlet",
            domain="food",
            host_managed=True,
            skus=[{"Name": "Burger", "RefID": "R1"}],
        ),
    )
    assert created["job_id"].startswith("upload-")
    assert created["status"] == "queued"
    assert created["total_skus"] == 1
    assert dispatched == []
    assert db_calls == []

    r_prog = upload_ep.update_host_upload_job(
        created["job_id"],
        UploadJobStateUpdate(status="running", stage="uploading", progress_pct=25.0),
    )
    assert r_prog == {"status": "running", "cancel_requested": False}

    r_cancel = upload_ep.update_host_upload_job(
        created["job_id"],
        UploadJobStateUpdate(status="cancelled", stage="uploading", progress_pct=50.0),
    )
    assert r_cancel == {"status": "cancelled", "cancel_requested": True}

    r_done = upload_ep.update_host_upload_job(
        created["job_id"],
        UploadJobStateUpdate(status="completed", duration_minutes=0.5),
    )
    assert r_done == {"status": "completed", "cancel_requested": False}
    assert db_calls == []


@pytest.mark.usefixtures("pg")
def test_upload_never_persists_or_surfaces_in_db_and_frontend_apis(pg, monkeypatch):
    from sqlalchemy import text

    from backend.api.middleware.audit_logging_middleware import AuditLoggingMiddleware
    from backend.services import job_callback_service

    with pg.begin() as conn:
        conn.execute(text("TRUNCATE processed_skus, jobs, batches, api_requests CASCADE"))

    dispatched = []
    monkeypatch.setattr(
        "backend.services.engine_gateway_service.dispatch_upload_job",
        lambda **kw: dispatched.append(kw),
    )

    app = FastAPI()
    app.add_middleware(AuditLoggingMiddleware)
    app.include_router(api_router)
    client = TestClient(app)

    try:
        create_resp = client.post(
            "/upload",
            json={
                "outlet_id_or_name": "91212",
                "sheet_name": "91212_Test Outlet",
                "domain": "food",
                "host_managed": True,
                "skus": [{"Name": "Cheese Kottu", "RefID": "REF-1"}],
            },
        )
        assert create_resp.status_code == 200
        job_id = create_resp.json()["job_id"]
        assert dispatched == []

        assert (
            client.patch(
                f"/upload/{job_id}",
                json={"status": "running", "stage": "uploading", "progress_pct": 40.0},
            ).status_code
            == 200
        )
        assert (
            client.patch(
                f"/upload/{job_id}",
                json={"status": "completed", "duration_minutes": 0.25},
            ).status_code
            == 200
        )

        # Even direct engine callback for task="upload" must skip processed_skus/jobs writes
        assert (
            job_callback_service.record_job_completion(
                job_id=job_id,
                domain="food",
                task="upload",
                results=[{"status": "High (Uploaded)", "sku_name": "Cheese Kottu"}],
                rule_version="",
                duration_minutes=0.1,
                high_conf=1,
                med_conf=0,
                low_conf=0,
                match_rate=100.0,
            )
            == 0
        )

        with pg.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM jobs")).scalar() == 0
            assert conn.execute(text("SELECT COUNT(*) FROM processed_skus")).scalar() == 0
            assert conn.execute(text("SELECT COUNT(*) FROM api_requests")).scalar() == 0

        assert client.get(f"/jobs/{job_id}").status_code == 404

        # Seed legacy upload + regular rows to confirm all read endpoints filter upload out
        with pg.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO jobs (id, batch_id, type, status, current_stage, total_items, domain, sheet_name, started_at)
                    VALUES
                        ('up_legacy', 'up_legacy', 'upload', 'completed', 'done', 1, 'food', '91212_Legacy', now()),
                        ('tag_1', 'tag_1', 'pipeline', 'completed', 'done', 1, 'food', 'Menu Tab', now())
                    """
                )
            )
            conn.execute(
                text(
                    """
                    INSERT INTO processed_skus (id, batch_id, sku_index, rule_version, sku_name, domain, confidence, match_source)
                    VALUES
                        ('ps_up_legacy', 'up_legacy', 0, 'v1', 'Legacy Upload SKU', 'food', 0.0, 'Matcher'),
                        ('ps_tag_1', 'tag_1', 0, 'v1', 'Chicken Fried Rice', 'food', 0.95, 'Matcher')
                    """
                )
            )
            conn.execute(
                text(
                    """
                    INSERT INTO api_requests (id, method, path, status_code, duration_ms)
                    VALUES
                        ('req_up_1', 'POST', '/upload', 200, 12),
                        ('req_up_2', 'PATCH', '/upload/up_legacy', 200, 8),
                        ('req_pipe_1', 'POST', '/pipeline', 200, 25)
                    """
                )
            )

        jobs_resp = client.get("/jobs")
        assert jobs_resp.status_code == 200
        assert [j["id"] for j in jobs_resp.json()] == ["tag_1"]
        assert client.get("/jobs/up_legacy").status_code == 404

        skus_resp = client.get("/processed-skus")
        assert skus_resp.status_code == 200
        assert [s["id"] for s in skus_resp.json()] == ["ps_tag_1"]
        assert client.get("/processed-skus/ps_up_legacy").status_code == 404

        export_resp = client.get("/processed-skus/export")
        assert "Chicken Fried Rice" in export_resp.text
        assert "Legacy Upload SKU" not in export_resp.text

        reqs_resp = client.get("/api-requests")
        assert reqs_resp.status_code == 200
        assert [r["id"] for r in reqs_resp.json()] == ["req_pipe_1"]
        assert client.get("/api-requests/req_up_1").status_code == 404

        stats_resp = client.get(
            "/jobs/dashboard-stats", params={"domain": "all", "timeframe": "30d"}
        )
        assert stats_resp.status_code == 200
        assert stats_resp.json()["stats"]["totalProcessedSkus"] == 1
        assert stats_resp.json()["stats"]["totalRequests24h"] == 1
        assert stats_resp.json()["stats"]["jobsCompleted7d"] == 1

        sys_resp = client.get("/system/status")
        assert sys_resp.status_code == 200
        assert sys_resp.json()["processed_skus"] == 1
    finally:
        with pg.begin() as conn:
            conn.execute(text("TRUNCATE processed_skus, jobs, batches, api_requests CASCADE"))


def test_catalog_sync_builds_mappings_and_dictionary_counts(monkeypatch):
    import pandas as pd

    from backend.services import catalog_sync_service

    saved_maps = []
    saved_counts = []
    monkeypatch.setattr(
        "backend.repositories.catalog_repository.replace_basic_type_generic_keywords_mappings",
        lambda domain, inserts: saved_maps.append((domain, inserts)),
    )
    monkeypatch.setattr(
        "backend.repositories.catalog_repository.update_dictionary_catalog_counts",
        lambda domain, gk, bt, cat, br: saved_counts.append((domain, dict(gk), dict(bt), dict(cat), dict(br))),
    )

    df = pd.DataFrame(
        [
            {"basic_type": "Milk", "generic_keywords": "Dairy, Fresh Milk", "category": "Dairy", "brand": "Anchor"},
            {"basic_type": "", "generic_keywords": "nan", "category": "", "brand": ""},
        ]
    )
    res = catalog_sync_service.sync_basic_type_generic_keywords_map_to_database("market", cat_df=df)
    assert res == {"Milk": ["Dairy", "Fresh Milk"]}
    assert len(saved_maps) == 1

    catalog_sync_service.compute_and_store_dictionary_counts("market", cat_df=df)
    assert saved_counts[0][1]["dairy"] == 1
    assert saved_counts[0][2]["milk"] == 1
    assert saved_counts[0][4]["anchor"] == 1
