"""Outlet portal upload dispatch without database or frontend audit persistence."""

import logging
import uuid
from typing import Any

from backend.core import config
from backend.core.exceptions import ServiceValidationError
from backend.core.observability import get_trace_id
from backend.schemas.upload_schema import UploadJobStateUpdate, UploadRequest
from backend.services import engine_gateway_service, job_service

logger = logging.getLogger("matchops.services.upload")

ALLOWED_UPLOAD_COLUMNS = (
    "Name",
    "RefID",
    "Description",
    "Price",
    "Category",
    "Individually Sellable",
    "Brands",
    "Categories",
    "Generic keywords",
    "Promotions",
    "Special Properties and Ingredients",
    "Uncategrized",
    "basictype",
    "dietarypreference",
    "foodstate",
    "mealtime",
    "other",
    "region",
)


def dispatch_upload_payload(job_id: str, request: UploadRequest, task: str) -> dict[str, Any]:
    """Dispatches a portal upload job via Redis queue, falling back to direct Engine gRPC."""
    filtered_skus = [
        {col: sku.get(col, "") for col in ALLOWED_UPLOAD_COLUMNS} for sku in request.skus
    ]
    payload = {
        "job_id": str(job_id),
        "task": task,
        "domain": request.domain or "market",
        "skus": filtered_skus,
        "backend_grpc_url": config.BACKEND_GRPC_URL,
        "sheet_name": request.outlet_id_or_name,
        "callback_url": None,
        "spreadsheet_id": None,
        "trace_id": get_trace_id(),
    }
    queued = job_service.try_enqueue_redis_task(job_id, payload, "upload job")
    if queued is not None:
        return queued
    return engine_gateway_service.dispatch_upload_job(
        job_id=job_id,
        skus_payload=filtered_skus,
        domain=request.domain or "market",
        outlet_id_or_name=request.outlet_id_or_name or "",
        task=task,
    )


def dispatch_upload(request: UploadRequest) -> dict[str, Any]:
    """Validates and dispatches an upload job ephemerally without DB persistence."""
    if not request.skus:
        raise ServiceValidationError("'skus' list is empty.")

    job_id = f"upload-{uuid.uuid4().hex[:12]}"
    logger.info(
        f"[UPLOAD {job_id}] Accepted {len(request.skus)} SKUs for {request.outlet_id_or_name} "
        "(ephemeral, no DB logging)"
    )
    if not request.host_managed:
        dispatch_upload_payload(job_id=job_id, request=request, task="upload")

    return {"job_id": job_id, "status": "queued", "total_skus": len(request.skus)}


def update_host_upload_state(_job_id: str, body: UploadJobStateUpdate) -> dict[str, Any]:
    """Acknowledges host upload state updates without persisting to DB or broadcasting SSE."""
    return {"status": body.status, "cancel_requested": body.status == "cancelled"}
