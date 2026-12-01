import json
import shutil
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import MagicMock, patch

import joblib
import numpy as np
import pandas as pd
from pandas.errors import Pandas4Warning

from engine.core import config
from engine.pipelines.classification_pipeline import TaxonomyClassifier
from engine.pipelines.ingestion_pipeline import DataIngestion


class TestStagingAndClassifierSync(unittest.TestCase):
    def setUp(self):
        # Create a temporary directory for tests
        self.test_dir = Path(tempfile.mkdtemp())
        self.orig_staging_dir = config.STAGING_DIR
        self.orig_cache_dir = config.CACHE_DIR
        config.STAGING_DIR = self.test_dir / "staged_sheets"
        config.CACHE_DIR = self.test_dir

    def tearDown(self):
        config.STAGING_DIR = self.orig_staging_dir
        config.CACHE_DIR = self.orig_cache_dir
        if self.test_dir.exists():
            shutil.rmtree(self.test_dir)

    def test_required_sheets_for_domain(self):
        market_sheets = DataIngestion.get_required_sheets_for_domain(config.DOMAIN_MARKET)
        self.assertIn("catalog", market_sheets)
        self.assertIn("brands_or_flavors", market_sheets)
        self.assertEqual(market_sheets["brands_or_flavors"], "Market_Brands")
        self.assertEqual(market_sheets["catalog"], config.MARKET_CATALOG_SHEET)

        food_sheets = DataIngestion.get_required_sheets_for_domain(config.DOMAIN_FOOD)
        self.assertIn("catalog", food_sheets)
        self.assertIn("brands_or_flavors", food_sheets)
        self.assertEqual(food_sheets["brands_or_flavors"], "Food_Flavors")
        self.assertEqual(food_sheets["catalog"], config.FOOD_CATALOG_SHEET)

    @patch("engine.pipelines.ingestion_pipeline.requests.get")
    def test_stage_all_sheets_and_cleanup(self, mock_get):
        # Mock requests response
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "Name,basictype,Price\nTest Item,Test BT,10.0\n"
        mock_get.return_value = mock_response

        # Stage sheets for market domain
        staged = DataIngestion.stage_all_sheets("test_sheet_id", domains=[config.DOMAIN_MARKET])
        self.assertTrue(len(staged) > 0)

        # Verify files exist in STAGING_DIR
        for sheet_name, path in staged.items():
            self.assertTrue(Path(path).exists())
            self.assertTrue(DataIngestion.is_sheet_staged(sheet_name))

        manifest_path = Path(config.STAGING_DIR) / "staging_manifest.json"
        self.assertTrue(manifest_path.exists())

        # Test _fetch_sheet_as_csv uses staged file
        with patch.object(DataIngestion, "_download_sheet_with_retries") as mock_download:
            df = DataIngestion._fetch_sheet_as_csv("test_sheet_id", config.MARKET_CATALOG_SHEET)
            self.assertEqual(len(df), 1)
            self.assertEqual(df.iloc[0]["Name"], "Test Item")
            # Should NOT call download since it is staged
            mock_download.assert_not_called()

        # Test cleanup
        DataIngestion.cleanup_staged_sheets()
        for path in staged.values():
            self.assertFalse(Path(path).exists())
        self.assertFalse(manifest_path.exists())

    @patch("engine.pipelines.ingestion_pipeline.requests.get")
    def test_download_sheet_with_retries_resilience(self, mock_get):
        # Fail twice with connection error, succeed on 3rd attempt
        fail_response = Exception("Wi-Fi disconnected")
        success_response = MagicMock()
        success_response.status_code = 200
        success_response.text = "col1,col2\nval1,val2\n"

        mock_get.side_effect = [fail_response, fail_response, success_response]

        with patch("time.sleep") as mock_sleep:
            text = DataIngestion._download_sheet_with_retries(
                "test_sheet", "Test_Tab", max_retries=3, backoff_factor=1.0
            )
            self.assertEqual(text, "col1,col2\nval1,val2\n")
            self.assertEqual(mock_get.call_count, 3)
            self.assertEqual(mock_sleep.call_count, 2)

    def test_classifier_stored_hashes_no_name_error(self):
        # Create a sample cat_df with all required columns
        sample_data = {
            "name": [f"Item {i}" for i in range(20)],
            "basic_type": [f"BT_{i % 3}" for i in range(20)],
            "category": [f"Cat_{i % 2}" for i in range(20)],
            "generic_keywords": [
                f"kw_{i}" + (", kw_common" if i % 2 == 0 else "") for i in range(20)
            ],
            "price": [10.0 + i for i in range(20)],
            "description": [f"Desc {i}" for i in range(20)],
        }
        df = pd.DataFrame(sample_data)

        # Mock embedding model
        mock_model = MagicMock()
        mock_model.encode.return_value = {
            "dense": np.random.randn(len(df), 1024).astype(np.float32)
        }
        mock_model.embed_weighted_sku.return_value = {
            "dense": np.random.randn(len(df), 1024).astype(np.float32)
        }

        # Initialize classifier with mock model
        clf = TaxonomyClassifier.__new__(TaxonomyClassifier)
        clf.domain = config.DOMAIN_MARKET
        clf.cache_dir = self.test_dir
        clf.model = mock_model
        clf.cat_df = df
        clf.basic_type_descs = {"BT_0": "desc 0", "BT_1": "desc 1", "BT_2": "desc 2"}
        clf.third_tag_descs = {"Cat_0": "desc 0", "Cat_1": "desc 1"}
        clf.third_tag_overrides = {}
        clf.basic_type_to_generic_keywords_umbrella = {}
        clf._trained = False

        # Run _try_train
        clf._try_train(force_retrain=True)

        # Verify training succeeded and stored_hashes file was written without NameError
        hash_file = Path(config.CACHE_DIR) / "model_hashes.json"
        self.assertTrue(hash_file.exists())
        with hash_file.open(encoding="utf-8") as f:
            hashes = json.load(f)
        self.assertIn("market_training_state", hashes)
        self.assertTrue(len(hashes["market_training_state"]) > 0)
        self.assertTrue(clf._trained)

    @patch("engine.pipelines.ingestion_pipeline.DataIngestion.load_catalog")
    @patch("engine.pipelines.ingestion_pipeline.DataIngestion.load_classifier_dictionaries")
    def test_rebuild_disk_caches_safe_token_count(self, mock_load_dicts, mock_load_cat):
        from scripts.sync import sync_cache

        # Test catalog with None/float/missing clean_text
        sample_df = pd.DataFrame(
            {
                "name": ["Coca Cola 250ml", "Pepsi Max 500ml", "Sprite 1l"],
                "price": [10.0, 15.0, 20.0],
                "clean_text": [None, np.nan, "sprite 1l"],
            }
        )
        brands_df = pd.DataFrame({"name": ["coca cola", "pepsi"], "aliases": ["", ""]})

        mock_load_cat.return_value = (sample_df, brands_df)
        mock_load_dicts.return_value = {
            "generic_keywords": ["soda"],
            "basic_type": ["beverage"],
            "category": ["drinks"],
        }

        # Should not raise AttributeError: Can only use .str accessor with string values, not floating
        sync_cache("market", "test_sheet_id", "rebuild")

        metadata_path = Path(config.CACHE_DIR) / "market_catalog_metadata.pkl"
        self.assertTrue(metadata_path.exists())
        meta_df = joblib.load(metadata_path)
        self.assertIn("token_count", meta_df.columns)
        self.assertEqual(meta_df.loc[0, "token_count"], 3)  # coca cola 250ml -> 3 tokens

    def test_excel_staging_and_catalog_loading_no_pandas4warning(self):
        import scripts.sync as sync

        xlsx_path = self.test_dir / "sample.xlsx"
        catalog_df = pd.DataFrame(
            {
                "Name": [f"Item {i}" for i in range(10)],
                "Description": [None] * 10,
                "Price": [float("nan") if i % 2 == 0 else 12.5 for i in range(10)],
                "Category": [f"Cat_{i % 2}" for i in range(10)],
                "GenericKeywords": [f"kw_{i % 3}" for i in range(10)],
                "BasicType": [f"BT_{i % 2}" for i in range(10)],
            }
        )
        brands_df = pd.DataFrame({"Name": ["BrandA", "BrandB"], "is_weak": ["true", None]})
        with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
            catalog_df.to_excel(writer, sheet_name="Market Catalog", index=False)
            brands_df.to_excel(writer, sheet_name="Market_Brands", index=False)
            pd.DataFrame({"Cat_0": ["Cat_0", "Cat_1"]}).to_excel(
                writer, sheet_name="Market_Cat", index=False
            )
            pd.DataFrame({"kw": ["kw_0", "kw_1"]}).to_excel(
                writer, sheet_name="Market_GK", index=False
            )
            pd.DataFrame({"bt": ["BT_0", "BT_1"]}).to_excel(
                writer, sheet_name="Market_BT", index=False
            )

        sync_stage_dir = self.test_dir / "sync_stage"
        with warnings.catch_warnings():
            warnings.simplefilter("error", Pandas4Warning)

            with patch.object(sync, "_STAGING_DIR", sync_stage_dir):
                sync._stage_all_from_excel(xlsx_path, domains=["market"])
                self.assertTrue((sync_stage_dir / "Market_Catalog.csv").exists())
                self.assertTrue((sync_stage_dir / "Market_Category.csv").exists())
                self.assertTrue(
                    (
                        sync_stage_dir / "Classifier_Basic_Type_Generic_Keywords_Map_Market.csv"
                    ).exists()
                )

            loaded = sync.load_catalog_data("market", from_sample=True, sample_file=xlsx_path)
            self.assertEqual(len(loaded), 10)
            self.assertTrue((loaded["description"] == "").all())
            self.assertEqual(loaded.loc[0, "price"], 0.0)

            staged = DataIngestion.stage_all_from_excel(str(xlsx_path), domains=["market"])
            self.assertIn("Market_Category", staged)
            self.assertIn("Classifier_Basic_Type_Generic_Keywords_Map_Market", staged)

            cat_df, loaded_brands = DataIngestion.load_catalog_from_sheets(
                "TEST_SHEET", domain="market"
            )
            self.assertEqual(len(cat_df), 10)
            self.assertTrue(pd.api.types.is_bool_dtype(loaded_brands["is_weak"]))
            self.assertEqual(loaded_brands["is_weak"].tolist(), [True, False])

    def test_classifier_and_taxonomy_with_null_numeric_cols_no_pandas4warning(self):
        from engine.preprocessing.taxonomy_preprocessor import (
            augment_basic_type_generic_keywords_map,
            build_basic_type_third_tag_map,
            build_umbrella_generic_keywords_map,
        )

        df = pd.DataFrame(
            {
                "name": [f"Item {i}" for i in range(12)],
                "basic_type": [f"BT_{i % 2}" for i in range(12)],
                "category": [f"Cat_{i % 2}" for i in range(12)],
                "generic_keywords": [f"kw_{i % 2}" for i in range(12)],
                "price": [float("nan") if i % 3 == 0 else 10.0 + i for i in range(12)],
                "description": [None if i % 2 == 0 else f"Desc {i}" for i in range(12)],
            }
        )

        mock_model = MagicMock()
        mock_model.encode.return_value = {"dense": np.random.randn(len(df), 16).astype(np.float32)}
        mock_model.embed_weighted_sku.return_value = {
            "dense": np.random.randn(len(df), 16).astype(np.float32)
        }

        clf = TaxonomyClassifier.__new__(TaxonomyClassifier)
        clf.domain = config.DOMAIN_MARKET
        clf.cache_dir = self.test_dir
        clf.model = mock_model
        clf.cat_df = df
        clf.basic_type_descs = {"BT_0": "d0", "BT_1": "d1"}
        clf.third_tag_descs = {"Cat_0": "c0", "Cat_1": "c1"}
        clf.third_tag_overrides = {}
        clf.basic_type_to_generic_keywords_umbrella = {}
        clf._trained = False

        with warnings.catch_warnings():
            warnings.simplefilter("error", Pandas4Warning)
            clf._try_train(force_retrain=True)
            self.assertTrue(clf._trained)
            self.assertEqual(
                build_basic_type_third_tag_map(df, config.DOMAIN_MARKET),
                {"BT_0": "Cat_0", "BT_1": "Cat_1"},
            )
            self.assertEqual(
                build_umbrella_generic_keywords_map(df),
                {"BT_0": ["kw_0"], "BT_1": ["kw_1"]},
            )
            self.assertEqual(
                augment_basic_type_generic_keywords_map(df, {}, ["kw_0", "kw_1"]),
                {"BT_0": ["kw_0"], "BT_1": ["kw_1"]},
            )


if __name__ == "__main__":
    unittest.main()
