import hashlib
import json
import logging
import math
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any

import pandas as pd
import polars as pl
import requests

from engine.core import config
from engine.preprocessing.text_normalizer import (
    extract_weight_feature,
    normalize_sku_text,
    slugify_uid_base,
    standardize_sku_units,
    strip_weight_tokens,
)
from engine.preprocessing.weight_preprocessor import calculate_row_hash, clean_price_value

logger = logging.getLogger("matchops.ingestion")


def _nan_to_none(row: dict) -> dict:
    """pandas NaN -> None."""
    return {k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in row.items()}


def _flag(val) -> int:
    return int(val) if val is not None and not pd.isna(val) else 0


class DataIngestion:
    """Handles data ingestion from external sources (Google Sheets) and local cache."""

    _catalog_mem_cache: dict[str, pd.DataFrame] = {}
    _brands_mem_cache: dict[str, pd.DataFrame] = {}
    _load_lock = threading.RLock()

    @staticmethod
    def clear_mem_cache(domain: str | None = None) -> None:
        """Clears the in-memory DataFrames cache."""
        if domain:
            DataIngestion._catalog_mem_cache.pop(domain, None)
            DataIngestion._brands_mem_cache.pop(domain, None)
            logger.info(f"[LOAD] [{domain.upper()}] Cleared in-memory cache.")
        else:
            DataIngestion._catalog_mem_cache.clear()
            DataIngestion._brands_mem_cache.clear()
            logger.info("[LOAD] Cleared all in-memory caches.")

    @staticmethod
    def _get_staged_path(sheet_name: str) -> Path:
        """Returns the local staging filepath for a given sheet name."""
        safe_name = (
            "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in sheet_name) + ".csv"
        )
        return Path(config.STAGING_DIR) / safe_name

    @staticmethod
    def is_sheet_staged(sheet_name: str) -> bool:
        """Checks if a sheet has already been staged locally."""
        path = DataIngestion._get_staged_path(sheet_name)
        return path.is_file() and path.stat().st_size > 0

    @staticmethod
    def _download_sheet_with_retries(
        sheet_id: str,
        sheet_name: str,
        max_retries: int = 3,
        backoff_factor: float = 1.5,
        timeout: int = 30,
    ) -> str:
        """Downloads a Google Sheet tab as raw CSV text with retries and exponential backoff."""
        encoded_name = sheet_name.replace(" ", "%20")
        url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={encoded_name}"

        last_exception = None
        for attempt in range(1, max_retries + 1):
            try:
                r = requests.get(url, timeout=timeout)
                r.raise_for_status()
                text = r.text
                if not text or not text.strip():
                    raise ValueError(
                        f"Received empty response from Google Sheets for tab '{sheet_name}'."
                    )
                return text
            except Exception as e:
                last_exception = e
                if attempt < max_retries:
                    wait_time = backoff_factor**attempt
                    logger.warning(
                        f"[DOWNLOAD] (Attempt {attempt}/{max_retries}) Failed to download sheet '{sheet_name}': {e}. "
                        f"Retrying in {wait_time:.1f}s..."
                    )
                    time.sleep(wait_time)
                else:
                    logger.critical(
                        f"[DOWNLOAD] (Attempt {attempt}/{max_retries}) Final failure downloading sheet '{sheet_name}': {e}"
                    )
        raise ConnectionError(
            f"Failed to download Google Sheet '{sheet_name}' after {max_retries} attempts. "
            f"Original error: {last_exception}"
        ) from last_exception

    @staticmethod
    def get_required_sheets_for_domain(domain: str) -> dict[str, str]:
        """Returns the dictionary of logical keys to actual Google Sheet tab names for a domain."""
        third_tag_key = config.get_third_tag_col(domain)
        third_tag_sheet = "Region" if domain == config.DOMAIN_FOOD else "Category"
        domain_suffix = "Food" if domain == config.DOMAIN_FOOD else "Market"

        return {
            "catalog": config.FOOD_CATALOG_SHEET
            if domain == config.DOMAIN_FOOD
            else config.MARKET_CATALOG_SHEET,
            "brands_or_flavors": "Food_Flavors"
            if domain == config.DOMAIN_FOOD
            else "Market_Brands",
            "generic_keywords": f"{domain_suffix}_GK",
            "basic_type": f"{domain_suffix}_BT",
            third_tag_key: f"{domain_suffix}_{third_tag_sheet}",
        }

    @staticmethod
    def stage_all_sheets(
        sheet_id: str, domains: list[str] | None = None, max_retries: int = 3
    ) -> dict[str, str]:
        """
        Pre-downloads all Google Sheet tabs for all specified domains upfront into the local staging cache.
        """
        if not domains:
            domains = [config.DOMAIN_MARKET, config.DOMAIN_FOOD]

        os.makedirs(config.STAGING_DIR, exist_ok=True)
        staged_files: dict[str, str] = {}

        sheets_to_fetch: dict[str, list[tuple[str, str]]] = {}
        for d in domains:
            domain_sheets = DataIngestion.get_required_sheets_for_domain(d)
            for role, sheet_name in domain_sheets.items():
                sheets_to_fetch.setdefault(sheet_name, []).append((d, role))

        total = len(sheets_to_fetch)
        logger.info(
            f"[STAGE] Pre-fetching {total} Google Sheet tabs for domains {[d.upper() for d in domains]}..."
        )

        manifest: dict[str, Any] = {"timestamp": time.time(), "domains": domains, "sheets": {}}

        for idx, (sheet_name, usages) in enumerate(sheets_to_fetch.items(), start=1):
            staged_path = DataIngestion._get_staged_path(sheet_name)
            logger.info(f"[STAGE] ({idx}/{total}) Downloading '{sheet_name}'...")

            try:
                content = DataIngestion._download_sheet_with_retries(
                    sheet_id, sheet_name, max_retries=max_retries
                )
                staged_path.write_text(content, encoding="utf-8")

                file_size_kb = len(content.encode("utf-8")) / 1024.0
                content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
                manifest["sheets"][sheet_name] = {
                    "path": str(staged_path),
                    "hash": content_hash,
                    "size_kb": round(file_size_kb, 2),
                    "usages": usages,
                }
                staged_files[sheet_name] = str(staged_path)
                logger.info(
                    f"[STAGE] ✓ ({idx}/{total}) Staged '{sheet_name}' ({file_size_kb:.1f} KB)."
                )
            except Exception as e:
                logger.critical(f"[STAGE] ✖ Failed to stage sheet '{sheet_name}': {e}")
                raise e

        for d in domains:
            domain_suffix = "Food" if d == config.DOMAIN_FOOD else "Market"
            map_name = f"Classifier_Basic_Type_Generic_Keywords_Map_{domain_suffix}"
            cat_name = (
                config.FOOD_CATALOG_SHEET
                if d == config.DOMAIN_FOOD
                else config.MARKET_CATALOG_SHEET
            )
            map_path = DataIngestion._get_staged_path(map_name)
            cat_path = DataIngestion._get_staged_path(cat_name)

            if cat_path.exists():
                try:
                    cat_df = pd.read_csv(cat_path, dtype=str)
                    col_map = (
                        config.CATALOG_COL_MAP_FOOD
                        if d == config.DOMAIN_FOOD
                        else config.CATALOG_COL_MAP_MARKET
                    )
                    cat_df = cat_df.rename(
                        columns={
                            k: v
                            for k, v in col_map.items()
                            if k in cat_df.columns and v not in cat_df.columns
                        }
                    )
                    if "basic_type" in cat_df.columns and "generic_keywords" in cat_df.columns:
                        pairs = (
                            cat_df[["basic_type", "generic_keywords"]].dropna().drop_duplicates()
                        )
                        grouped = (
                            pairs.groupby("basic_type")["generic_keywords"]
                            .apply(
                                lambda x: ", ".join(
                                    [k.strip() for k in x.unique() if str(k).strip()]
                                )
                            )
                            .reset_index()
                        )
                        grouped.columns = ["basic_type", "generic_keywords"]
                        grouped.to_csv(map_path, index=False, encoding="utf-8")
                        staged_files[map_name] = str(map_path)
                        logger.info(
                            f"[STAGE] ✓ Built on-the-fly Basic Type -> Generic Keywords map for '{d.upper()}' ({len(grouped)} entries)."
                        )
                except Exception as gen_err:
                    logger.warning(
                        f"[STAGE] Could not generate on-the-fly Basic Type - Generic Keywords map for '{d}': {gen_err}"
                    )

        manifest_path = Path(config.STAGING_DIR) / "staging_manifest.json"
        try:
            manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        except Exception:
            pass

        logger.info(
            f"[STAGE] ✓ All {total} Google Sheets successfully staged locally in {config.STAGING_DIR}."
        )
        return staged_files

    @staticmethod
    def stage_all_from_excel(excel_path: str, domains: list[str] | None = None) -> dict[str, Any]:
        """
        Reads an Excel workbook and exports all tabs into the local staging cache as CSVs.
        """
        if not domains:
            domains = [config.DOMAIN_MARKET, config.DOMAIN_FOOD]

        os.makedirs(config.STAGING_DIR, exist_ok=True)
        staged_files: dict[str, Any] = {}

        sheets = pd.read_excel(excel_path, sheet_name=None)
        logger.info(
            f"[STAGE] Extracting {len(sheets)} sheets from '{excel_path}' into {config.STAGING_DIR}..."
        )

        for name, df in sheets.items():
            staged_path = DataIngestion._get_staged_path(name)
            df.to_csv(staged_path, index=False, encoding="utf-8")
            staged_files[name] = staged_path

            if name == "Market_Cat":
                alt_path = DataIngestion._get_staged_path("Market_Category")
                df.to_csv(alt_path, index=False, encoding="utf-8")
                staged_files["Market_Category"] = alt_path
            elif name == "Market_Category":
                alt_path = DataIngestion._get_staged_path("Market_Cat")
                df.to_csv(alt_path, index=False, encoding="utf-8")
                staged_files["Market_Cat"] = alt_path

        for domain in domains:
            domain_suffix = "Food" if domain == config.DOMAIN_FOOD else "Market"
            map_name = f"Classifier_Basic_Type_Generic_Keywords_Map_{domain_suffix}"
            if map_name not in sheets:
                cat_sheet = (
                    config.FOOD_CATALOG_SHEET
                    if domain == config.DOMAIN_FOOD
                    else config.MARKET_CATALOG_SHEET
                )
                if cat_sheet in sheets:
                    cat_df = sheets[cat_sheet]
                    col_map = (
                        config.CATALOG_COL_MAP_FOOD
                        if domain == config.DOMAIN_FOOD
                        else config.CATALOG_COL_MAP_MARKET
                    )
                    cat_df = cat_df.rename(
                        columns={
                            k: v
                            for k, v in col_map.items()
                            if k in cat_df.columns and v not in cat_df.columns
                        }
                    )
                    if "basic_type" in cat_df.columns and "generic_keywords" in cat_df.columns:
                        pairs = (
                            cat_df[["basic_type", "generic_keywords"]].dropna().drop_duplicates()
                        )
                        grouped = (
                            pairs.groupby("basic_type")["generic_keywords"]
                            .apply(lambda x: ", ".join(x.unique()))
                            .reset_index()
                        )
                        grouped.columns = ["basic_type", "generic_keywords"]
                        map_path = DataIngestion._get_staged_path(map_name)
                        grouped.to_csv(map_path, index=False, encoding="utf-8")
                        staged_files[map_name] = map_path

        logger.info(f"[STAGE] ✓ Staged {len(staged_files)} tabs successfully from '{excel_path}'.")
        return staged_files

    @staticmethod
    def cleanup_staged_sheets() -> None:
        """Cleans up temporary staged Google Sheet CSV files and removes the staging directory."""
        staging_dir = Path(config.STAGING_DIR)
        if not staging_dir.exists():
            return

        try:
            shutil.rmtree(staging_dir, ignore_errors=True)
            logger.info(f"[STAGE] Removed temporary staging folder: {staging_dir}")
        except Exception as e:
            logger.warning(f"[STAGE] Error while cleaning up staging directory: {e}")

    @staticmethod
    def _fetch_sheet_as_csv(
        sheet_id: str,
        sheet_name: str,
        header: int | None = 0,
        dtype: Any = None,
    ) -> pd.DataFrame:
        """Helper to fetch a specific Google Sheet tab as a CSV, reading from staged cache if available."""
        staged_path = DataIngestion._get_staged_path(sheet_name)
        if staged_path.is_file() and staged_path.stat().st_size > 0:
            content_bytes = staged_path.read_bytes()
        else:
            text = DataIngestion._download_sheet_with_retries(sheet_id, sheet_name)
            content_bytes = text.encode("utf-8")

        pl_kwargs: dict[str, Any] = {"ignore_errors": True}
        if header is None:
            pl_kwargs["has_header"] = False

        df = pl.read_csv(content_bytes, **pl_kwargs)
        df = df.select([c for c in df.columns if not c.startswith("Unnamed")])
        pd_df = df.to_pandas()

        if dtype is str:
            pd_df = pd_df.astype(str)
        elif isinstance(dtype, dict):
            for col, d_type in dtype.items():
                if col in pd_df.columns:
                    pd_df[col] = pd_df[col].astype(d_type)
        return pd_df

    @staticmethod
    def load_catalog(
        sheet_id: str = config.GOOGLE_SHEET_ID,
        domain: str = config.DOMAIN_MARKET,
        force_fetch: bool = False,
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Loads catalog and brands data from memory cache or local Feather cache."""
        if (
            not force_fetch
            and domain in DataIngestion._catalog_mem_cache
            and domain in DataIngestion._brands_mem_cache
        ):
            return DataIngestion._catalog_mem_cache[domain], DataIngestion._brands_mem_cache[domain]

        with DataIngestion._load_lock:
            if (
                not force_fetch
                and domain in DataIngestion._catalog_mem_cache
                and domain in DataIngestion._brands_mem_cache
            ):
                return (
                    DataIngestion._catalog_mem_cache[domain],
                    DataIngestion._brands_mem_cache[domain],
                )

            if not force_fetch:
                cache_dir = Path(config.CACHE_DIR)
                cat_feather = cache_dir / f"{domain}_catalog_mmap.feather"
                brands_feather = cache_dir / f"{domain}_brands_mmap.feather"
                if cat_feather.exists() and brands_feather.exists():
                    try:
                        cat_df = pd.read_feather(cat_feather)
                        brands_df = pd.read_feather(brands_feather)
                        if not cat_df.empty and not brands_df.empty:
                            logger.info(
                                f"[LOAD] [{domain.upper()}] Loaded {len(cat_df)} catalog items and {len(brands_df)} brands from local Feather cache."
                            )
                            DataIngestion._catalog_mem_cache[domain] = cat_df
                            DataIngestion._brands_mem_cache[domain] = brands_df
                            return cat_df, brands_df
                    except Exception as fe_err:
                        logger.warning(
                            f"[LOAD] [{domain.upper()}] Failed to read Feather cache: {fe_err}."
                        )

            sheet_name = (
                config.FOOD_CATALOG_SHEET
                if domain == config.DOMAIN_FOOD
                else config.MARKET_CATALOG_SHEET
            )
            brand_sheet = "Food_Flavors" if domain == config.DOMAIN_FOOD else "Market_Brands"
            can_load_sheets = force_fetch or (
                DataIngestion.is_sheet_staged(sheet_name)
                and DataIngestion.is_sheet_staged(brand_sheet)
            )

            if not can_load_sheets:
                raise RuntimeError(
                    f"[LOAD] No catalog data found in memory or Feather cache for domain '{domain}'. "
                    f"Please run 'python -m scripts.sync' to initialize the catalog."
                )

            return DataIngestion.load_catalog_from_sheets(sheet_id, domain)

    @staticmethod
    def load_catalog_from_sheets(
        sheet_id: str, domain: str = config.DOMAIN_MARKET
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Downloads or loads staged sheets, parses into standardized DataFrames, and writes Feather caches."""
        os.makedirs(config.CACHE_DIR, exist_ok=True)
        sheet_name = (
            config.FOOD_CATALOG_SHEET
            if domain == config.DOMAIN_FOOD
            else config.MARKET_CATALOG_SHEET
        )
        brand_sheet = "Food_Flavors" if domain == config.DOMAIN_FOOD else "Market_Brands"

        cat_staged = DataIngestion._get_staged_path(sheet_name)
        brand_staged = DataIngestion._get_staged_path(brand_sheet)

        if cat_staged.is_file() and cat_staged.stat().st_size > 0:
            catalog_text = cat_staged.read_text(encoding="utf-8")
        else:
            catalog_text = DataIngestion._download_sheet_with_retries(sheet_id, sheet_name)

        if brand_staged.is_file() and brand_staged.stat().st_size > 0:
            brands_text = brand_staged.read_text(encoding="utf-8")
        else:
            brands_text = DataIngestion._download_sheet_with_retries(sheet_id, brand_sheet)

        catalog_pl = pl.read_csv(catalog_text.encode("utf-8"), ignore_errors=True)
        catalog_pl = catalog_pl.select(
            [
                c
                for c in catalog_pl.columns
                if c.strip() and not c.startswith("Unnamed") and not c.startswith("_duplicated_")
            ]
        )
        col_map = (
            config.CATALOG_COL_MAP_FOOD
            if domain == config.DOMAIN_FOOD
            else config.CATALOG_COL_MAP_MARKET
        )
        catalog_pl = catalog_pl.rename(
            {
                k: v
                for k, v in col_map.items()
                if k in catalog_pl.columns and v not in catalog_pl.columns
            }
        )
        drop_cols = [
            c
            for c in ("Merchant", "merchant", "entities", "entities_json")
            if c in catalog_pl.columns
        ]
        if drop_cols:
            catalog_pl = catalog_pl.drop(drop_cols)

        if "name" in catalog_pl.columns:
            catalog_pl = catalog_pl.filter(
                (pl.col("name").is_not_null())
                & (pl.col("name").str.strip_chars() != "")
                & (pl.col("name").str.to_lowercase() != "nan")
                & (pl.col("name").str.to_lowercase() != "none")
            )

        brands_pl = pl.read_csv(brands_text.encode("utf-8"), ignore_errors=True)
        brands_pl = brands_pl.select([c for c in brands_pl.columns if not c.startswith("Unnamed")])
        brands_pl = brands_pl.rename(
            {
                k: v
                for k, v in config.BRANDS_COL_MAP.items()
                if k in brands_pl.columns and v not in brands_pl.columns
            }
        )

        if "name" in brands_pl.columns:
            brands_pl = brands_pl.filter(
                (pl.col("name").is_not_null())
                & (pl.col("name").str.strip_chars() != "")
                & (pl.col("name").str.to_lowercase() != "nan")
                & (pl.col("name").str.to_lowercase() != "none")
            )

        cat_df = catalog_pl.to_pandas()
        brands_df = brands_pl.to_pandas()

        for col in (
            "description",
            "seller_category",
            "brand",
            "flavor",
            "category",
            "region",
            "basic_type",
            "generic_keywords",
        ):
            if col not in cat_df.columns:
                cat_df[col] = ""

        slugs = cat_df["name"].fillna("").astype(str).map(slugify_uid_base)
        occ_counts = slugs.groupby(slugs).cumcount() + 1
        cat_df["db_uid"] = slugs + "#occ_" + occ_counts.astype(str)

        clean_texts = []
        clean_no_weights = []
        weights = []
        token_counts = []
        hashes = []
        for row in cat_df.to_dict(orient="records"):
            name_val = str(row.get("name", "") or "")
            ct = normalize_sku_text(standardize_sku_units(name_val))
            clean_texts.append(ct)
            clean_no_weights.append(strip_weight_tokens(ct))
            weights.append(extract_weight_feature(ct))
            token_counts.append(len(ct.split()))
            hashes.append(calculate_row_hash(row, domain=domain))

        cat_df["clean_text"] = clean_texts
        cat_df["clean_no_weights"] = clean_no_weights
        cat_df["weight_val"] = weights
        cat_df["token_count"] = token_counts
        cat_df["row_hash"] = hashes
        cat_df["price"] = (
            cat_df["price"].apply(clean_price_value) if "price" in cat_df.columns else None
        )

        def _parse_bool_flag(val) -> bool:
            if val is None or pd.isna(val):
                return False
            if isinstance(val, bool):
                return val
            if isinstance(val, (int, float)):
                return bool(val)
            return str(val).strip().lower() in ("true", "1", "1.0", "yes", "y")

        for col in ["is_weak", "is_meat", "is_vegetable", "is_seafood"]:
            if col in brands_df.columns and not pd.api.types.is_bool_dtype(brands_df[col]):
                brands_df[col] = brands_df[col].map(_parse_bool_flag).astype(bool)

        DataIngestion._catalog_mem_cache[domain] = cat_df
        DataIngestion._brands_mem_cache[domain] = brands_df

        try:
            import pyarrow.feather as feather

            cache_dir = Path(config.CACHE_DIR)
            cat_cache_path = cache_dir / f"{domain}_catalog_mmap.feather"
            brands_cache_path = cache_dir / f"{domain}_brands_mmap.feather"

            cat_df_feather = cat_df.copy()
            if "weight_val" in cat_df_feather.columns:
                cat_df_feather["weight_val"] = cat_df_feather["weight_val"].astype(str)

            feather.write_feather(
                cat_df_feather.reset_index(drop=True), cat_cache_path, compression="lz4"
            )
            feather.write_feather(
                brands_df.reset_index(drop=True), brands_cache_path, compression="lz4"
            )
            logger.info(f"[LOAD] Cached Feather files successfully for '{domain}' domain.")
        except Exception as fe_err:
            logger.warning(f"[LOAD] Could not write Feather files: {fe_err}")

        return cat_df, brands_df

    @staticmethod
    def load_classifier_dictionaries(
        sheet_id: str = config.GOOGLE_SHEET_ID,
        domain: str = config.DOMAIN_MARKET,
        force_fetch: bool = False,
    ) -> dict[str, list[str]]:
        """Loads tag dictionaries from local JSON cache or staged sheets."""
        dicts_cache = Path(config.CACHE_DIR) / f"{domain}_classifier_dicts.json"
        if not force_fetch and dicts_cache.exists():
            try:
                with dicts_cache.open(encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"[LOAD] Failed to read JSON dict cache: {e}")

        third_tag_key = config.get_third_tag_col(domain)
        third_tag_sheet = "Region" if domain == config.DOMAIN_FOOD else "Category"
        domain_suffix = "Food" if domain == config.DOMAIN_FOOD else "Market"
        sheets_to_load = {
            "generic_keywords": f"{domain_suffix}_GK",
            "basic_type": f"{domain_suffix}_BT",
            third_tag_key: f"{domain_suffix}_{third_tag_sheet}",
        }

        can_load = force_fetch or all(
            DataIngestion.is_sheet_staged(s) for s in sheets_to_load.values()
        )
        if not can_load:
            raise RuntimeError(
                f"[LOAD] No classifier dictionaries found in local cache for domain '{domain}'. "
                f"Please run 'python -m scripts.sync' to initialize dictionaries."
            )

        logger.info(
            f"[LOAD] Loading classifier dictionaries from staged sheets / Google Sheets ({domain})..."
        )
        dicts = {}
        for key, sheet_name in sheets_to_load.items():
            df = DataIngestion._fetch_sheet_as_csv(sheet_id, sheet_name, header=None, dtype=str)
            keywords = df.iloc[:, 0].dropna().str.strip().tolist()
            dicts[key] = [k for k in keywords if k]

        os.makedirs(config.CACHE_DIR, exist_ok=True)
        try:
            with dicts_cache.open("w", encoding="utf-8") as f:
                json.dump(dicts, f, indent=2)
        except Exception as e:
            logger.warning(f"[LOAD] Failed to save JSON dict cache: {e}")

        return dicts

    @staticmethod
    def build_basic_type_generic_keywords_map_from_catalog(
        domain: str = config.DOMAIN_MARKET,
        cat_df: pd.DataFrame | None = None,
    ) -> dict[str, list[str]]:
        """Builds the basic_type->generic_keywords map on the fly from catalog DataFrame purely in-memory."""
        from collections import defaultdict

        if cat_df is None or cat_df.empty:
            cat_df, _ = DataIngestion.load_catalog(config.GOOGLE_SHEET_ID, domain=domain)

        grouped = defaultdict(set)
        if "basic_type" in cat_df.columns and "generic_keywords" in cat_df.columns:
            basic_type_list = cat_df["basic_type"].tolist()
            generic_keywords_list = cat_df["generic_keywords"].tolist()
            for raw_basic_type, raw_generic_keywords in zip(
                basic_type_list, generic_keywords_list
            ):
                basic_type_clean = str(raw_basic_type or "").strip()
                generic_keywords_str = str(raw_generic_keywords or "").strip()
                if (
                    not basic_type_clean
                    or not generic_keywords_str
                    or basic_type_clean.lower() in ("nan", "none")
                    or generic_keywords_str.lower() in ("nan", "none")
                ):
                    continue
                for kw in generic_keywords_str.split(","):
                    kw_clean = kw.strip()
                    if kw_clean and kw_clean.lower() != "nan":
                        grouped[basic_type_clean].add(kw_clean)

        return {basic_type: sorted(kws) for basic_type, kws in grouped.items()}

    @staticmethod
    def load_basic_type_generic_keywords_map_from_sheets(
        sheet_id: str | None = None,
        domain: str = config.DOMAIN_MARKET,
        force_fetch: bool = False,
        cat_df: pd.DataFrame | None = None,
    ) -> dict[str, list[str]]:
        """Loads or builds basic_type-generic_keywords map in memory."""
        cache_path = Path(config.CACHE_DIR) / f"{domain}_basic_type_generic_keywords_cache.pkl"
        if not force_fetch and cache_path.exists():
            try:
                import joblib

                cache_data = joblib.load(cache_path)
                if isinstance(cache_data, dict) and "basic_type_generic_keywords_map" in cache_data:
                    return cache_data["basic_type_generic_keywords_map"]
                if isinstance(cache_data, dict):
                    return cache_data
            except Exception as e:
                logger.warning(
                    f"[LOAD] Failed to read basic_type-generic_keywords pickle cache: {e}"
                )

        return DataIngestion.build_basic_type_generic_keywords_map_from_catalog(
            domain=domain, cat_df=cat_df
        )
