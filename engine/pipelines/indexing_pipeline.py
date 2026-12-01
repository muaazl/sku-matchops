import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import joblib
import pandas as pd

from engine.core import config
from engine.preprocessing.text_normalizer import (
    clean_prompt_value,
    normalize_sku_text,
    prepare_ner_text,
    slugify_uid_base,
)
from engine.preprocessing.weight_preprocessor import (
    calculate_dataframe_hash,
    calculate_row_hash,
    is_missing_scalar,
    populate_basic_nlp_features,
)

logger = logging.getLogger("matchops.cache")


class CacheManager:
    """Manages local metadata caching and incremental updates for the vector database."""

    def __init__(self, ner_engine, embed_engine):
        self.ner = ner_engine
        self.embedder = embed_engine
        from engine.vector_store.vector_store import VectorStore

        self.vector_store = VectorStore()

    def manage_catalog_cache(
        self,
        raw_catalog: pd.DataFrame,
        brands_df: pd.DataFrame,
        domain: str = config.DOMAIN_MARKET,
        check_for_updates: bool = False,
        force_sync: bool = False,
    ) -> tuple[pd.DataFrame, Any]:
        """Performs incremental updates to the vector store based on row-level changes."""
        cache_dir = Path(config.CACHE_DIR)
        cache_dir.mkdir(parents=True, exist_ok=True)

        hash_file = cache_dir / f"{domain}_row_hashes.json"
        processed_df_path = cache_dir / f"{domain}_catalog_metadata.pkl"

        old_hashes = {}
        if hash_file.exists():
            try:
                with hash_file.open(encoding="utf-8") as f:
                    old_hashes = json.load(f)
            except Exception:
                pass

        processed_catalog = raw_catalog.copy()
        bf_col = "brand" if domain == config.DOMAIN_MARKET else "flavor"

        if "db_uid" not in processed_catalog.columns or processed_catalog["db_uid"].isna().any():
            slug_series = (
                processed_catalog["name"].fillna("").astype(str).map(slugify_uid_base)
                if "name" in processed_catalog.columns
                else pd.Series(["item"] * len(processed_catalog), index=processed_catalog.index)
            )
            occ = slug_series.groupby(slug_series).cumcount() + 1
            processed_catalog["db_uid"] = slug_series + "#occ_" + occ.astype(str)

        computed_cols = ["clean_text", "weight_val", "token_count", "clean_no_weights"]
        for col in computed_cols:
            processed_catalog[col] = None

        bf_resolved_from_cache = pd.Series(False, index=processed_catalog.index)
        if not processed_df_path.exists():
            if not check_for_updates and not force_sync:
                raise RuntimeError(
                    f"[CATALOG SYNC ERROR] Catalog metadata cache for domain '{domain.upper()}' was not found at '{processed_df_path}'. "
                    f"Please run 'python -m scripts.sync --cache sync' to rebuild disk caches (or 'python -m scripts.sync' for a full sync), then start the server."
                )
        else:
            try:
                cached_df = joblib.load(processed_df_path)
                if "db_uid" in cached_df.columns:
                    cached_indexed = cached_df.drop_duplicates(subset=["db_uid"]).set_index(
                        "db_uid"
                    )
                    for col in computed_cols:
                        if col in cached_indexed.columns:
                            processed_catalog[col] = processed_catalog["db_uid"].map(
                                cached_indexed[col]
                            )
                    if bf_col in cached_indexed.columns:
                        mapped_bf = processed_catalog["db_uid"].map(cached_indexed[bf_col])
                        has_cached_bf = mapped_bf.notna()
                        processed_catalog.loc[has_cached_bf, bf_col] = mapped_bf[has_cached_bf]
                        bf_resolved_from_cache = has_cached_bf
                elif len(cached_df) == len(processed_catalog):
                    for col in computed_cols:
                        if col in cached_df.columns:
                            processed_catalog[col] = cached_df[col].values
                    if bf_col in cached_df.columns:
                        processed_catalog[bf_col] = cached_df[bf_col].values
                        bf_resolved_from_cache = pd.Series(True, index=processed_catalog.index)
            except Exception as e:
                logger.warning(f"[CACHE] [{domain.upper()}] Could not load cached metadata: {e}")

        if bf_col not in processed_catalog.columns:
            processed_catalog[bf_col] = ""

        collection_name = self.vector_store.resolve_catalog_collection_name(domain)
        collection_missing_or_empty = False
        cnt = 0
        try:
            if not self.vector_store.check_collection_exists(collection_name):
                collection_missing_or_empty = True
            else:
                cnt = self.vector_store.count_collection_points(collection_name)
                if (cnt == 0 or cnt < len(raw_catalog)) and len(raw_catalog) > 0:
                    collection_missing_or_empty = True
        except Exception as e:
            logger.warning(
                f"[CACHE] [{domain.upper()}] Could not verify Qdrant collection '{collection_name}': {e}"
            )
            collection_missing_or_empty = True

        if collection_missing_or_empty:
            logger.info(
                f"[CACHE] [{domain.upper()}] Qdrant collection '{collection_name}' has {cnt} items (expected {len(raw_catalog)}). Vectorizing and syncing catalog..."
            )
            force_sync = True
        else:
            logger.info(
                f"[CACHE] [{domain.upper()}] Checking for catalog updates (Qdrant points: {cnt}/{len(raw_catalog)})..."
            )

        if (
            not force_sync
            and not collection_missing_or_empty
            and not check_for_updates
            and "clean_text" in processed_catalog.columns
            and not processed_catalog["clean_text"].isna().any()
            and bf_resolved_from_cache.all()
            and "clean_no_weights" in processed_catalog.columns
            and not processed_catalog["clean_no_weights"].isna().any()
        ):
            logger.info(
                f"[CACHE] [{domain.upper()}] Loaded metadata from local cache and verified Qdrant collection '{collection_name}' ({cnt} points)."
            )
            return processed_catalog, self.vector_store

        changed_indices = []
        new_hashes = {}
        row_hashes: list[str] = []
        clean_col = processed_catalog["clean_text"].tolist()
        uid_col = processed_catalog["db_uid"].tolist()
        records = processed_catalog.to_dict(orient="records")
        for idx, row in enumerate(records):
            uid = str(uid_col[idx])
            row_hash = calculate_row_hash(row, domain=domain)
            row_hashes.append(row_hash)
            new_hashes[uid] = row_hash
            missing_meta = is_missing_scalar(clean_col[idx]) or not bool(
                bf_resolved_from_cache.iloc[idx]
            )
            if (
                force_sync
                or collection_missing_or_empty
                or uid not in old_hashes
                or old_hashes[uid] != row_hash
                or missing_meta
            ):
                changed_indices.append(idx)

        if not changed_indices:
            logger.info(f"[CACHE] [{domain.upper()}] No changes detected. Database is up to date.")
            return processed_catalog, self.vector_store

        logger.info(
            f"[CACHE] [{domain.upper()}] Detected {len(changed_indices)} changed/new/unindexed rows. Syncing..."
        )
        changed_df = processed_catalog.loc[changed_indices].copy()
        changed_df["row_hash"] = [row_hashes[i] for i in changed_indices]

        missing_clean_changed = (
            changed_df["clean_text"].isna()
            | (changed_df["clean_text"].astype(str) == "None")
            | (changed_df["clean_text"].astype(str).str.strip() == "")
            | changed_df["clean_no_weights"].isna()
            | (changed_df["clean_no_weights"].astype(str) == "None")
            | changed_df["token_count"].isna()
        )
        if missing_clean_changed.any():
            logger.info("[CACHE]      - Normalizing Text, Weights & Auxiliary Features...")
            sub_features = populate_basic_nlp_features(changed_df.loc[missing_clean_changed].copy())
            for col in ("clean_text", "weight_val", "token_count", "clean_no_weights"):
                changed_df.loc[missing_clean_changed, col] = sub_features[col]

        # Backfill blank sheet brand/flavor directly into `brand` or `flavor` via GLiNER
        target_label = self.ner.target_label
        bf_values: list[str] = []
        miss_ner_positions: list[int] = []
        raw_bf_vals = (
            changed_df[bf_col].tolist() if bf_col in changed_df.columns else [""] * len(changed_df)
        )
        for pos, raw_val in enumerate(raw_bf_vals):
            cleaned_bf = clean_prompt_value(raw_val)
            if cleaned_bf:
                norm_tokens = sorted(
                    {t.strip().lower() for t in cleaned_bf.split(",") if t.strip()}
                )
                bf_values.append(", ".join(norm_tokens))
            else:
                bf_values.append("")
                miss_ner_positions.append(pos)

        if miss_ner_positions:
            logger.info(
                f"[CACHE]      - Backfilling blank catalog '{bf_col}' via GLiNER ({len(miss_ner_positions)} rows)..."
            )
            raw_names = (
                changed_df["name"].tolist()
                if "name" in changed_df.columns
                else [""] * len(changed_df)
            )
            texts_for_ner = [prepare_ner_text(str(raw_names[i])) for i in miss_ner_positions]
            ner_results = self.ner.batch_extract_entities(
                texts_for_ner, batch_size=config.ONNX_BATCH_SIZE
            )
            for pos, ner_ent in zip(miss_ner_positions, ner_results):
                extracted = sorted(
                    {
                        str(x).strip().lower()
                        for x in (ner_ent or {}).get(target_label, set())
                        if str(x).strip()
                    }
                )
                bf_values[pos] = ", ".join(extracted)

        changed_df[bf_col] = pd.Series(bf_values, index=changed_df.index, dtype=object)

        for col in [*computed_cols, bf_col]:
            processed_catalog.loc[changed_indices, col] = changed_df[col]

        has_sparse = bool(self.embedder and getattr(self.embedder, "has_learned_sparse", False))
        vec_desc = "Dense + BM25 + Sparse" if has_sparse else "Dense + BM25"
        logger.info(
            f"[CACHE]      - Vectorizing Data ({len(changed_df)} items with {config.EMBEDDING_MODEL} {vec_desc})..."
        )
        catalog_names = changed_df["clean_text"].tolist()
        catalog_descs = (
            [
                normalize_sku_text(str(d))
                if str(d).strip().lower() not in ("nan", "none", "<na>")
                else ""
                for d in changed_df["description"].tolist()
            ]
            if "description" in changed_df.columns
            else [""] * len(changed_df)
        )
        catalog_cats = (
            [
                normalize_sku_text(str(c))
                if str(c).strip().lower() not in ("nan", "none", "<na>")
                else ""
                for c in changed_df["seller_category"].tolist()
            ]
            if "seller_category" in changed_df.columns
            else [""] * len(changed_df)
        )
        encoded = self.embedder.embed_weighted_sku(
            catalog_names, catalog_descs, catalog_cats, weights=config.MATCHER_WEIGHTS
        )
        dense_embeddings = encoded["dense"]
        bm25_weights = encoded.get("bm25")
        sparse_weights = encoded.get("sparse")

        logger.info(
            f"[CACHE]      - Upserting {len(changed_df)} items to Qdrant collection '{collection_name}'..."
        )
        self.vector_store.upsert_catalog_points(
            changed_df,
            dense_embeddings,
            sparse_weights=sparse_weights,
            bm25_weights=bm25_weights,
            domain=domain,
        )
        logger.info(
            f"[CACHE] [{domain.upper()}] ✓ Successfully synced {len(changed_df)} catalog items to Qdrant."
        )

        logger.info(
            f"[CACHE] [{domain.upper()}] Saving processed catalog metadata ({len(processed_catalog)} rows) to '{processed_df_path}'."
        )
        joblib.dump(processed_catalog, processed_df_path)

        with hash_file.open("w", encoding="utf-8") as f:
            json.dump(new_hashes, f)

        logger.info(f"[CACHE] [{domain.upper()}] Sync complete.")
        return processed_catalog, self.vector_store

    def get_or_build_basic_type_generic_keywords_cache(
        self, cat_df: pd.DataFrame, domain: str, build_fn: Callable
    ) -> dict:
        """
        Returns cached classifier data (`basic_type` - `generic_keywords` maps) or builds them if catalog changed.
        """
        cache_dir = Path(config.CACHE_DIR)
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_path = cache_dir / f"{domain}_basic_type_generic_keywords_cache.pkl"
        hash_path = cache_dir / f"{domain}_basic_type_generic_keywords_hash.txt"

        current_hash = calculate_dataframe_hash(cat_df, domain=domain)

        if cache_path.exists() and hash_path.exists():
            try:
                stored_hash = hash_path.read_text(encoding="utf-8").strip()
                if stored_hash == current_hash:
                    cached = joblib.load(cache_path)
                    logger.info(
                        f"[CACHE] [{domain.upper()}] ✓ Classifier basic_type-generic_keywords map loaded from cache."
                    )
                    return cached
            except Exception:
                pass

        logger.info(
            f"[CACHE] [{domain.upper()}] Building basic_type-generic_keywords map from catalog..."
        )
        build_result = build_fn(cat_df)

        if len(build_result) == 3:
            basic_type_generic_keywords_map, umbrella, third_tag_map = build_result
            payload = {
                "basic_type_generic_keywords_map": basic_type_generic_keywords_map,
                "umbrella": umbrella,
                "third_tag_map": third_tag_map,
            }
        else:
            basic_type_generic_keywords_map, umbrella = build_result
            payload = {
                "basic_type_generic_keywords_map": basic_type_generic_keywords_map,
                "umbrella": umbrella,
            }

        joblib.dump(payload, cache_path)
        hash_path.write_text(current_hash or "", encoding="utf-8")

        return payload
