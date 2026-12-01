import re

import numpy as np
import pandas as pd

from engine.core import config
from engine.pipelines.classification_pipeline import (
    _get_generic_keywords_regex,
    _rrf_fusion,
    _weighted_fusion,
    get_status,
    get_strategy,
    resolve_generic_keywords_confidence_and_status,
    tag_all_skus,
)
from engine.pipelines.matching_pipeline import (
    filter_matched_generic_keywords,
    is_better_gated_candidate,
)
from engine.pipelines.rules_evaluation_pipeline import run_rules_engine
from engine.pipelines.runtime_pipeline import (
    _get_reranker_model,
    _get_shared_models,
    _get_vector_store,
    get_classifier,
    get_ner_engine,
    get_pipeline,
)
from engine.pipelines.template_pipeline import resolve_template_enrichment_for_sku
from engine.preprocessing.flavor_preprocessor import (
    extract_canonical_flavors,
    resolve_food_mixed_suffix,
)
from engine.preprocessing.text_normalizer import (
    build_ner_input_text,
    clean_prompt_value,
    extract_weight_feature,
    format_catalog_row_for_reranker,
    format_matcher_rerank_text,
    normalize_sku_text,
    parse_tag_set,
    prepare_ner_text,
    standardize_sku_units,
    strip_weight_tokens,
)
from engine.preprocessing.weight_preprocessor import (
    resolve_basic_type_consensus_indices,
    resolve_weight_bypass_candidate,
)


def _build_audit_candidate_trace(
    cand_row,
    cand_idx: int,
    raw_cross_score: float,
    final_cross_score: float,
) -> dict:
    """Formats a catalog candidate row for `stage3_cross_encoder.top_candidates`."""
    return {
        "cand_idx": cand_idx,
        "catalog_name": clean_prompt_value(cand_row.get("name")),
        "description": clean_prompt_value(cand_row.get("description")),
        "seller_category": clean_prompt_value(cand_row.get("seller_category")),
        "brand": clean_prompt_value(cand_row.get("brand")),
        "flavor": clean_prompt_value(cand_row.get("flavor")),
        "basic_type": clean_prompt_value(cand_row.get("basic_type")),
        "generic_keywords": clean_prompt_value(cand_row.get("generic_keywords")),
        "region": clean_prompt_value(cand_row.get("region")),
        "category": clean_prompt_value(cand_row.get("category")),
        "raw_cross_score": raw_cross_score,
        "token_penalty": 0.0,
        "brand_boost": 0.0,
        "final_cross_score": final_cross_score,
    }


def _run_audit_template_enrichment(
    sku_name: str,
    domain: str,
    curr_basic_type: str,
    curr_generic_keywords: str,
    status_to_check: str,
    suggest_fn=None,
) -> tuple[str, str, bool, str, str, dict]:
    """Shared template enrichment helper across matcher, pipeline, and classifier audit paths."""
    return resolve_template_enrichment_for_sku(
        sku_name=sku_name,
        domain=domain,
        curr_basic_type=curr_basic_type,
        curr_generic_keywords=curr_generic_keywords,
        status_to_check=status_to_check,
        suggest_fn=suggest_fn,
    )


def run_sku_audit(
    sku_name: str,
    domain: str = "market",
    task: str = "pipeline",
    price: float = 0.0,
    description: str = "",
    category: str = "",
    pipeline=None,
    classifier=None,
    suggest_fn=None,
) -> dict:
    """
    Executes a complete, transparent, multi-stage diagnostic audit for a SKU item.
    Guarantees 100% telemetry alignment with the production backend pipeline.
    """
    domain = domain.lower()
    task = task.lower()
    if domain not in (config.DOMAIN_MARKET, config.DOMAIN_FOOD):
        domain = config.DOMAIN_MARKET
    if task not in ("pipeline", "matcher", "classifier"):
        task = "pipeline"

    audit_data = {
        "input": {
            "sku_name": sku_name,
            "domain": domain,
            "task": task,
            "price": price,
            "description": description,
            "category": category,
        },
        "stage1_nlp": {},
        "stage2_candidate_retrieval": {},
        "stage3_cross_encoder": {},
        "stage4_logic_gates": [],
        "stage5_matcher_result": {},
        "stage6_escalation": {},
        "stage7_template_enrichment": {},
        "stage8_rules_engine": {},
        "final_output": {},
    }

    effective_sku_name = sku_name
    food_suffix_added = ""

    clean_input = normalize_sku_text(standardize_sku_units(sku_name))
    input_no_weights = strip_weight_tokens(clean_input)
    input_w_data = extract_weight_feature(clean_input)

    if pipeline is None and task != "classifier":
        try:
            pipeline = get_pipeline(domain)
        except Exception:
            pipeline = None

    full_ner_input = build_ner_input_text(sku_name, description, category)
    ner_text = prepare_ner_text(full_ner_input)
    ner_engine = getattr(pipeline, "ner", None) if pipeline else None
    if ner_engine is None and classifier and getattr(classifier, "ner_engine", None):
        ner_engine = classifier.ner_engine
    if ner_engine is None:
        try:
            ner_engine = get_ner_engine(domain)
        except Exception:
            try:
                _, ner_engine = _get_shared_models()
            except Exception:
                ner_engine = None

    extracted_raw = (
        ner_engine.extract_entities(ner_text)
        if ner_engine and hasattr(ner_engine, "extract_entities")
        else {}
    )
    in_brands = parse_tag_set((extracted_raw or {}).get("brand"))
    in_flavors = parse_tag_set((extracted_raw or {}).get("flavor"))

    if domain == config.DOMAIN_FOOD and ner_engine:
        suffix = resolve_food_mixed_suffix(
            sku_name,
            in_flavors,
            meat_flavors=getattr(ner_engine, "meat_flavors", set()),
            vegetable_flavors=getattr(ner_engine, "vegetable_flavors", set()),
            seafood_flavors=getattr(ner_engine, "seafood_flavors", set()),
        )
        if suffix:
            food_suffix_added = suffix
            effective_sku_name = f"{sku_name} {food_suffix_added}"
            clean_input = normalize_sku_text(standardize_sku_units(effective_sku_name))
            input_no_weights = strip_weight_tokens(clean_input)
            input_w_data = extract_weight_feature(clean_input)
            in_flavors.add(suffix)

    extracted_brands = sorted(in_brands)
    extracted_flavors = sorted(in_flavors)

    audit_data["stage1_nlp"] = {
        "raw_sku": sku_name,
        "clean_input": clean_input,
        "weight_stripped_input": input_no_weights,
        "extracted_weights": {
            "value": input_w_data[0],
            "unit": input_w_data[1],
            "physical_form": input_w_data[2],
        },
        "extracted_brands": extracted_brands,
        "extracted_flavors": extracted_flavors,
        "food_domain_effective_sku": effective_sku_name,
        "food_suffix_added": food_suffix_added,
    }

    if task == "classifier":
        _audit_classifier_pipeline(
            audit_data,
            domain,
            effective_sku_name,
            description,
            category,
            price,
            classifier=classifier,
            ner_engine=ner_engine,
            suggest_fn=suggest_fn,
        )
        return audit_data

    encoded = pipeline.embedder.embed_weighted_sku(
        [clean_input], [description], [category], weights=config.MATCHER_WEIGHTS
    )
    input_vec_dense = encoded["dense"][0]
    input_vec_bm25 = (encoded.get("bm25") or [{}])[0]
    input_vec_sparse = (encoded.get("sparse") or [None])[0]

    basic_type_filter = None
    basic_type_prediction = {}
    if pipeline.classifier:
        try:
            basic_type_tag, confidence, source, _ = pipeline.classifier.predict_basic_type(
                input_vec_dense,
                price=price,
                sku_name=effective_sku_name,
                sku_description=description,
            )
            threshold = config.get_basic_type_confidence_threshold(source)
            applied = confidence >= threshold
            if applied:
                basic_type_filter = basic_type_tag
            basic_type_prediction = {
                "predicted_basic_type": basic_type_tag,
                "confidence": float(confidence),
                "source": source,
                "threshold": threshold,
                "filter_applied": applied,
            }
        except Exception as e:
            basic_type_prediction = {"error": str(e)}

    exact_bypass_row = None
    exact_bypass_reason = ""

    if hasattr(pipeline, "exact_match_map") and pipeline.exact_match_map:
        cat_indices = pipeline.exact_match_map.get(clean_input)
        if cat_indices is None and clean_input.endswith(" mixed"):
            cat_indices = pipeline.exact_match_map.get(clean_input[:-6])

        if cat_indices is not None:
            if isinstance(cat_indices, int):
                cat_indices = [cat_indices]

            consensus_indices = resolve_basic_type_consensus_indices(
                pipeline.raw_catalog,
                cat_indices,
                conf_basic_type=basic_type_filter,
                cat_basic_types_lower=getattr(pipeline, "_catalog_basic_types_lower", None),
            )
            selected_idx = consensus_indices[0] if consensus_indices else None

            if selected_idx is not None:
                exact_bypass_row = pipeline.raw_catalog.iloc[selected_idx]
                exact_bypass_reason = "Exact Text Match"

    if (
        exact_bypass_row is None
        and hasattr(pipeline, "token_sorted_map")
        and pipeline.token_sorted_map
    ):
        sorted_input_tokens = " ".join(sorted(str(input_no_weights).split()))
        cand_indices = pipeline.token_sorted_map.get(sorted_input_tokens)
        if cand_indices:
            if isinstance(cand_indices, int):
                cand_indices = [cand_indices]

            valid_cands = resolve_basic_type_consensus_indices(
                pipeline.raw_catalog,
                cand_indices,
                conf_basic_type=basic_type_filter,
                cat_basic_types_lower=getattr(pipeline, "_catalog_basic_types_lower", None),
            )

            if valid_cands:
                selected_idx, weight_reason = resolve_weight_bypass_candidate(
                    pipeline.raw_catalog, valid_cands, input_w_data
                )
                exact_bypass_row = pipeline.raw_catalog.iloc[selected_idx]
                exact_bypass_reason = f"Fuzzy Match (100%){weight_reason}"

    filtered_cands = pd.DataFrame()
    search_strategy = (
        "Basic Type Filtered Hybrid Query" if basic_type_filter else "Full Hybrid Query"
    )

    if exact_bypass_row is not None:
        search_strategy = f"Exact Catalog Lookup ({exact_bypass_reason})"

    if basic_type_filter:
        filtered_cands = pipeline.search_candidates(
            input_vec_dense,
            input_vec_sparse,
            basic_type_filter=basic_type_filter,
            input_vec_bm25=input_vec_bm25,
        )

    unfiltered_cands = pipeline.search_candidates(
        input_vec_dense, input_vec_sparse, input_vec_bm25=input_vec_bm25
    )

    brand_stripped_query = ""
    stripped_candidates_added = 0
    stripped_cands = pd.DataFrame()

    if getattr(config, "ENABLE_BRAND_STRIPPED_SEARCH", True) and in_brands:
        brand_stripped = clean_input
        for b in in_brands:
            pattern = re.compile(r"\b" + re.escape(b) + r"\b", re.IGNORECASE)
            brand_stripped = pattern.sub("", brand_stripped)
        brand_stripped = " ".join(brand_stripped.split()).strip()

        if brand_stripped:
            brand_stripped_query = brand_stripped
            try:
                stripped_encoded = pipeline.embedder.embed_weighted_sku(
                    [brand_stripped], [description], [category], weights=config.MATCHER_WEIGHTS
                )
                stripped_cands = pipeline.search_candidates(
                    stripped_encoded["dense"][0],
                    (stripped_encoded.get("sparse") or [None])[0],
                    input_vec_bm25=(stripped_encoded.get("bm25") or [{}])[0],
                )
                if not stripped_cands.empty:
                    stripped_candidates_added = len(stripped_cands)
            except Exception:
                pass

    all_cands_records = []
    for df_pool in (filtered_cands, unfiltered_cands, stripped_cands):
        if not df_pool.empty:
            all_cands_records.extend(df_pool.to_dict(orient="records"))

    all_cands_records.sort(
        key=lambda c: (
            -round(float(c.get("_qdrant_score_", 0.0) or 0.0), 6),
            str(c.get("clean_text", "")),
            format_catalog_row_for_reranker(c, domain=domain),
            str(c.get("basic_type", "")),
            str(c.get("db_uid", "")),
        )
    )

    seen_cand_keys = set()
    seen_formatted = set()
    rerank_records = []
    rerank_limit = getattr(config, "MATCHER_RERANK_CANDIDATES", 18)
    for cand_row in all_cands_records:
        cand_key = cand_row.get("db_uid") or cand_row.get("clean_text", "")
        if cand_key in seen_cand_keys:
            continue
        formatted_cand = format_catalog_row_for_reranker(cand_row, domain=domain)
        if formatted_cand not in seen_formatted and len(seen_formatted) >= rerank_limit:
            continue
        seen_formatted.add(formatted_cand)
        seen_cand_keys.add(cand_key)
        rerank_records.append(cand_row)

    candidates = pd.DataFrame(rerank_records) if rerank_records else pd.DataFrame()

    audit_data["stage2_candidate_retrieval"] = {
        "classifier_basic_type_prediction": basic_type_prediction,
        "basic_type_filter_used": basic_type_filter,
        "search_strategy": search_strategy,
        "brand_stripped_query": brand_stripped_query,
        "stripped_candidates_added": stripped_candidates_added,
        "total_candidates_found": len(candidates),
    }

    if candidates.empty and exact_bypass_row is None:
        audit_data["final_output"] = {
            "matched_catalog_name": "",
            "score": 0.0,
            "status": "Low / Rejected",
            "logic_notes": "No candidates found in vector store",
            "suggested_basic_type": "",
            "basic_type_confidence": 0.0,
            "basic_type_status": "Low / Rejected",
            "suggested_generic_keywords": "",
            "generic_keywords_confidence": 0.0,
            "generic_keywords_status": "Low / Rejected",
            "suggested_region": "",
            "region_confidence": 0.0,
            "region_status": "Low / Rejected",
        }
        return audit_data

    in_brand_or_flavor = ", ".join(
        extracted_flavors if domain == config.DOMAIN_FOOD else extracted_brands
    )
    formatted_query = format_matcher_rerank_text(
        name=input_no_weights,
        seller_category=category,
        brand_or_flavor=in_brand_or_flavor,
        description=description,
        domain=domain,
    )

    score_by_key = {}
    sorted_indices = np.array([], dtype=int)
    if rerank_records:
        pairs = [
            [
                formatted_query,
                format_catalog_row_for_reranker(cand_row, domain=domain),
            ]
            for cand_row in rerank_records
        ]

        rerank_model = getattr(pipeline, "reranker", None) or pipeline.embedder
        cross_scores = rerank_model.score_cross_encoder(pairs)
        for cand_row, sc in zip(rerank_records, cross_scores):
            cand_key = cand_row.get("db_uid") or cand_row.get("clean_text", "")
            score_by_key[cand_key] = float(sc)

        sorted_indices = np.argsort(cross_scores)[::-1]
        candidates["raw_cross_score"] = cross_scores
        candidates["final_cross_score"] = cross_scores

    top_candidates_trace = []
    if exact_bypass_row is not None:
        top_candidates_trace.append(_build_audit_candidate_trace(exact_bypass_row, 0, 100.0, 100.0))

    for idx in sorted_indices[:10]:
        row = candidates.iloc[idx]
        if (
            exact_bypass_row is not None
            and str(row["name"]).strip().lower() == str(exact_bypass_row["name"]).strip().lower()
        ):
            continue
        top_candidates_trace.append(
            _build_audit_candidate_trace(
                row,
                int(idx),
                float(row["raw_cross_score"]),
                float(row["final_cross_score"]),
            )
        )
    audit_data["stage3_cross_encoder"] = {"top_candidates": top_candidates_trace}

    evaluated_results = []
    best_res = None
    win_reasons = ""
    gate_limit = getattr(config, "MATCHER_LOGIC_GATE_CANDIDATES", 5)

    def eval_cand_df(df_pool: pd.DataFrame) -> list[dict]:
        if df_pool.empty:
            return []

        pool_records = df_pool.to_dict(orient="records")
        scored_pool = []
        for cand_row in pool_records:
            cand_key = cand_row.get("db_uid") or cand_row.get("clean_text", "")
            raw_score = float(score_by_key.get(cand_key, -10.0))
            scored_pool.append((raw_score, cand_row))

        scored_pool.sort(
            key=lambda item: (
                -float(np.round(item[0], 3)),
                str(item[1].get("clean_text", "")),
                str(item[1].get("db_uid", "")),
            )
        )

        res_list = []
        for raw_score, cand_row in scored_pool[:gate_limit]:
            cand_row_copy = dict(cand_row)
            gate_score, gate_status, gate_reasons = pipeline.rules.apply_logic_gates(
                clean_input,
                in_brands,
                in_flavors,
                cand_row_copy,
                raw_score,
                price,
                input_w_data,
                input_no_weights,
                domain=domain,
                input_description=description,
                input_category=category,
                predicted_basic_type=basic_type_filter or "",
            )
            res_list.append(
                {
                    "candidate_name": str(cand_row_copy["name"]),
                    "clean_text": str(
                        cand_row_copy.get("clean_text", cand_row_copy.get("name", ""))
                    ),
                    "raw_cross_score": raw_score,
                    "computed_score": float(gate_score),
                    "status": gate_status,
                    "fuzzy_bypass": gate_reasons.startswith("Whole-SKU Fuzzy Match"),
                    "reasons": gate_reasons,
                    "cand_row": cand_row_copy,
                }
            )
        return res_list

    def _pick_best(eval_list: list[dict]) -> dict | None:
        best = None
        for item in eval_list:
            if is_better_gated_candidate(
                item["computed_score"],
                item["raw_cross_score"],
                item["clean_text"],
                best["computed_score"] if best is not None else None,
                best["raw_cross_score"] if best is not None else None,
                best["clean_text"] if best is not None else None,
            ):
                best = item
        return best

    if exact_bypass_row is not None:
        best_res = {
            "candidate_name": str(exact_bypass_row["name"]),
            "clean_text": str(exact_bypass_row.get("clean_text", exact_bypass_row["name"])),
            "raw_cross_score": 100.0,
            "computed_score": 1.0,
            "status": "High Confidence",
            "fuzzy_bypass": True,
            "reasons": exact_bypass_reason,
            "cand_row": exact_bypass_row,
        }
        evaluated_results.append({**best_res, "rank": 1})
        win_reasons = exact_bypass_reason

    elif basic_type_filter and not filtered_cands.empty:
        filtered_eval = eval_cand_df(filtered_cands)
        fallback_res = _pick_best(filtered_eval)
        for rank_i, item in enumerate(
            sorted(filtered_eval, key=lambda x: x["computed_score"], reverse=True)
        ):
            evaluated_results.append({**item, "rank": rank_i + 1})

        if fallback_res and fallback_res["status"] == "High Confidence":
            best_res = fallback_res
            win_reasons = f"Basic Type Filtered ({basic_type_filter}) | {best_res['reasons']}"
        else:
            unfiltered_pool = (
                pd.concat([unfiltered_cands, stripped_cands], ignore_index=True).drop_duplicates(
                    subset=["clean_text"]
                )
                if (not unfiltered_cands.empty or not stripped_cands.empty)
                else pd.DataFrame()
            )
            unfiltered_eval = eval_cand_df(unfiltered_pool)

            for item in sorted(unfiltered_eval, key=lambda x: x["computed_score"], reverse=True):
                if not any(
                    r["candidate_name"] == item["candidate_name"] for r in evaluated_results
                ):
                    evaluated_results.append({**item, "rank": len(evaluated_results) + 1})

            best_uf = _pick_best(unfiltered_eval)

            if fallback_res is not None and (
                best_uf is None or fallback_res["computed_score"] > best_uf["computed_score"]
            ):
                best_res = fallback_res
                win_reasons = f"Basic Type Filtered ({basic_type_filter}) [Low Confidence Fallback] | {fallback_res['reasons']}"
            elif best_uf is not None:
                best_res = best_uf
                win_reasons = f"Basic Type Fallback (Basic Type: {basic_type_filter}, score: {best_uf['computed_score']:.4f}) | {best_uf['reasons']}"
    else:
        unfiltered_pool = (
            pd.concat([unfiltered_cands, stripped_cands], ignore_index=True).drop_duplicates(
                subset=["clean_text"]
            )
            if (not unfiltered_cands.empty or not stripped_cands.empty)
            else pd.DataFrame()
        )
        unfiltered_eval = eval_cand_df(unfiltered_pool)
        for rank_i, item in enumerate(
            sorted(unfiltered_eval, key=lambda x: x["computed_score"], reverse=True)
        ):
            evaluated_results.append({**item, "rank": rank_i + 1})

        best_res = _pick_best(unfiltered_eval)
        if best_res:
            if basic_type_filter:
                win_reasons = f"Basic Type Fallback (Basic Type: {basic_type_filter}, score: {best_res['computed_score']:.4f}) | {best_res['reasons']}"
            else:
                win_reasons = best_res["reasons"]

    winner_name = best_res["candidate_name"] if best_res else ""

    for res in evaluated_results:
        if res["candidate_name"] == winner_name:
            res["win_status_note"] = "WINNER (Selected as best matching catalog item)"
        elif res["status"] == "Rejected":
            res["win_status_note"] = f"DID NOT WIN: Rejected by logic gate logic ({res['reasons']})"
        else:
            diff = best_res["computed_score"] - res["computed_score"]
            if abs(diff) < 1e-4:
                raw_diff = best_res["raw_cross_score"] - res["raw_cross_score"]
                res["win_status_note"] = (
                    f"DID NOT WIN: Tied computed score ({res['computed_score']:.1f}), lost tie-breaker on raw cross-encoder score by {raw_diff:.4f} pts ({res['reasons']})"
                )
            else:
                res["win_status_note"] = (
                    f"DID NOT WIN: Lower computed score by {diff:.4f} pts ({res['reasons']})"
                )

    audit_data["stage4_logic_gates"] = [
        {k: v for k, v in res.items() if k != "cand_row"} for res in evaluated_results
    ]

    if best_res:
        winner = best_res["cand_row"]
        win_score = best_res["computed_score"]
        win_status = best_res["status"]
        if not win_reasons:
            win_reasons = best_res["reasons"]
    else:
        winner = candidates.iloc[0]
        win_score = 0.0
        win_status = "Low / Rejected"
        win_reasons = "No candidates passed gates"

    orig_generic_keywords = str(winner.get("generic_keywords") or "")
    winner_generic_keywords = filter_matched_generic_keywords(
        match_generic_keywords=orig_generic_keywords,
        domain=domain,
        clean_input=clean_input,
        input_flavors=in_flavors,
        winner_row=winner,
        rules=getattr(pipeline, "rules", None),
        flavor_categories=getattr(pipeline, "flavor_categories", None),
        seafood_pattern=getattr(pipeline, "_seafood_pattern", None),
        mixed_pattern=getattr(pipeline, "_mixed_pattern", None),
        veg_pattern=getattr(pipeline, "_veg_pattern", None),
        specific_flavor_pattern=getattr(pipeline, "_specific_flavor_pattern", None),
    )

    def _clean_val(row, key):
        if key not in row:
            return None
        v = row[key]
        if pd.isna(v):
            return None
        s = str(v).strip()
        return s if s else None

    region_val = _clean_val(winner, "region" if domain == config.DOMAIN_FOOD else "category") or ""

    audit_data["stage5_matcher_result"] = {
        "matched_catalog_name": str(winner["name"]),
        "score": float(win_score),
        "status": win_status,
        "logic_notes": win_reasons,
        "suggested_basic_type": str(winner.get("basic_type") or ""),
        "original_generic_keywords": orig_generic_keywords,
        "filtered_generic_keywords": winner_generic_keywords,
        "suggested_region": region_val,
    }

    if task == "matcher":
        matcher_basic_type = str(winner.get("basic_type") or "")
        matcher_basic_type, matcher_generic_keywords, _, _, _, tmpl_details = (
            _run_audit_template_enrichment(
                effective_sku_name,
                domain,
                matcher_basic_type,
                winner_generic_keywords,
                win_status,
                suggest_fn=suggest_fn,
            )
        )
        audit_data["stage7_template_enrichment"] = tmpl_details
        audit_data["final_output"] = {
            "matched_catalog_name": str(winner["name"]),
            "score": float(win_score),
            "status": win_status,
            "logic_notes": win_reasons,
            "suggested_basic_type": matcher_basic_type,
            "basic_type_confidence": float(win_score),
            "basic_type_status": win_status,
            "suggested_generic_keywords": matcher_generic_keywords,
            "generic_keywords_confidence": float(win_score),
            "generic_keywords_status": win_status,
            "suggested_region": region_val,
            "region_confidence": float(win_score),
            "region_status": win_status,
            "extracted_brands": extracted_brands,
            "extracted_flavors": extracted_flavors,
            "pipeline_source": "Matcher",
            "escalated": False,
            "rules_applied": [],
        }
        return audit_data

    curr_basic_type = str(winner.get("basic_type") or "")
    curr_generic_keywords = winner_generic_keywords
    curr_region = region_val
    basic_type_conf_out = float(win_score)
    basic_type_status_out = win_status
    generic_keywords_conf_out = float(win_score)
    generic_keywords_status_out = win_status
    tt_conf_out = float(win_score)
    tt_status_out = win_status
    pipeline_source = "Matcher"
    escalated = False

    if win_status in config.PIPELINE_ESCALATE_STATUSES:
        escalated = True
        classifier = pipeline.classifier
        if classifier:
            try:
                esc_embs = pipeline.embedder.embed_weighted_sku(
                    [effective_sku_name],
                    [description],
                    [category],
                    weights=config.CLASSIFIER_WEIGHTS,
                )
                query_embeddings = [
                    {
                        "dense": esc_embs["dense"][0],
                        "bm25": (esc_embs.get("bm25") or [{}])[0],
                        "sparse": (esc_embs.get("sparse") or [None])[0],
                    }
                ]

                rerank_model = getattr(pipeline, "reranker", None) or _get_reranker_model(
                    pipeline.embedder
                )
                reranker = (
                    rerank_model
                    if (rerank_model is not None and getattr(rerank_model, "cross_session", None))
                    else None
                )

                clf_results = tag_all_skus(
                    sku_names=[effective_sku_name],
                    sku_categories=[category],
                    query_embeddings=query_embeddings,
                    vector_store=pipeline.vector_store,
                    reranker=reranker,
                    classifier=classifier,
                    sku_descriptions=[description],
                    sku_prices=[price or 0.0],
                    embed_engine=pipeline.embedder,
                    ner_engine=getattr(classifier, "ner_engine", pipeline.ner),
                )

                clf = clf_results[0]
                basic_type_tag = str(clf.get("suggested_basic_type", "") or "").strip()
                basic_type_conf = (
                    float(clf.get("basic_type_confidence", 0.0) or 0.0)
                    if basic_type_tag
                    else 0.0
                )
                generic_keywords_str = str(clf.get("suggested_generic_keywords", ""))
                generic_keywords_conf = float(clf.get("generic_keywords_confidence", 0.0))
                tt_val = str(clf.get("suggested_region", ""))
                tt_conf = float(clf.get("region_confidence", 0.0))

                scale_factor = (
                    0.75 / max(float(config.CONFIDENCE_THRESHOLD_HIGH), 0.01)
                    if float(config.CONFIDENCE_THRESHOLD_HIGH) < 0.75
                    else 1.0
                )
                matcher_norm = min(float(win_score) * scale_factor, 1.0)
                matcher_basic_type_confirmed = "Basic Type Match (" in str(
                    win_reasons or ""
                ) and win_status not in ("Low / Rejected", "Rejected")
                classifier_won = (
                    bool(basic_type_tag)
                    and not matcher_basic_type_confirmed
                    and basic_type_conf > matcher_norm
                )
                pipeline_source = "Classifier" if classifier_won else "Matcher"

                if classifier_won:
                    same_basic_type_with_catalog_generic_keywords = (
                        bool(curr_basic_type and curr_generic_keywords)
                        and curr_basic_type.strip().lower() == basic_type_tag.strip().lower()
                    )
                    curr_basic_type = basic_type_tag
                    basic_type_conf_out = float(basic_type_conf)
                    basic_type_status_out = str(clf.get("basic_type_status") or "")
                    if not same_basic_type_with_catalog_generic_keywords:
                        curr_generic_keywords = generic_keywords_str
                    generic_keywords_conf_out = float(generic_keywords_conf)
                    generic_keywords_status_out = str(clf.get("generic_keywords_status") or "")
                    curr_region = tt_val
                    tt_conf_out = float(tt_conf)
                    tt_status_out = str(clf.get("region_status") or "")

                clf_basic_type_status = str(clf.get("basic_type_status", ""))
                audit_data["stage6_escalation"] = {
                    "escalated": True,
                    "escalation_reason": f"Matcher status '{win_status}' is in PIPELINE_ESCALATE_STATUSES",
                    "classifier_basic_type": basic_type_tag,
                    "classifier_basic_type_confidence": float(basic_type_conf),
                    "classifier_basic_type_status": clf_basic_type_status,
                    "classifier_generic_keywords": generic_keywords_str,
                    "classifier_generic_keywords_confidence": float(generic_keywords_conf),
                    "classifier_region": tt_val,
                    "classifier_region_confidence": float(tt_conf),
                    "matcher_normalized_score": float(matcher_norm),
                    "escalation_winner": pipeline_source,
                }
            except Exception as e:
                audit_data["stage6_escalation"] = {"escalated": True, "error": str(e)}
        else:
            audit_data["stage6_escalation"] = {"escalated": True, "note": "No classifier loaded"}
    else:
        audit_data["stage6_escalation"] = {
            "escalated": False,
            "note": f"Matcher status '{win_status}' does not trigger escalation",
        }

    esc_clf_status = (
        str(audit_data.get("stage6_escalation", {}).get("classifier_basic_type_status", ""))
        if (escalated and pipeline_source == "Classifier")
        else ""
    )
    status_to_check = esc_clf_status or win_status
    (
        curr_basic_type,
        curr_generic_keywords,
        template_applied,
        s_basic_type,
        s_generic_keywords,
        template_details,
    ) = _run_audit_template_enrichment(
        effective_sku_name,
        domain,
        curr_basic_type,
        curr_generic_keywords,
        status_to_check,
        suggest_fn=suggest_fn,
    )
    if template_applied:
        if s_basic_type:
            basic_type_conf_out = max(basic_type_conf_out, 0.95)
            basic_type_status_out = "High Confidence"
        if s_generic_keywords:
            generic_keywords_conf_out = max(generic_keywords_conf_out, 0.95)
            generic_keywords_status_out = "High Confidence"

    audit_data["stage7_template_enrichment"] = template_details

    generic_keywords_list = [
        x.strip() for x in str(curr_generic_keywords).split(",") if x.strip()
    ]
    clf_conf = (
        float(
            audit_data.get("stage6_escalation", {}).get("classifier_basic_type_confidence", 0.0)
        )
        if escalated
        else 0.0
    )
    rules_confidence = max(win_score, clf_conf, 0.95 if template_applied else 0.0)

    record = {
        "sku_name": effective_sku_name,
        "domain": domain,
        "basic_type": curr_basic_type,
        "generic_keywords": generic_keywords_list,
        "region": curr_region if domain == config.DOMAIN_FOOD else None,
        "category": curr_region if domain == config.DOMAIN_MARKET else None,
        "price": price,
        "confidence": rules_confidence,
        "match_source": "Classifier" if pipeline_source == "Classifier" else "Matcher",
        "matched_sku": str(winner["name"]),
        "reasoning": win_reasons,
    }

    aug_record = run_rules_engine(record)
    final_basic_type = str(aug_record.get("basic_type") or "")
    final_generic_keywords = (
        ", ".join(aug_record.get("generic_keywords", []))
        if isinstance(aug_record.get("generic_keywords"), list)
        else str(aug_record.get("generic_keywords") or "")
    )
    final_region = str(
        aug_record.get("region" if domain == config.DOMAIN_FOOD else "category") or ""
    )
    rules_applied = aug_record.get("rules_applied", [])

    audit_data["stage8_rules_engine"] = {
        "rules_applied_count": len(rules_applied),
        "rules_applied": rules_applied,
        "pre_rules_tags": {
            "basic_type": curr_basic_type,
            "generic_keywords": curr_generic_keywords,
            "region": curr_region,
        },
        "post_rules_tags": {
            "basic_type": final_basic_type,
            "generic_keywords": final_generic_keywords,
            "region": final_region,
        },
    }

    audit_data["final_output"] = {
        "matched_catalog_name": str(winner["name"]),
        "score": float(win_score),
        "status": win_status,
        "logic_notes": win_reasons,
        "suggested_basic_type": final_basic_type,
        "basic_type_confidence": basic_type_conf_out,
        "basic_type_status": basic_type_status_out,
        "suggested_generic_keywords": final_generic_keywords,
        "generic_keywords_confidence": generic_keywords_conf_out,
        "generic_keywords_status": generic_keywords_status_out,
        "suggested_region": final_region,
        "region_confidence": tt_conf_out,
        "region_status": tt_status_out,
        "extracted_brands": extracted_brands,
        "extracted_flavors": extracted_flavors,
        "pipeline_source": pipeline_source,
        "escalated": escalated,
        "rules_applied": rules_applied,
    }

    return audit_data


def _audit_classifier_pipeline(
    audit_data: dict,
    domain: str,
    sku_name: str,
    description: str,
    category: str,
    price: float,
    classifier=None,
    embed_engine=None,
    ner_engine=None,
    vector_store=None,
    suggest_fn=None,
) -> dict:
    """Executes a deep multi-stage diagnostic audit for classifier-only task."""
    if classifier is None:
        try:
            classifier = get_classifier(domain)
        except Exception:
            classifier = None

    if embed_engine is None:
        try:
            e_mod, _ = _get_shared_models()
            embed_engine = e_mod
        except Exception:
            pass

    if ner_engine is None:
        if classifier and getattr(classifier, "ner_engine", None):
            ner_engine = classifier.ner_engine
        else:
            try:
                ner_engine = get_ner_engine(domain)
            except Exception:
                pass

    if vector_store is None:
        try:
            vector_store = _get_vector_store()
        except Exception:
            pass

    query_embs = embed_engine.embed_weighted_sku(
        [sku_name], [description], [category], weights=config.CLASSIFIER_WEIGHTS
    )
    vec_dense = query_embs["dense"][0]
    vec_bm25 = (query_embs.get("bm25") or [{}])[0]
    vec_sparse = (query_embs.get("sparse") or [None])[0]
    vec_2d = vec_dense.reshape(1, -1)

    stage1 = audit_data.get("stage1_nlp", {})
    extracted_brands = stage1.get("extracted_brands", [])
    extracted_flavors = stage1.get("extracted_flavors", [])

    market_brand = ""
    if domain == "market" and extracted_brands:
        market_brand = sorted(extracted_brands, key=len, reverse=True)[0].title()

    basic_type_candidates = []
    predicted_basic_type = ""
    basic_type_conf = 0.0
    basic_type_source = "zero-shot"
    p_val = float(price) if price is not None else 0.0

    if (
        getattr(classifier, "basic_type_model", "") == "arcface"
        and getattr(classifier, "_arcface_session", None) is not None
    ):
        proba = classifier._get_arcface_model().predict_probas(vec_2d, [p_val])[0]
        top_indices = np.argsort(proba)[::-1][:10]
        for idx in top_indices:
            basic_type_candidates.append(
                {
                    "basic_type": str(classifier._arcface_classes[idx]),
                    "score": float(proba[idx]),
                    "source": "trained",
                }
            )
        best_idx = int(np.argmax(proba))
        best_prob = float(proba[best_idx])
        if best_prob >= config.BASIC_TYPE_TRAINED_CONFIDENCE_THRESHOLD:
            predicted_basic_type = str(classifier._arcface_classes[best_idx])
            basic_type_conf = best_prob
            basic_type_source = "trained"
    elif (
        getattr(classifier, "basic_type_model", "") == "logreg"
        and classifier._trained
        and getattr(classifier, "_basic_type_clf", None) is not None
    ):
        scaled_p = classifier._preprocess_prices([p_val], is_training=False)
        vec_with_price = np.hstack([vec_2d, scaled_p])
        proba = classifier._basic_type_clf.predict_proba(vec_with_price)[0]
        top_indices = np.argsort(proba)[::-1][:10]
        for idx in top_indices:
            basic_type_candidates.append(
                {
                    "basic_type": str(classifier._basic_type_enc.classes_[idx]),
                    "score": float(proba[idx]),
                    "source": "trained",
                }
            )
        best_idx = int(np.argmax(proba))
        best_prob = float(proba[best_idx])
        if best_prob >= config.BASIC_TYPE_TRAINED_CONFIDENCE_THRESHOLD:
            predicted_basic_type = str(classifier._basic_type_enc.classes_[best_idx])
            basic_type_conf = best_prob
            basic_type_source = "trained"

    cold_router = getattr(classifier, "cold_start_router", None)
    if not predicted_basic_type and cold_router is not None:
        r_tag, r_conf, r_src, _ = cold_router.route_single(
            vec_2d[0], sku_name=sku_name, sku_description=description, price=price
        )
        if r_tag and r_conf >= config.BASIC_TYPE_ZERO_SHOT_CONFIDENCE_THRESHOLD:
            predicted_basic_type = r_tag
            basic_type_conf = r_conf
            basic_type_source = r_src

    if not predicted_basic_type and getattr(classifier, "basic_type_labels", None):
        scores_pure = (vec_2d @ classifier.basic_type_embs_pure.T)[0]
        scores_desc = (vec_2d @ classifier.basic_type_embs_desc.T)[0]
        scores = np.maximum(scores_pure, scores_desc)
        top_indices = np.argsort(scores)[::-1][:10]
        if not basic_type_candidates:
            for idx in top_indices:
                basic_type_candidates.append(
                    {
                        "basic_type": str(classifier.basic_type_labels[idx]),
                        "score": float(scores[idx]),
                        "source": "zero-shot",
                    }
                )
        best_idx = int(np.argmax(scores))
        predicted_basic_type = str(classifier.basic_type_labels[best_idx])
        basic_type_conf = float(scores[best_idx])
        basic_type_source = "zero-shot"

    flavor_conflict = False
    conflict_notes = ""
    if extracted_flavors and predicted_basic_type and hasattr(classifier, "food_flavors_dict"):
        basic_type_flavors = extract_canonical_flavors(
            predicted_basic_type, classifier.food_flavors_dict
        )
        input_flavors = set()
        for f in extracted_flavors:
            input_flavors.update(extract_canonical_flavors(f, classifier.food_flavors_dict))
        if basic_type_flavors and input_flavors and basic_type_flavors.isdisjoint(input_flavors):
            flavor_conflict = True
            conflict_notes = f"Flavor conflict: Basic Type '{predicted_basic_type}' flavors {list(basic_type_flavors)} disjoint from input flavors {list(input_flavors)}"
            predicted_basic_type = ""
            basic_type_conf = 0.0
            basic_type_source = "conflict"

    basic_type_status = get_status(basic_type_conf, bool(predicted_basic_type), basic_type_source)

    audit_data["stage2_basic_type_classification"] = {
        "predicted_basic_type": predicted_basic_type,
        "confidence": basic_type_conf,
        "source": basic_type_source,
        "status": basic_type_status,
        "threshold": config.get_basic_type_confidence_threshold(basic_type_source),
        "flavor_conflict": flavor_conflict,
        "conflict_notes": conflict_notes,
        "top_candidates": basic_type_candidates,
    }

    strategy = get_strategy(classifier.domain)

    guaranteed = list(classifier.get_guaranteed_generic_keywords(predicted_basic_type))
    basic_type_generic_keywords_map = getattr(classifier, "basic_type_generic_keywords_map", {})
    allowed_generic_keywords_for_basic_type = basic_type_generic_keywords_map.get(
        predicted_basic_type, []
    )
    allowed_generic_keywords_lower = {
        kw.lower().strip() for kw in allowed_generic_keywords_for_basic_type
    }

    if predicted_basic_type and predicted_basic_type not in guaranteed:
        basic_type_lower = predicted_basic_type.lower().strip()
        all_known_generic_keywords_lower = {
            kw.lower().strip()
            for kw_list in basic_type_generic_keywords_map.values()
            for kw in kw_list
        }
        if basic_type_lower in all_known_generic_keywords_lower:
            guaranteed.append(predicted_basic_type)

    literal_matched_generic_keywords = []
    sku_name_lower = sku_name.lower()
    if allowed_generic_keywords_for_basic_type:
        generic_keywords_pool = [
            kw.lower().strip() for kw in allowed_generic_keywords_for_basic_type if kw.strip()
        ]
        generic_keywords_map = {
            kw.lower().strip(): kw
            for kw in allowed_generic_keywords_for_basic_type
            if kw.strip()
        }
    else:
        generic_keywords_map = {}
        for kw_list in basic_type_generic_keywords_map.values():
            for kw in kw_list:
                clean = kw.lower().strip()
                if clean and clean not in generic_keywords_map:
                    generic_keywords_map[clean] = kw
        generic_keywords_pool = list(generic_keywords_map.keys())

    if generic_keywords_pool:
        pattern = _get_generic_keywords_regex(tuple(generic_keywords_pool))
        for match in pattern.finditer(sku_name_lower):
            matched_kw_lower = match.group(1)
            original_kw = generic_keywords_map[matched_kw_lower]
            literal_matched_generic_keywords.append(original_kw)
            if original_kw not in guaranteed:
                guaranteed.append(original_kw)

    trained_generic_keywords = []
    trained_conf = 0.0
    trained_generic_keywords_trace = []
    if classifier._trained and getattr(classifier, "_generic_keywords_clf", None) is not None:
        scaled_p = classifier._preprocess_prices([p_val], is_training=False)
        vec_with_price = np.hstack([vec_2d, scaled_p])
        generic_keywords_proba = classifier._generic_keywords_clf.predict_proba(vec_with_price)[0]
        threshold = config.GENERIC_KEYWORDS_TRAINED_CONFIDENCE_THRESHOLD
        predicted_indices = np.nonzero(generic_keywords_proba >= threshold)[0]
        if len(predicted_indices) > 0:
            trained_generic_keywords = classifier._generic_keywords_enc.classes_[
                predicted_indices
            ].tolist()
            trained_conf = float(np.mean(generic_keywords_proba[predicted_indices]))
        for idx in np.argsort(generic_keywords_proba)[::-1][:15]:
            prob = float(generic_keywords_proba[idx])
            if prob >= 0.05:
                trained_generic_keywords_trace.append(
                    {
                        "tag": str(classifier._generic_keywords_enc.classes_[idx]),
                        "score": prob,
                        "threshold_passed": bool(prob >= threshold),
                    }
                )

    trained_generic_keywords_source = "trained" if trained_generic_keywords else "zero-shot"
    search_allowed_tags, early_return = strategy.filter_search_tags(
        allowed_generic_keywords_for_basic_type,
        trained_conf,
        trained_generic_keywords_source,
        guaranteed,
    )

    dense_hits, bm25_hits, sparse_hits = [], [], []
    fused_candidates = []
    scored_candidates = []
    trained_generic_keywords_clean = []
    pruned_by_flavor = []
    synth_added = 0
    guaranteed_clean = list(guaranteed)
    trained_generic_keywords_final = []

    if early_return is not None:
        merged_generic_keywords = list(early_return[0])
        generic_keywords_conf, generic_keywords_status, _ = (
            resolve_generic_keywords_confidence_and_status(
                trained_conf,
                trained_generic_keywords_source,
                float(early_return[1]),
                False,
                bool(merged_generic_keywords),
            )
        )
    else:
        if vector_store is not None:
            dense_hits, bm25_hits, sparse_hits = vector_store.search_tags_hybrid(
                dense_query=vec_dense,
                sparse_query=vec_sparse,
                limit=config.TAG_SEARCH_LIMIT,
                filter_dict_type="generic_keywords",
                domain=classifier.domain,
                allowed_tags=search_allowed_tags,
                bm25_query=vec_bm25,
            )
            if config.FUSION_METHOD == "rrf":
                fused_candidates = _rrf_fusion(dense_hits, bm25_hits, sparse_hits)
            else:
                fused_candidates = _weighted_fusion(dense_hits, bm25_hits, sparse_hits)

        top_candidates = fused_candidates[: config.TOP_K_RETRIEVAL]
        top_candidates = strategy.apply_post_search_filters(
            top_candidates, allowed_generic_keywords_lower
        )

        synth_before = len(top_candidates)
        top_candidates = strategy.inject_synthetic_tags(
            top_candidates, market_brand, predicted_basic_type, category, extracted_flavors
        )
        synth_added = len(top_candidates) - synth_before

        ner_engine_clf = ner_engine or getattr(classifier, "ner_engine", None)
        guaranteed_clean, trained_generic_keywords_clean, top_candidates_clean = (
            strategy.apply_flavor_leak_filters(
                list(guaranteed),
                list(trained_generic_keywords),
                list(top_candidates),
                extracted_flavors,
                ner_engine_clf,
            )
        )

        top_cands_clean_tags = {c["tag"].lower().strip() for c in top_candidates_clean}
        for c in top_candidates:
            if c["tag"].lower().strip() not in top_cands_clean_tags:
                pruned_by_flavor.append(c["tag"])

        rerank_model = _get_reranker_model(embed_engine)
        has_rerank = rerank_model is not None and getattr(rerank_model, "cross_session", None)
        reranked_tags = []
        final_conf = 0.0
        used_reranker = bool(top_candidates_clean and config.USE_RERANKER and has_rerank)

        if used_reranker:
            query_text = (sku_name + " " + description).strip()
            pairs = [[query_text, c["tag"]] for c in top_candidates_clean]
            raw_scores = rerank_model.score_cross_encoder(pairs)
            if isinstance(raw_scores, float) or (
                hasattr(raw_scores, "item") and raw_scores.ndim == 0
            ):
                scores = [float(raw_scores)]
            else:
                scores = [float(s) for s in raw_scores]
            for c, score in zip(top_candidates_clean, scores):
                tag_lower = c["tag"].lower().strip()
                passed = strategy.get_reranker_threshold(
                    score, tag_lower, allowed_generic_keywords_lower
                )
                scored_candidates.append(
                    {
                        "tag": c["tag"],
                        "score": score,
                        "threshold_passed": bool(passed),
                        "source": c.get("source", "hybrid_search"),
                    }
                )
            scored_candidates.sort(key=lambda x: x["score"], reverse=True)
            if scored_candidates:
                top_score = scored_candidates[0]["score"]
                margin_cutoff = max(config.RERANKER_THRESHOLD, top_score - config.RERANKER_MARGIN)
                max_reranked = int(getattr(config, "MAX_RERANKED_GENERIC_KEYWORDS_TAGS", 5) or 0)
                kept_reranked = 0
                for item in scored_candidates:
                    if item["threshold_passed"] and item["score"] < margin_cutoff:
                        item["threshold_passed"] = False
                        item["prune_reason_override"] = (
                            f"Reranker score ({item['score']:.3f}) < margin cutoff ({margin_cutoff:.3f})"
                        )
                    elif item["threshold_passed"]:
                        kept_reranked += 1
                        if max_reranked > 0 and kept_reranked > max_reranked:
                            item["threshold_passed"] = False
                            item["prune_reason_override"] = (
                                f"Exceeded top-{max_reranked} reranked Generic Keywords cap"
                            )

            reranked_tags = [item["tag"] for item in scored_candidates if item["threshold_passed"]]
            if scored_candidates:
                final_conf = scored_candidates[0]["score"]
        else:
            reranked_tags = [c["tag"] for c in top_candidates_clean]
            if top_candidates_clean:
                final_conf = min(1.0, top_candidates_clean[0]["score"])

        trained_generic_keywords_final = strategy.filter_final_trained_generic_keywords(
            trained_generic_keywords_clean, allowed_generic_keywords_lower
        )
        merged_generic_keywords = []
        seen = set()
        for tag in guaranteed_clean + trained_generic_keywords_final + reranked_tags:
            key = tag.lower().strip()
            if key not in seen:
                seen.add(key)
                merged_generic_keywords.append(tag)

        generic_keywords_conf, generic_keywords_status, _ = (
            resolve_generic_keywords_confidence_and_status(
                trained_conf,
                trained_generic_keywords_source,
                final_conf,
                used_reranker,
                bool(merged_generic_keywords),
            )
        )

    all_considered_map = {}

    for g_tag in guaranteed:
        key = g_tag.lower().strip()
        all_considered_map[key] = {
            "tag": g_tag,
            "source": "Guaranteed / Schema"
            if g_tag not in literal_matched_generic_keywords
            else "Literal SKU Match",
            "base_score": 1.0,
            "reranker_score": None,
            "threshold_passed": True,
            "flavor_filter_passed": g_tag in guaranteed_clean,
            "prune_reason": None
            if g_tag in guaranteed_clean
            else "Flavor conflict with SKU entities",
            "is_selected": g_tag in merged_generic_keywords,
        }

    for t_item in trained_generic_keywords_trace:
        key = t_item["tag"].lower().strip()
        if key not in all_considered_map:
            is_kept = t_item["tag"] in trained_generic_keywords_final
            all_considered_map[key] = {
                "tag": t_item["tag"],
                "source": "Trained Multi-Label ML",
                "base_score": t_item["score"],
                "reranker_score": None,
                "threshold_passed": t_item["threshold_passed"],
                "flavor_filter_passed": t_item["tag"] in trained_generic_keywords_clean,
                "prune_reason": None
                if is_kept
                else (
                    "Probability < 0.50"
                    if not t_item["threshold_passed"]
                    else "Filtered by schema / flavor"
                ),
                "is_selected": t_item["tag"] in merged_generic_keywords,
            }

    for s_item in scored_candidates:
        key = s_item["tag"].lower().strip()
        if key not in all_considered_map:
            is_kept = s_item["tag"] in merged_generic_keywords
            all_considered_map[key] = {
                "tag": s_item["tag"],
                "source": "Synthetic Injected"
                if s_item["source"] == "synthetic"
                else "Vector Hybrid Search",
                "base_score": None,
                "reranker_score": s_item["score"],
                "threshold_passed": s_item["threshold_passed"],
                "flavor_filter_passed": True,
                "prune_reason": None
                if s_item["threshold_passed"]
                else s_item.get(
                    "prune_reason_override",
                    f"Reranker score ({s_item['score']:.3f}) < threshold ({config.RERANKER_THRESHOLD})",
                ),
                "is_selected": is_kept,
            }
        else:
            all_considered_map[key]["reranker_score"] = s_item["score"]

    for f_item in fused_candidates[: config.TOP_K_RETRIEVAL]:
        key = f_item["tag"].lower().strip()
        if key not in all_considered_map:
            pruned_reason = (
                "Flavor conflict"
                if f_item["tag"] in pruned_by_flavor
                else "Filtered by schema mapping"
            )
            all_considered_map[key] = {
                "tag": f_item["tag"],
                "source": "Vector Hybrid Search",
                "base_score": f_item["score"],
                "reranker_score": None,
                "threshold_passed": False,
                "flavor_filter_passed": f_item["tag"] not in pruned_by_flavor,
                "prune_reason": pruned_reason,
                "is_selected": False,
            }

    considered_keywords_list = list(all_considered_map.values())
    considered_keywords_list.sort(
        key=lambda x: (
            not x["is_selected"],
            -(x["reranker_score"] if x["reranker_score"] is not None else (x["base_score"] or 0)),
        )
    )

    audit_data["stage3_generic_keywords_classification"] = {
        "suggested_generic_keywords": ", ".join(merged_generic_keywords),
        "confidence": generic_keywords_conf,
        "status": generic_keywords_status,
        "guaranteed_tags": guaranteed_clean,
        "trained_generic_keywords_tags": trained_generic_keywords_final,
        "literal_matched_tags": literal_matched_generic_keywords,
        "vector_search_hits_count": len(dense_hits) + len(bm25_hits) + len(sparse_hits),
        "synthetic_tags_injected": synth_added,
        "pruned_by_flavor_leak": pruned_by_flavor,
        "considered_keywords": considered_keywords_list,
    }

    third_tag_candidates = []
    chosen_third_tag = ""
    third_tag_conf = 0.0
    third_tag_source = "zero-shot"
    override_applied = False

    if predicted_basic_type and predicted_basic_type in classifier.third_tag_overrides:
        chosen_third_tag = classifier.third_tag_overrides[predicted_basic_type]
        third_tag_conf = 1.0
        third_tag_source = "override"
        override_applied = True
        third_tag_candidates.append(
            {
                "tag": chosen_third_tag,
                "score": 1.0,
                "source": "override",
                "note": f"Exact catalog override mapped from Basic Type '{predicted_basic_type}'",
            }
        )
    elif classifier._trained and getattr(classifier, "_third_tag_clf", None) is not None:
        scaled_p = classifier._preprocess_prices([p_val], is_training=False)
        vec_with_price = np.hstack([vec_2d, scaled_p])
        tt_proba = classifier._third_tag_clf.predict_proba(vec_with_price)[0]
        for idx in np.argsort(tt_proba)[::-1][:10]:
            third_tag_candidates.append(
                {
                    "tag": str(classifier._third_tag_enc.classes_[idx]),
                    "score": float(tt_proba[idx]),
                    "source": "trained",
                }
            )
        best_tt_idx = int(np.argmax(tt_proba))
        best_tt_conf = float(tt_proba[best_tt_idx])
        if best_tt_conf >= 0.40:
            chosen_third_tag = str(classifier._third_tag_enc.classes_[best_tt_idx])
            third_tag_conf = best_tt_conf
            third_tag_source = "trained"

    if not chosen_third_tag and classifier.third_tag_labels:
        scores_pure = (vec_2d @ classifier.third_tag_embs_pure.T)[0]
        scores_desc = (vec_2d @ classifier.third_tag_embs_desc.T)[0]
        scores = np.maximum(scores_pure, scores_desc)
        if not third_tag_candidates:
            for idx in np.argsort(scores)[::-1][:10]:
                third_tag_candidates.append(
                    {
                        "tag": str(classifier.third_tag_labels[idx]),
                        "score": float(scores[idx]),
                        "source": "zero-shot",
                    }
                )
        best_tt_idx = int(np.argmax(scores))
        chosen_third_tag = str(classifier.third_tag_labels[best_tt_idx])
        third_tag_conf = float(scores[best_tt_idx])
        third_tag_source = "zero-shot"

    third_tag_status = get_status(third_tag_conf, bool(chosen_third_tag), third_tag_source)
    tag_label = "Region" if domain == "food" else "Category"

    audit_data["stage4_third_tag_classification"] = {
        "tag_label": tag_label,
        "suggested_tag": chosen_third_tag,
        "confidence": third_tag_conf,
        "status": third_tag_status,
        "source": third_tag_source,
        "override_applied": override_applied,
        "top_candidates": third_tag_candidates,
    }

    (
        curr_basic_type,
        new_generic_keywords_str,
        tmpl_ok,
        s_basic_type,
        s_generic_keywords,
        template_details,
    ) = _run_audit_template_enrichment(
        sku_name,
        domain,
        predicted_basic_type,
        ", ".join(merged_generic_keywords),
        basic_type_status,
        suggest_fn=suggest_fn,
    )
    curr_generic_keywords_list = (
        [x.strip() for x in new_generic_keywords_str.split(",") if x.strip()]
        if new_generic_keywords_str
        else []
    )
    if tmpl_ok:
        if s_basic_type:
            basic_type_conf = max(basic_type_conf, 0.95)
            basic_type_status = "AUTO"
            basic_type_source = "template"
        if s_generic_keywords:
            generic_keywords_conf = max(generic_keywords_conf, 0.95)
            generic_keywords_status = "AUTO"

    audit_data["stage7_template_enrichment"] = template_details

    rules_confidence = max(basic_type_conf, generic_keywords_conf, third_tag_conf)
    record = {
        "sku_name": sku_name,
        "domain": domain,
        "basic_type": curr_basic_type,
        "generic_keywords": curr_generic_keywords_list,
        "region": chosen_third_tag if domain == config.DOMAIN_FOOD else None,
        "category": chosen_third_tag if domain == config.DOMAIN_MARKET else None,
        "price": price,
        "confidence": rules_confidence,
        "match_source": "Classifier",
        "matched_sku": "",
        "reasoning": f"Classifier predicted Basic Type='{curr_basic_type}', Generic Keywords='{', '.join(curr_generic_keywords_list)}', {tag_label}='{chosen_third_tag}'",
    }

    aug_record = run_rules_engine(record)
    final_basic_type = str(aug_record.get("basic_type") or "")
    final_generic_keywords = (
        ", ".join(aug_record.get("generic_keywords", []))
        if isinstance(aug_record.get("generic_keywords"), list)
        else str(aug_record.get("generic_keywords") or "")
    )
    final_region = str(
        aug_record.get("region" if domain == config.DOMAIN_FOOD else "category") or ""
    )
    rules_applied = aug_record.get("rules_applied", [])

    audit_data["stage5_rules_engine"] = {
        "rules_applied_count": len(rules_applied),
        "rules_applied": rules_applied,
        "pre_rules_tags": {
            "basic_type": curr_basic_type,
            "generic_keywords": ", ".join(curr_generic_keywords_list),
            "region": chosen_third_tag,
        },
        "post_rules_tags": {
            "basic_type": final_basic_type,
            "generic_keywords": final_generic_keywords,
            "region": final_region,
        },
    }

    audit_data["final_output"] = {
        "suggested_basic_type": final_basic_type,
        "basic_type_confidence": basic_type_conf,
        "basic_type_status": basic_type_status,
        "basic_type_source": basic_type_source,
        "suggested_generic_keywords": final_generic_keywords,
        "generic_keywords_confidence": generic_keywords_conf,
        "generic_keywords_status": generic_keywords_status,
        "suggested_region": final_region,
        "region_confidence": third_tag_conf,
        "region_status": third_tag_status,
        "region_source": third_tag_source,
        "extracted_brands": extracted_brands,
        "extracted_flavors": extracted_flavors,
        "rules_applied": rules_applied,
        "pipeline_source": "Classifier",
    }
    return audit_data
