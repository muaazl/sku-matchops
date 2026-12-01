"""Job progress, completion, and failure callback orchestration service."""

import json
import logging
import uuid
from typing import Any

from backend.core.helpers import compute_weighted_confidence, parse_optional_float
from backend.core.observability import MATCH_CONFIDENCE
from backend.repositories import job_progress_repository, job_repository
from backend.services import engine_gateway_service

logger = logging.getLogger("matchops.services.job_callback")


def handle_job_progress(
    *,
    job_id: str,
    progress_pct: float,
    eta: int | None,
    current_stage: str,
) -> None:
    """Persists stage transitions to PostgreSQL and broadcasts live progress via Redis."""
    j_id = str(job_id)
    last_stage, has_mem_stage = job_progress_repository.fetch_cached_job_stage(j_id)

    if last_stage != current_stage or not has_mem_stage:
        try:
            updated, cancel_row = job_repository.update_job_stage_if_active(j_id, current_stage)
            if not updated:
                job_progress_repository.clear_job_progress(j_id)
                if cancel_row and (cancel_row[0] == "cancelled" or bool(cancel_row[1])):
                    try:
                        engine_gateway_service.cancel_engine_job(j_id)
                    except Exception as cancel_err:
                        logger.debug(
                            f"Could not re-signal cancellation for job {j_id}: {cancel_err}"
                        )
                return
        except Exception as e:
            logger.error(f"Failed to update progress for job {j_id} in DB: {e}")

    job_progress_repository.set_job_progress(j_id, pct=progress_pct, eta=eta, stage=current_stage)
    job_progress_repository.publish_job_event(
        {
            "id": j_id,
            "status": "running",
            "current_stage": current_stage,
            "progress_pct": progress_pct,
            "eta_seconds": eta,
        }
    )


def _resolve_tag_confidence(res: dict[str, Any], key: str, source: str) -> float | None:
    """Returns per-tag confidence, falling back to match score for Matcher-sourced rows."""
    tag_val = parse_optional_float(res.get(key))
    if source == "Classifier":
        return tag_val
    if tag_val is not None and tag_val > 0.0:
        return tag_val
    return parse_optional_float(res.get("score", 0.0))


def build_processed_sku_rows(
    job_id: str,
    domain: str,
    task: str,
    input_skus: list[dict],
    results: list[dict[str, Any]],
    rule_version: str,
) -> list[dict[str, Any]]:
    """Maps engine results onto `processed_skus` rows keyed by (job, index, rule_version)."""
    task_lower = (task or "pipeline").lower()
    is_food = (domain or "").strip().lower() == "food"
    rows = []
    for i, res in enumerate(results):
        input_sku = input_skus[i] if i < len(input_skus) else {}

        sku_name = input_sku.get("name") or res.get("sku_name", "")
        input_price = input_sku.get("price")
        input_description = input_sku.get("description") or ""
        input_category = input_sku.get("category") or ""

        generic_keywords = res.get("suggested_generic_keywords", "")
        if generic_keywords is None or generic_keywords == "None":
            generic_keywords = ""
        if task_lower == "matcher":
            conf = res.get("score", 0.0)
            source = "Matcher"
        elif task_lower == "classifier":
            source = "Classifier"
            conf = compute_weighted_confidence(
                res.get("basic_type_confidence"),
                res.get("generic_keywords_confidence"),
                res.get("region_confidence"),
                has_basic_type=bool(res.get("suggested_basic_type")),
                has_generic_keywords=bool(res.get("suggested_generic_keywords")),
                has_region=bool(res.get("suggested_region")),
            )
        else:
            p_src = str(res.get("pipeline_source") or "").strip().lower()
            if p_src == "classifier":
                source = "Classifier"
            elif p_src in ("matcher", "catalogue"):
                source = "Matcher"
            elif res.get("matched_catalog_name") or (
                res.get("score") and float(res.get("score", 0)) > 0
            ):
                source = "Matcher"
            elif (
                res.get("basic_type_confidence")
                and float(res.get("basic_type_confidence", 0)) > 0
            ) or res.get("suggested_basic_type"):
                source = "Classifier"
            else:
                source = "Matcher"

            if source == "Classifier":
                conf = compute_weighted_confidence(
                    res.get("basic_type_confidence"),
                    res.get("generic_keywords_confidence"),
                    res.get("region_confidence"),
                    has_basic_type=bool(res.get("suggested_basic_type")),
                    has_generic_keywords=bool(res.get("suggested_generic_keywords")),
                    has_region=bool(res.get("suggested_region")),
                )
            else:
                conf = res.get("score", 0.0)

        flavor_list = list(res.get("extracted_flavors") or [])
        brand_list = list(res.get("extracted_brands") or [])
        generic_keywords_val = (
            [x.strip() for x in generic_keywords.split(",") if x.strip()]
            if isinstance(generic_keywords, str)
            else generic_keywords
        )
        suggested_third_tag = res.get("suggested_region", "")

        rows.append(
            {
                "id": str(uuid.uuid4()),
                "batch_id": job_id,
                "sku_index": i,
                "rule_version": rule_version,
                "sku_name": sku_name,
                "domain": domain,
                "basic_type": res.get("suggested_basic_type", ""),
                "generic_keywords": json.dumps(generic_keywords_val)
                if generic_keywords_val
                else "[]",
                "region": suggested_third_tag if is_food else "",
                "category": "" if is_food else suggested_third_tag,
                "confidence": parse_optional_float(conf),
                "match_source": source,
                "rules_applied": res.get("rules_applied", ""),
                "logic_notes": res.get("logic_notes", ""),
                "matched_catalog_name": res.get("matched_catalog_name", ""),
                "match_score": parse_optional_float(res.get("score", 0.0)),
                "basic_type_confidence": _resolve_tag_confidence(
                    res, "basic_type_confidence", source
                ),
                "generic_keywords_confidence": _resolve_tag_confidence(
                    res, "generic_keywords_confidence", source
                ),
                "region_confidence": _resolve_tag_confidence(res, "region_confidence", source),
                "input_price": parse_optional_float(input_price),
                "input_description": input_description,
                "input_category": input_category,
                "extracted_flavors": json.dumps(flavor_list) if flavor_list else None,
                "extracted_brands": json.dumps(brand_list) if brand_list else None,
            }
        )
    return rows


def record_job_completion(
    job_id: str,
    domain: str,
    task: str,
    results: list[dict[str, Any]],
    rule_version: str,
    duration_minutes: float,
    high_conf: int,
    med_conf: int,
    low_conf: int,
    match_rate: float,
) -> int:
    """Bulk-upserts per-SKU results and marks the job + batch completed atomically."""
    if (task or "").strip().lower() == "upload":
        logger.info(f"[JOB {job_id}] Skipping DB persistence and SSE broadcast for upload task.")
        job_progress_repository.clear_job_progress(job_id)
        return 0

    written, rows = job_repository.complete_job_atomically(
        job_id=job_id,
        row_builder=lambda input_skus: build_processed_sku_rows(
            job_id, domain, task, input_skus, results, rule_version
        ),
        completed_items=len(results),
        duration_minutes=duration_minutes,
        high_conf=high_conf,
        med_conf=med_conf,
        low_conf=low_conf,
        match_rate=match_rate,
    )
    if written == -1:
        logger.warning(f"[JOB {job_id}] Ignoring completion for cancelled job.")
        job_progress_repository.clear_job_progress(job_id)
        return -1

    for row in rows:
        if row["confidence"] is not None:
            MATCH_CONFIDENCE.observe(row["confidence"])
    logger.info(f"[JOB {job_id}] Persisted {len(rows)} SKU results (rule_version={rule_version}).")

    job_progress_repository.clear_job_progress(job_id)
    job_progress_repository.publish_job_event(
        {
            "id": str(job_id),
            "status": "completed",
            "current_stage": "done",
            "progress_pct": 100.0,
            "eta_seconds": 0,
            "high_conf": high_conf,
            "med_conf": med_conf,
            "low_conf": low_conf,
            "match_rate": match_rate,
            "duration_minutes": duration_minutes,
        }
    )
    return written


def record_job_failure(
    job_id: str,
    error_message: str,
    duration_minutes: float = 0.0,
    is_cancelled: bool = False,
) -> None:
    """Marks a job (and its batch) failed or cancelled and broadcasts the terminal event."""
    updated = job_repository.mark_job_failed_or_cancelled(
        job_id=job_id,
        error_message=error_message,
        duration_minutes=duration_minutes,
        is_cancelled=is_cancelled,
    )
    job_progress_repository.clear_job_progress(job_id)
    if updated == 0:
        return
    job_progress_repository.publish_job_event(
        {
            "id": str(job_id),
            "status": "cancelled" if is_cancelled else "failed",
            "current_stage": "cancelled" if is_cancelled else "failed",
            "error_message": error_message,
            "duration_minutes": duration_minutes,
            "eta_seconds": None,
        }
    )
