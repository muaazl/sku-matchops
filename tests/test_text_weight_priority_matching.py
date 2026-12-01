from unittest.mock import MagicMock

import pandas as pd
import pytest

from engine.pipelines.matching_logic_pipeline import LogicGates


class TestTextWeightPriorityMatching:
    """Tests to verify that exact/fuzzy text matching takes priority over weight matching."""

    @pytest.fixture
    def mock_embedder(self):
        embedder = MagicMock()
        return embedder

    @pytest.fixture
    def logic_gates(self, mock_embedder):
        return LogicGates(embed_engine=mock_embedder)

    def test_weight_boost_gated_by_text_similarity(self, logic_gates):
        """Test that weight match only adds +2.0 boost if text similarity is sufficient (>= 65)."""
        input_clean = "smak hot spicy mixture 150 g"
        input_no_weights = "smak hot spicy mixture"
        input_w_data = (150.0, "g", "solid")
        input_brands = {"smak"}
        input_flavors = {"hot", "spicy"}

        # Candidate 1: Unrelated product with matching 150g weight ("Smak Spicy Bite 150g")
        cand_spicy_bite = {
            "name": "Smak Spicy Bite 150g",
            "clean_text": "smak spicy bite 150 g",
            "clean_no_weights": "smak spicy bite",
            "weight_val": (150.0, "g", "solid"),
            "brand": "smak",
            "flavor": "spicy",
            "basic_type": "Snacks",
            "generic_keywords": "",
        }

        score_sb, status_sb, reasons_sb = logic_gates.apply_logic_gates(
            input_clean=input_clean,
            input_brands=input_brands,
            input_flavors=input_flavors,
            match_row=cand_spicy_bite,
            raw_ai_score=0.60,  # cosine reranker score
            input_price=0.0,
            input_w_data=input_w_data,
            input_no_weights=input_no_weights,
            domain="market",
        )

        # "smak hot spicy mixture" vs "smak spicy bite" has token_sort_ratio < 65
        # It should NOT receive the +0.10 weight boost into high confidence
        assert "Low Text Sim" in reasons_sb
        # Since raw score was 0.60 and no boost was added, score remains 0.60 (< 0.75 High threshold)
        assert status_sb != "High Confidence"

        # Candidate 2: Similar product name with matching weight
        cand_spicy_mix = {
            "name": "Smak Spicy Hot Mixture 150g",
            "clean_text": "smak spicy hot mixture 150 g",
            "clean_no_weights": "smak spicy hot mixture",
            "weight_val": (150.0, "g", "solid"),
            "brand": "smak",
            "flavor": "spicy, hot",
            "basic_type": "Snacks",
            "generic_keywords": "",
        }

        score_sm, status_sm, reasons_sm = logic_gates.apply_logic_gates(
            input_clean=input_clean,
            input_brands=input_brands,
            input_flavors=input_flavors,
            match_row=cand_spicy_mix,
            raw_ai_score=0.60,
            input_price=0.0,
            input_w_data=input_w_data,
            input_no_weights=input_no_weights,
            domain="market",
        )

        # Token sort ratio is 100%, so it should receive the +0.10 boost
        assert "Weight Match (150)" in reasons_sm
        assert "Low Text Sim" not in reasons_sm

    def test_fuzzy_bypass_scores_highest_even_with_weight_mismatch(self, logic_gates):
        """Test that Whole-SKU Fuzzy Match (100%) achieves max score even if weight mismatches."""
        input_clean = "smak hot spicy mixture 150 g"
        input_no_weights = "smak hot spicy mixture"
        input_w_data = (150.0, "g", "solid")
        input_brands = {"smak"}
        input_flavors = {"hot", "spicy"}

        cand_200g = {
            "name": "Smak Hot & Spicy Mixture 200g",
            "clean_text": "smak hot spicy mixture 200 g",
            "clean_no_weights": "smak hot spicy mixture",
            "weight_val": (200.0, "g", "solid"),
            "brand": "smak",
            "flavor": "hot, spicy",
            "basic_type": "Snacks",
            "generic_keywords": "",
        }

        score_200, status_200, reasons_200 = logic_gates.apply_logic_gates(
            input_clean=input_clean,
            input_brands=input_brands,
            input_flavors=input_flavors,
            match_row=cand_200g,
            raw_ai_score=0.70,
            input_price=0.0,
            input_w_data=input_w_data,
            input_no_weights=input_no_weights,
            domain="market",
        )

        assert "Whole-SKU Fuzzy Match (100%)" in reasons_200
        assert "Weight Mismatch (150 vs 200)" in reasons_200
        assert status_200 == "High Confidence"
        assert score_200 == 1.0  # Max probability score 1.0 for whole-SKU 100% fuzzy match

    def test_token_sorted_map_multi_weight_selection(self):
        """Test that token_sorted_map selects the best pack size or provides mismatch note."""
        from engine.pipelines.matching_pipeline import SKUMatcher

        catalog_df = pd.DataFrame(
            [
                {
                    "name": "Smak Hot & Spicy Mixture 200g",
                    "brand": "Smak",
                    "basic_type": "Snacks",
                    "generic_keywords": "Mix",
                    "clean_text": "smak hot spicy mixture 200 g",
                    "clean_no_weights": "smak hot spicy mixture",
                    "weight_val": (200.0, "g", "solid"),
                },
                {
                    "name": "Smak Hot & Spicy Mixture 150g",
                    "brand": "Smak",
                    "basic_type": "Snacks",
                    "generic_keywords": "Mix",
                    "clean_text": "smak hot spicy mixture 150 g",
                    "clean_no_weights": "smak hot spicy mixture",
                    "weight_val": (150.0, "g", "solid"),
                },
            ]
        )

        mock_cache = MagicMock()
        mock_cache.manage_catalog_cache.return_value = (catalog_df, MagicMock())

        matcher = SKUMatcher(
            catalog_df=catalog_df,
            brands_df=pd.DataFrame(),
            ner_engine=MagicMock(),
            embed_engine=MagicMock(),
            cache_manager=mock_cache,
            logic_gates=MagicMock(),
            domain="market",
        )

        # Verify token_sorted_map holds both entries for the same product text
        sorted_key = "hot mixture smak spicy"
        assert sorted_key in matcher.token_sorted_map
        assert len(matcher.token_sorted_map[sorted_key]) == 2

        # 1. Exact 150g match should select the 150g catalog row
        res_150 = matcher.process_inputs(pd.DataFrame([{"name": "Smak Hot & Spicy Mixture 150G"}]))
        assert res_150.iloc[0]["matched_catalog_name"] == "Smak Hot & Spicy Mixture 150g"

        # 2. 100g query (not in catalog) should match the 100% text match product with mismatch note
        res_100 = matcher.process_inputs(pd.DataFrame([{"name": "Smak Hot & Spicy Mixture 100G"}]))
        assert "Smak Hot & Spicy Mixture" in res_100.iloc[0]["matched_catalog_name"]
        assert "Weight Mismatch" in res_100.iloc[0]["logic_notes"]

        # 3. Query without weight should match with 100% fuzzy match
        res_noweight = matcher.process_inputs(pd.DataFrame([{"name": "Smak Hot & Spicy Mixture"}]))
        assert "Smak Hot & Spicy Mixture" in res_noweight.iloc[0]["matched_catalog_name"]
        assert "Fuzzy Match (100%)" in res_noweight.iloc[0]["logic_notes"]

    def test_fractional_unit_standardization_and_reranker_nan_sanitization(self):
        """Ensure sub-unit scaling keeps decimals (500mg -> 0.5g) and NaNs never leak into rerank prompts."""
        from engine.preprocessing.text_normalizer import (
            format_catalog_row_for_reranker,
            format_matcher_rerank_text,
            standardize_sku_units,
        )

        assert "0.5g" in standardize_sku_units("Vitamin C 500mg")
        assert "0.25g" in standardize_sku_units("Folic Acid 250mg")

        prompt = format_matcher_rerank_text(
            name=float("nan"),
            seller_category=float("nan"),
            brand_or_flavor="nan",
            description=None,
            domain="market",
        )
        assert prompt == "Name: "

        cat_prompt = format_catalog_row_for_reranker(
            {
                "name": "Kraft Cheese 200g",
                "brand": "kraft",
                "description": "nan",
                "seller_category": float("nan"),
            },
            domain="market",
        )
        assert "Brand: kraft" in cat_prompt
        assert "| Description:" not in cat_prompt
        assert "SellerCategory:" not in cat_prompt

    def test_food_unspecified_flavor_cap_after_basic_type_bump_and_lowercase_category(self, logic_gates):
        """Ensure food unspecified-flavor cap runs after basic_type bump and market category gate reads lowercase key."""
        food_gates = LogicGates(
            embed_engine=MagicMock(),
            brands_df=pd.DataFrame([{"name": "chocolate", "aliases": "", "is_weak": False}]),
        )
        cand_food = {
            "name": "Chocolate Waffle",
            "clean_text": "chocolate waffle",
            "clean_no_weights": "chocolate waffle",
            "weight_val": (None, None, None),
            "flavor": "chocolate",
            "basic_type": "Waffle",
        }
        score, status, _ = food_gates.apply_logic_gates(
            input_clean="plain waffle",
            input_brands=None,
            input_flavors=None,
            match_row=cand_food,
            raw_ai_score=0.90,
            input_price=0.0,
            input_w_data=(None, None, None),
            input_no_weights="plain waffle",
            domain="food",
            predicted_basic_type="Waffle",
        )
        from engine.core import config

        assert score < config.CONFIDENCE_THRESHOLD_HIGH
        assert status != "High Confidence"

        cand_market = {
            "name": "Sample Cola 500ml",
            "clean_text": "sample cola 500 ml",
            "clean_no_weights": "sample cola",
            "weight_val": (500.0, "ml", "liquid"),
            "brand": "sample",
            "basic_type": "Soft Drink",
            "category": "Cold Beverages",
        }
        _, _, reasons = logic_gates.apply_logic_gates(
            input_clean="sample cola 500 ml",
            input_brands={"sample"},
            input_flavors=None,
            match_row=cand_market,
            raw_ai_score=0.70,
            input_price=0.0,
            input_w_data=(500.0, "ml", "liquid"),
            input_no_weights="sample cola",
            domain="market",
            input_category="beverages",
        )
        assert "Category Match Bonus" in reasons

    def test_price_gate_reads_lowercase_qdrant_price_and_derives_clean_fields(self, logic_gates):
        """Price gate must read lowercase 'price' from Qdrant payloads and derive missing clean/weight."""
        lean_qdrant_cand = {
            "db_uid": "sample_cola_diet_sugar_drink_500ml#occ_1",
            "name": "Sample Cola Diet Sugar Drink 500ml",
            "description": "",
            "seller_category": "BEVERAGES",
            "price": 250.0,
            "basic_type": "Soft Drink",
        }
        # token_sort_ratio("sample cola zero sugar drink", "sample cola diet sugar drink") is 82.14 (>=80, <90)
        score_match, _, reasons_match = logic_gates.apply_logic_gates(
            input_clean="sample cola zero sugar drink 500ml",
            input_brands=None,
            input_flavors=None,
            match_row=lean_qdrant_cand,
            raw_ai_score=0.65,
            input_price=240.0,
            input_w_data=(500.0, "ml", "liquid"),
            input_no_weights="sample cola zero sugar drink",
            domain="market",
        )
        assert "Price Match: 240.0 vs 250.0" in reasons_match
        assert score_match > 0.65

        lean_mismatch = {**lean_qdrant_cand, "price": 900.0}
        _, _, reasons_mismatch = logic_gates.apply_logic_gates(
            input_clean="sample cola zero sugar drink 500ml",
            input_brands=None,
            input_flavors=None,
            match_row=lean_mismatch,
            raw_ai_score=0.65,
            input_price=240.0,
            input_w_data=(500.0, "ml", "liquid"),
            input_no_weights="sample cola zero sugar drink",
            domain="market",
        )
        assert "Price Mismatch: 240.0 vs 900.0" in reasons_mismatch
