"""Unit tests for canonical lowercase snake_case schemas, slugified db_uid, and entity backfill."""

from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

from backend.core import helpers as backend_helpers
from backend.services.job_callback_service import build_processed_sku_rows
from engine.core import config
from engine.pipelines.indexing_pipeline import CacheManager
from engine.preprocessing.text_normalizer import slugify_uid_base


def test_slugify_uid_base_and_occurrence_uids_parity():
    samples = [
        ("Niromac Aloevera Jelly 80g", "niromac_aloevera_jelly_80g"),
        ("Café Crème (Gold) 200g", "cafe_creme_gold_200g"),
        ("කිරි බත් (Milk Rice)", "කිරි_බත්_milk_rice"),
        ("---!!!---", "item"),
    ]
    for raw, expected_base in samples:
        assert slugify_uid_base(raw) == expected_base
        assert backend_helpers.slugify_uid_base(raw) == expected_base

    df = pd.DataFrame(
        {
            "name": [
                "Coca-Cola 330ml",
                "Coca Cola 330ml",
                "Café Crème",
                "---",
            ]
        }
    )
    slugs, uids = backend_helpers.build_occurrence_uids(df)
    assert slugs == [
        "coca_cola_330ml",
        "coca_cola_330ml",
        "cafe_creme",
        "item",
    ]
    assert uids == [
        "coca_cola_330ml#occ_1",
        "coca_cola_330ml#occ_2",
        "cafe_creme#occ_1",
        "item#occ_1",
    ]


def test_cache_manager_backfills_only_blank_brand_or_flavor_into_column(tmp_path):
    df = pd.DataFrame(
        [
            {
                "db_uid": "anchor_butter_200g#occ_1",
                "name": "Anchor Butter 200g",
                "brand": "Anchor",
                "description": "",
                "seller_category": "DAIRY",
                "category": "Dairy",
                "basic_type": "Butter",
                "generic_keywords": "Dairy, Butter",
                "price": 850.0,
            },
            {
                "db_uid": "maliban_gold_marie_80g#occ_1",
                "name": "Maliban Gold Marie 80g",
                "brand": "",
                "description": "",
                "seller_category": "BISCUITS",
                "category": "Snacks",
                "basic_type": "Biscuits",
                "generic_keywords": "Biscuits",
                "price": 120.0,
            },
        ]
    )

    mock_embed = MagicMock()
    mock_embed.has_learned_sparse = False
    mock_embed.embed_weighted_sku.return_value = {
        "dense": np.ones((2, 4), dtype=np.float32),
        "bm25": [{}, {}],
        "sparse": None,
    }
    mock_ner = MagicMock()
    mock_ner.target_label = "brand"
    mock_ner.batch_extract_entities.return_value = [{"brand": {"maliban"}}]

    orig_cache_dir = config.CACHE_DIR
    config.CACHE_DIR = tmp_path
    try:
        with patch("engine.vector_store.vector_store.VectorStore") as mock_vs_cls:
            mock_vs = mock_vs_cls.return_value
            mock_vs.resolve_catalog_collection_name.return_value = "market_catalog"
            mock_vs.check_collection_exists.return_value = False
            cm = CacheManager(mock_ner, mock_embed)
            out_df, _ = cm.manage_catalog_cache(
                df, pd.DataFrame(), domain="market", force_sync=True
            )
    finally:
        config.CACHE_DIR = orig_cache_dir

    # GLiNER runs only on the blank brand row, writing lowercase directly into `brand`
    mock_ner.batch_extract_entities.assert_called_once()
    assert len(mock_ner.batch_extract_entities.call_args[0][0]) == 1
    assert out_df["brand"].tolist() == ["anchor", "maliban"]
    assert "entities" not in out_df.columns


def test_build_processed_sku_rows_emits_canonical_lowercase_columns():
    market_rows = build_processed_sku_rows(
        job_id="job-market",
        domain="market",
        task="pipeline",
        input_skus=[
            {"name": "Anchor Butter 200g", "price": 850.0, "description": "", "category": "Dairy"}
        ],
        results=[
            {
                "pipeline_source": "Classifier",
                "suggested_basic_type": "Butter",
                "basic_type_confidence": 0.91,
                "suggested_generic_keywords": "Dairy, Butter",
                "generic_keywords_confidence": 0.88,
                "suggested_region": "Dairy & Chilled",
                "region_confidence": 0.84,
                "extracted_brands": ["anchor"],
                "extracted_flavors": [],
                "rules_applied": '["rule_1"]',
            }
        ],
        rule_version="v1",
    )
    m = market_rows[0]
    assert m["basic_type"] == "Butter"
    assert m["generic_keywords"] == '["Dairy", "Butter"]'
    assert m["basic_type_confidence"] == 0.91
    assert m["generic_keywords_confidence"] == 0.88
    assert m["category"] == "Dairy & Chilled"
    assert m["region"] == ""
    assert m["extracted_brands"] == '["anchor"]'
    assert m["extracted_flavors"] is None
    assert m["rules_applied"] == '["rule_1"]'
    for legacy_key in (
        "bt",
        "gk_json",
        "bt_confidence",
        "gk_confidence",
        "flavor_extraction",
        "brand_extraction",
        "rules_applied_json",
    ):
        assert legacy_key not in m

    food_rows = build_processed_sku_rows(
        job_id="job-food",
        domain="food",
        task="pipeline",
        input_skus=[
            {"name": "Chicken Fried Rice", "price": 1200.0, "description": "", "category": "Mains"}
        ],
        results=[
            {
                "pipeline_source": "Classifier",
                "suggested_basic_type": "Fried Rice",
                "basic_type_confidence": 0.95,
                "suggested_generic_keywords": "Fried Rice",
                "generic_keywords_confidence": 0.9,
                "suggested_region": "Sri Lankan",
                "region_confidence": 0.92,
                "extracted_brands": [],
                "extracted_flavors": ["chicken"],
            }
        ],
        rule_version="v1",
    )
    f = food_rows[0]
    assert f["region"] == "Sri Lankan"
    assert f["category"] == ""
    assert f["extracted_flavors"] == '["chicken"]'
