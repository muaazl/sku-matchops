import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

from engine.core import config
from engine.inference.embedding_model import EmbeddingModel
from engine.inference.reranker_model import RerankerModel
from engine.pipelines.classification_pipeline import TaxonomyClassifier
from engine.pipelines.cold_start_pipeline import (
    ClassLifecycleTier,
    ColdStartRouter,
    TaxonomyLifecycleRegistry,
    Tier1ZeroShotClassifier,
    Tier2FewShotClassifier,
    Tier3CentroidClassifier,
)


class TestColdStartRouter(unittest.TestCase):
    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp())
        self.orig_cache_dir = config.CACHE_DIR
        config.CACHE_DIR = self.test_dir

    def tearDown(self):
        config.CACHE_DIR = self.orig_cache_dir
        if self.test_dir.exists():
            shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_taxonomy_lifecycle_registry_partitioning(self):
        """Tests that TaxonomyLifecycleRegistry partitions classes accurately based on N_c."""
        registry = TaxonomyLifecycleRegistry(
            domain="market", cache_dir=self.test_dir, few_shot_threshold=15
        )

        # Create synthetic catalog counts:
        # 'Novel Tag A': 0 examples (Tier 1 Zero-Shot)
        # 'Emerging Tag B': 5 examples (Tier 2 Few-Shot)
        # 'Mature Tag C': 25 examples (Tier 3 Warm Centroid)
        cat_df = pd.DataFrame(
            {
                "name": ["item"] * 30,
                "basic_type": (["Emerging Tag B"] * 5) + (["Mature Tag C"] * 25),
            }
        )

        registered_basic_types = ["Novel Tag A", "Emerging Tag B", "Mature Tag C"]
        descriptions = {
            "Novel Tag A": "A brand new market tag without prior labeled data",
            "Emerging Tag B": "Few examples available",
            "Mature Tag C": "High volume historical category",
        }

        registry.sync_from_catalog(
            registered_basic_types=registered_basic_types,
            descriptions=descriptions,
            cat_df=cat_df,
            embed_engine=None,
        )

        self.assertEqual(registry.get_tier("Novel Tag A"), ClassLifecycleTier.TIER_1_ZERO_SHOT)
        self.assertEqual(registry.get_tier("Emerging Tag B"), ClassLifecycleTier.TIER_2_FEW_SHOT)
        self.assertEqual(registry.get_tier("Mature Tag C"), ClassLifecycleTier.TIER_3_WARM_CENTROID)

        self.assertEqual(registry.get_count("Novel Tag A"), 0)
        self.assertEqual(registry.get_count("Emerging Tag B"), 5)
        self.assertEqual(registry.get_count("Mature Tag C"), 25)

        self.assertIn("Novel Tag A", registry.zero_shot_classes)
        self.assertIn("Emerging Tag B", registry.few_shot_classes)
        self.assertIn("Mature Tag C", registry.warm_classes)

    def test_dynamic_tag_registration(self):
        """Tests runtime dynamic tag registration for newly introduced tags without historical data."""
        registry = TaxonomyLifecycleRegistry(domain="food", cache_dir=self.test_dir)
        registry.register_tag(
            "Artisanal Kombucha", "Fermented effervescent sweetened tea drink", sample_count=0
        )

        self.assertEqual(
            registry.get_tier("Artisanal Kombucha"), ClassLifecycleTier.TIER_1_ZERO_SHOT
        )
        self.assertEqual(registry.get_count("Artisanal Kombucha"), 0)
        self.assertIn("Artisanal Kombucha", registry.zero_shot_classes)
        self.assertEqual(
            registry.class_descriptions["Artisanal Kombucha"],
            "Fermented effervescent sweetened tea drink",
        )

    def test_tier1_zero_shot_cross_encoder_scoring(self):
        """Tests Tier 1 Cross-Encoder evaluation and pair formatting."""
        registry = TaxonomyLifecycleRegistry(domain="market", cache_dir=self.test_dir)
        registry.register_tag(
            "Eco Dishwasher Tablet",
            "Biodegradable plant-based dish cleaning tablets",
            sample_count=0,
        )

        mock_embed = MagicMock(spec=EmbeddingModel)
        mock_rerank = MagicMock(spec=RerankerModel)
        # Mock reranker returning strong cosine similarity score (0.92)
        mock_rerank.score_cross_encoder.return_value = np.array([0.92], dtype=np.float32)

        tier1 = Tier1ZeroShotClassifier(
            embed_engine=mock_embed,
            registry=registry,
            confidence_threshold=0.50,
            rerank_engine=mock_rerank,
        )

        sku_name = "Eco Clean Zero Waste Dishwasher Tablets 30pk"
        tag, conf, source = tier1.predict(sku_name)

        self.assertEqual(tag, "Eco Dishwasher Tablet")
        self.assertGreater(conf, 0.90)
        self.assertEqual(source, "zero-shot")

        # Verify pair formatting: (sku_name, "Basic Type: {bt_name} - {bt_description}")
        mock_rerank.score_cross_encoder.assert_called_once()
        call_pairs = mock_rerank.score_cross_encoder.call_args[0][0]
        self.assertEqual(len(call_pairs), 1)
        self.assertEqual(call_pairs[0][0], sku_name)
        self.assertEqual(
            call_pairs[0][1],
            "Basic Type: Eco Dishwasher Tablet - Biodegradable plant-based dish cleaning tablets",
        )

    def test_tier2_few_shot_knn_and_mlknn_keywords(self):
        """Tests Tier 2 Cosine-Weighted k-NN probability and multi-label generic keyword propagation."""
        registry = TaxonomyLifecycleRegistry(domain="market", cache_dir=self.test_dir)
        registry.register_tag("Oat Milk Barista", sample_count=6)
        registry.register_tag("Almond Milk", sample_count=8)

        mock_vs = MagicMock()
        tier2 = Tier2FewShotClassifier(
            registry=registry,
            vector_store=mock_vs,
            top_k=5,
            confidence_threshold=0.50,
            generic_keywords_weight_threshold=0.35,
        )

        # Synthetic top-k retrieved catalog items with similarities, Basic Types, and Generic Keywords
        neighbor_hits = [
            {
                "basic_type": "Oat Milk Barista",
                "generic_keywords": "oat milk, barista, plant milk",
                "_qdrant_score_": 0.90,
            },
            {
                "basic_type": "Oat Milk Barista",
                "generic_keywords": "oat milk, plant milk",
                "_qdrant_score_": 0.85,
            },
            {
                "basic_type": "Oat Milk Barista",
                "generic_keywords": "oat milk, barista",
                "_qdrant_score_": 0.80,
            },
            {
                "basic_type": "Almond Milk",
                "generic_keywords": "almond milk, nut milk",
                "_qdrant_score_": 0.60,
            },
            {
                "basic_type": "Almond Milk",
                "generic_keywords": "almond milk",
                "_qdrant_score_": 0.50,
            },
        ]
        # Total similarity = 0.90 + 0.85 + 0.80 + 0.60 + 0.50 = 3.65
        # Oat Milk Barista sum = 2.55 -> Prob = 2.55 / 3.65 = 0.6986 (~0.70)
        # Almond Milk sum = 1.10 -> Prob = 1.10 / 3.65 = 0.3013 (~0.30)
        # Keyword weights:
        # 'oat milk': (0.90 + 0.85 + 0.80) / 3.65 = 0.6986 >= 0.35 (KEEP)
        # 'barista': (0.90 + 0.80) / 3.65 = 1.70 / 3.65 = 0.4657 >= 0.35 (KEEP)
        # 'plant milk': (0.90 + 0.85) / 3.65 = 1.75 / 3.65 = 0.4794 >= 0.35 (KEEP)
        # 'almond milk': (0.60 + 0.50) / 3.65 = 1.10 / 3.65 = 0.3013 < 0.35 (DROP)

        best_basic_type, prob, propagated_generic_keywords, src = tier2.evaluate_neighbors(
            neighbor_hits
        )

        self.assertEqual(best_basic_type, "Oat Milk Barista")
        self.assertAlmostEqual(prob, 2.55 / 3.65, places=3)
        self.assertEqual(src, "few-shot")

        # Verify propagated keywords order and thresholds
        self.assertIn("oat milk", propagated_generic_keywords)
        self.assertIn("barista", propagated_generic_keywords)
        self.assertIn("plant milk", propagated_generic_keywords)
        self.assertNotIn("almond milk", propagated_generic_keywords)

    def test_tier3_temperature_scaled_centroid_prediction(self):
        """Tests Tier 3 normalized centroid matrix multiplication with temperature scaling."""
        registry = TaxonomyLifecycleRegistry(domain="market", cache_dir=self.test_dir)
        registry.register_tag("Liquid Detergent", sample_count=50)
        registry.register_tag("Fabric Softener", sample_count=40)

        # Create two orthogonal 1024-dim normalized prototypes
        dim = 1024
        proto_detergent = np.zeros(dim, dtype=np.float32)
        proto_detergent[0] = 1.0

        proto_softener = np.zeros(dim, dtype=np.float32)
        proto_softener[1] = 1.0

        registry.warm_centroids = np.vstack([proto_detergent, proto_softener])
        registry.warm_index_to_class = ["Liquid Detergent", "Fabric Softener"]
        registry.class_to_warm_index = {"Liquid Detergent": 0, "Fabric Softener": 1}

        tier3 = Tier3CentroidClassifier(registry=registry, tau=0.05)

        # Query vector strongly aligned with Liquid Detergent
        query_vec = np.zeros(dim, dtype=np.float32)
        query_vec[0] = 0.95
        query_vec[1] = 0.05
        query_vec /= np.linalg.norm(query_vec)

        pred_class, conf, src = tier3.predict(query_vec)
        self.assertEqual(pred_class, "Liquid Detergent")
        self.assertGreater(conf, 0.99)
        self.assertEqual(src, "trained")

        # Test batch centroid prediction
        batch_vecs = np.vstack([query_vec, proto_softener])
        batch_results = tier3.batch_predict(batch_vecs)
        self.assertEqual(len(batch_results), 2)
        self.assertEqual(batch_results[0][0], "Liquid Detergent")
        self.assertEqual(batch_results[1][0], "Fabric Softener")

    @patch.object(TaxonomyClassifier, "_load_arcface_model", return_value=None)
    def test_router_integration_as_classifier_fallback(self, _mock_load):
        """Tests that ColdStartRouter acts as a seamless fallback inside TaxonomyClassifier."""
        descriptions = {
            "basic_type_descriptions": {
                "Standard Coffee": "Traditional brewed filter coffee",
                "New Cold Brew Tag": "Steeped cold coffee concentrate drink",
            }
        }

        mock_embed = MagicMock(spec=EmbeddingModel)
        mock_embed.encode.return_value = {
            "dense": np.random.randn(2, 1024).astype(np.float32),
            "sparse": [{}, {}],
        }

        # Initialize classifier with "logreg" model without pre-existing training data
        clf = TaxonomyClassifier(
            model=mock_embed,
            domain="market",
            descriptions=descriptions,
            cache_dir=self.test_dir,
        )

        self.assertIsNotNone(clf.cold_start_router)

        # Register a brand new tag dynamically
        clf.register_new_tag(
            "Organic Oat Milk",
            "Plant-based dairy alternative made from organic oats",
        )

        self.assertIn("Organic Oat Milk", clf.cold_start_router.registry.zero_shot_classes)
        self.assertEqual(
            clf.cold_start_router.registry.get_tier("Organic Oat Milk"),
            ClassLifecycleTier.TIER_1_ZERO_SHOT,
        )

    def test_centroids_match_training_cache_keys_with_missing_fields(self):
        """NaN Description/category must key as "" (like training's fillna), and the result is cached."""
        import joblib

        cat_df = pd.DataFrame(
            {
                "name": [f"item {i}" for i in range(20)],
                "description": [np.nan] * 20,
                "category": [np.nan] * 20,
                "basic_type": ["Mature"] * 20,
            }
        )
        vec = np.ones(1024, dtype=np.float32)
        weighted_cache_path = self.test_dir / "market_weighted_skus_cache.pkl"
        joblib.dump(
            {f"item {i}||||": vec for i in range(20)},
            weighted_cache_path,
        )

        registry = TaxonomyLifecycleRegistry(domain="market", cache_dir=self.test_dir)
        registry.sync_from_catalog(["Mature"], {}, cat_df=cat_df)
        self.assertEqual(registry.warm_index_to_class, ["Mature"])
        self.assertTrue((self.test_dir / "market_warm_centroids.pkl").exists())

        # Second boot must load the small centroid cache, not the SKU cache
        weighted_cache_path.unlink()
        registry2 = TaxonomyLifecycleRegistry(domain="market", cache_dir=self.test_dir)
        registry2.sync_from_catalog(["Mature"], {}, cat_df=cat_df)
        self.assertEqual(registry2.warm_index_to_class, ["Mature"])

    def test_route_single_and_batch_parity_on_low_confidence_warm_centroid(self):
        """Low-confidence warm centroids (< REVIEW_THRESHOLD) must return empty so static zero-shot can run."""
        dim = config.EMBEDDING_DIM
        router = ColdStartRouter(
            domain="market",
            embed_engine=MagicMock(spec=EmbeddingModel),
            vector_store=None,
            descriptions={"basic_type_descriptions": {}},
            cache_dir=self.test_dir,
        )
        # 3 orthogonal centroids -> query equidistant to all 3 -> softmax ~0.333 < REVIEW_THRESHOLD (0.50)
        c = np.zeros((3, dim), dtype=np.float32)
        c[0, 0] = 1.0
        c[1, 1] = 1.0
        c[2, 2] = 1.0
        router.registry.warm_centroids = c
        router.registry.warm_index_to_class = ["A", "B", "C"]
        router.registry.class_to_warm_index = {"A": 0, "B": 1, "C": 2}

        q = np.zeros(dim, dtype=np.float32)
        q[:3] = 1.0 / np.sqrt(3.0)
        single = router.route_single(q, sku_name="Unknown Item")
        batch = router.route_batch(q.reshape(1, -1), sku_names=["Unknown Item"])[0]
        self.assertEqual(single, ("", 0.0, "zero-shot", []))
        self.assertEqual(batch, single)

    def test_tier2_few_shot_hydrates_generic_keywords_by_db_uid(self):
        """Tier 2 must propagate GKs via db_uid lookup when Qdrant neighbor hits omit generic_keywords."""
        cat_df = pd.DataFrame(
            {
                "db_uid": ["oat1#occ_1", "oat2#occ_1", "oat3#occ_1", "alm1#occ_1"],
                "name": ["Oat 1", "Oat 2", "Oat 3", "Almond 1"],
                "basic_type": [
                    "Oat Milk Barista",
                    "Oat Milk Barista",
                    "Oat Milk Barista",
                    "Almond Milk",
                ],
                "generic_keywords": [
                    "oat milk, barista, plant milk",
                    "oat milk, plant milk",
                    "oat milk, barista",
                    "almond milk",
                ],
            }
        )
        mock_vs = MagicMock()
        mock_vs.search_catalog_neighbors.return_value = [
            {"db_uid": "oat1#occ_1", "basic_type": "Oat Milk Barista", "_qdrant_score_": 0.90},
            {"db_uid": "oat2#occ_1", "basic_type": "Oat Milk Barista", "_qdrant_score_": 0.85},
            {"db_uid": "oat3#occ_1", "basic_type": "Oat Milk Barista", "_qdrant_score_": 0.80},
            {"db_uid": "alm1#occ_1", "basic_type": "Almond Milk", "_qdrant_score_": 0.55},
        ]
        router = ColdStartRouter(
            domain="market",
            embed_engine=MagicMock(spec=EmbeddingModel),
            vector_store=mock_vs,
            descriptions={
                "basic_type_descriptions": {
                    "Oat Milk Barista": "Oat milk",
                    "Almond Milk": "Almond",
                }
            },
            cat_df=cat_df,
            cache_dir=self.test_dir,
        )
        basic_type, conf, generic_keywords, src = router.tier2_few_shot.predict(
            np.ones(4, dtype=np.float32), "market"
        )
        self.assertEqual(basic_type, "Oat Milk Barista")
        self.assertEqual(src, "few-shot")
        self.assertGreater(conf, 0.7)
        self.assertIn("oat milk", generic_keywords)
        self.assertIn("barista", generic_keywords)
        self.assertNotIn("almond milk", generic_keywords)

    def test_build_generic_keywords_by_uid_feather_and_slug_fallback(self):
        from engine.pipelines.cold_start_pipeline import (
            Tier1ZeroShotClassifier,
            build_generic_keywords_by_uid,
        )

        df = pd.DataFrame(
            {
                "name": ["Oat Milk", "Oat Milk", "Empty Item"],
                "generic_keywords": ["Oat, Milk", "Barista", float("nan")],
            }
        )
        df.to_feather(self.test_dir / "market_catalog_mmap.feather")
        loaded = build_generic_keywords_by_uid(None, "market", cache_dir=self.test_dir)
        self.assertEqual(loaded["oat_milk#occ_1"], "Oat, Milk")
        self.assertEqual(loaded["oat_milk#occ_2"], "Barista")
        self.assertNotIn("empty_item#occ_1", loaded)

        reg = TaxonomyLifecycleRegistry(domain="market", cache_dir=self.test_dir)
        reg.register_tag("Milk", sample_count=0, description="Dairy beverage")
        rerank = MagicMock()
        rerank.score_cross_encoder.return_value = np.array([0.85, 0.25], dtype=np.float32)
        tier1 = Tier1ZeroShotClassifier(
            registry=reg,
            embed_engine=MagicMock(),
            rerank_engine=rerank,
            confidence_threshold=0.40,
        )
        preds = tier1.batch_predict(["Fresh Milk", ""], [["Milk"], ["Milk"]], ["Full cream", ""])
        self.assertEqual(preds[0][0], "Milk")
        self.assertEqual(preds[1], ("", 0.0, "zero-shot"))


if __name__ == "__main__":
    unittest.main()
