"""Audit logging service for inbound HTTP traffic and outbound portal/webhook requests."""

import json
import logging
import threading
import time
import uuid
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from backend.core.exceptions import ResourceNotFoundError
from backend.core.security import validate_outbound_url
from backend.repositories import audit_repository

logger = logging.getLogger("matchops.services.audit")

_APPS_SCRIPT_ERROR_STATUSES = {"error", "sheet_not_found"}


def _build_fallback_session() -> requests.Session:
    """Creates a retry-enabled HTTP session for fallback outbound webhook delivery."""
    session = requests.Session()
    retries = Retry(
        total=3,
        connect=3,
        read=2,
        backoff_factor=2,
        status_forcelist=[502, 503, 504],
        allowed_methods=["POST"],
    )
    session.mount("https://", HTTPAdapter(pool_connections=4, pool_maxsize=8, max_retries=retries))
    return session


_fallback_session = _build_fallback_session()


def _resolve_webhook_response(status_code: int, response_text: str) -> tuple[int, str]:
    """Extracts effective audit status and body, flagging Apps Script JSON errors returned on 200."""
    truncated = response_text[:10000] if response_text else ""
    code = int(status_code)
    if 200 <= code < 300 and response_text:
        try:
            body = json.loads(response_text)
        except ValueError:
            body = None
        if (
            isinstance(body, dict)
            and str(body.get("status", "")).lower() in _APPS_SCRIPT_ERROR_STATUSES
        ):
            logger.error(
                f"[WEBHOOK] Apps Script reported callback error on HTTP {code}: {truncated[:500]}"
            )
            return 502, truncated
    return code, truncated


def _deliver_webhook_fallback(*, url: str, payload: dict[str, Any], path: str) -> None:
    """Delivers an outbound webhook from Backend when the Engine transport attempt failed."""
    t0 = time.time()
    try:
        validate_outbound_url(url)
        resp = _fallback_session.post(url, json=payload, timeout=45)
        duration_ms = int((time.time() - t0) * 1000)
        effective_status, response_text = _resolve_webhook_response(
            resp.status_code, resp.text or ""
        )
        logger.info(
            f"[WEBHOOK] Backend fallback to {path} responded with HTTP {resp.status_code} "
            f"(logged status {effective_status}) in {duration_ms}ms"
        )
        record_outbound_request(
            url=url,
            method="POST",
            payload=payload,
            response_status=effective_status,
            response_text=response_text,
            duration_ms=duration_ms,
            path=path,
        )
    except Exception as exc:
        duration_ms = int((time.time() - t0) * 1000)
        logger.error(f"[WEBHOOK] Backend fallback delivery to {path} failed: {exc}")
        record_outbound_request(
            url=url,
            method="POST",
            payload=payload,
            response_status=0,
            response_text=str(exc),
            duration_ms=duration_ms,
            path=path,
        )


def record_engine_webhook_event(webhook: dict[str, Any]) -> None:
    """Persists an Engine outbound webhook record and launches fallback delivery on transport failure."""
    url = str(webhook.get("url", ""))
    method = str(webhook.get("method", "POST"))
    payload = webhook.get("payload", {})
    response_status = int(webhook.get("response_status", 0))
    response_text = str(webhook.get("response_text", ""))
    duration_ms = int(webhook.get("duration_ms", 0))
    path = str(webhook.get("path", "/doPost"))

    record_outbound_request(
        url=url,
        method=method,
        payload=payload,
        response_status=response_status,
        response_text=response_text,
        duration_ms=duration_ms,
        path=path,
    )

    if response_status == 0 and url and method.upper() == "POST" and isinstance(payload, dict):
        logger.warning(
            f"[WEBHOOK] Engine callback to {path} failed transport; dispatching backend fallback."
        )
        threading.Thread(
            target=_deliver_webhook_fallback,
            kwargs={"url": url, "payload": payload, "path": path},
            name="webhook-fallback",
            daemon=True,
        ).start()


def record_api_request(row: dict[str, Any]) -> None:
    """Persists a redacted inbound HTTP request/response audit row."""
    audit_repository.insert_api_request(row)


def record_outbound_request(
    *,
    url: str,
    method: str,
    payload: object,
    response_status: int,
    response_text: str,
    duration_ms: int,
    path: str = "/doPost",
) -> None:
    """Logs outbound HTTP requests (e.g. Google Sheets webhooks, Portal API) to `api_requests`."""
    try:
        payload_str = json.dumps(payload) if isinstance(payload, (dict, list)) else str(payload)
        resp_str = str(response_text) if response_text is not None else ""
        audit_repository.insert_api_request(
            {
                "id": str(uuid.uuid4()),
                "method": method,
                "path": path,
                "payload_json_redacted": payload_str,
                "response_json": resp_str,
                "status_code": response_status,
                "duration_ms": duration_ms,
                "ip_address": "outbound",
                "headers_json": json.dumps({"Content-Type": "application/json"}),
                "query_params_json": json.dumps({"callback_url": url}),
            }
        )
        logger.info(
            f"[DB] Logged outbound {method} request to {path} (status {response_status}) in api_requests."
        )
    except Exception as e:
        logger.error(f"[DB] Failed to log outbound request to DB: {e}")


def list_api_requests(
    *,
    path: str | None = None,
    status_code: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
) -> list[dict[str, Any]]:
    """Lists paginated API request audit logs."""
    return audit_repository.fetch_api_requests(
        path=path,
        status_code=status_code,
        date_from=date_from,
        date_to=date_to,
        page=page,
    )


def fetch_api_request_detail(request_id: str) -> dict[str, Any]:
    """Fetches detailed payload/header audit record or raises ResourceNotFoundError."""
    row = audit_repository.fetch_api_request_by_id(request_id)
    if not row:
        raise ResourceNotFoundError("Request not found")
    return row
