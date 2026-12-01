import enum
import logging
import math
import threading
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from engine.core import config
from engine.inference.centroid_model import CentroidPrototypeModel
from engine.inference.embedding_model import EmbeddingModel
from engine.inference.reranker_model import RerankerModel
from engine.preprocessing.text_normalizer import slugify_uid_base

logger = logging.getLogger("matchops.cold_start_router")


class ClassLifecycleTier(enum.IntEnum):
    """Lifecycle tier of a Basic Type category based on historical manual examples N_c."""

    TIER_1_ZERO_SHOT = 1  # N_c == 0 (Pure Zero-Shot Cross-Encoder)
    TIER_2_FEW_SHOT = 2  # 1 <= N_c < 15 (Cosine-Weighted k-NN + ML-kNN)
    TIER_3_WARM_CENTROID = 3  # N_c >= 15 (Dense Prototypes / Matrix Multiplication)


class TaxonomyLifecycleRegistry:
    """
    Thread-safe in-memory registry of class lifecycle states (N_c) and precomputed prototypes.
    Eliminates per-inference Qdrant count latency by maintaining taxonomy counts in memory.
    """

    @property
    def cache_dir(self) -> Path:
        return getattr(self, "_cache_dir", Path(config.CACHE_DIR))

    @cache_dir.setter
    def cache_dir(self, value) -> None:
        self._cache_dir = Path(value or config.CACHE_DIR)

    def __init__(
        self,
        domain: str = config.DOMAIN_MARKET,
        cache_dir: Path | str | None = None,
        few_shot_threshold: int = config.LIFECYCLE_FEW_SHOT_THRESHOLD,
    ):
        self.domain = domain
        self.cache_dir = Path(cache_dir or config.CACHE_DIR)
        self.few_shot_threshold = few_shot_threshold
        self._lock = threading.RLock()

        self.class_counts: dict[str, int] = {}
        self.class_tiers: dict[str, ClassLifecycleTier] = {}
        self.class_descriptions: dict[str, str] = {}

        self.zero_shot_classes: list[str] = []
        self.few_shot_classes: list[str] = []
        self.warm_classes: list[str] = []

        self.warm_centroids: np.ndarray = np.empty((0, config.EMBEDDING_DIM), dtype=np.float32)
        self.warm_index_to_class: list[str] = []
        self.class_to_warm_index: dict[str, int] = {}

        self.zero_shot_embeddings: np.ndarray = np.empty(
            (0, config.EMBEDDING_DIM), dtype=np.float32
        )
        self.zero_shot_index_to_class: list[str] = []

    def get_tier(self, class_name: str) -> ClassLifecycleTier:
        with self._lock:
            return self.class_tiers.get(class_name, ClassLifecycleTier.TIER_1_ZERO_SHOT)

    def get_count(self, class_name: str) -> int:
        with self._lock:
            return self.class_counts.get(class_name, 0)

    def register_tag(
        self,
        tag: str,
        description: str = "",
        sample_count: int = 0,
        embed_engine: EmbeddingModel | None = None,
    ) -> None:
        """
        Dynamically registers a new Basic Type tag into the lifecycle registry.
        Guaranteed thread-safe and updates tier partitioning without runtime Qdrant queries.
        """
        clean_tag = tag.strip()
        if not clean_tag:
            return

        with self._lock:
            self.class_counts[clean_tag] = sample_count
            if description:
                self.class_descriptions[clean_tag] = description
            elif clean_tag not in self.class_descriptions:
                self.class_descriptions[clean_tag] = clean_tag

            self._partition_classes()

            if (
                self.class_tiers[clean_tag] == ClassLifecycleTier.TIER_1_ZERO_SHOT
                and embed_engine is not None
            ):
                self._update_single_zero_shot_embedding(clean_tag, embed_engine)

    def _partition_classes(self) -> None:
        """Re-partitions all registered classes into zero-shot, few-shot, and warm tiers."""
        self.zero_shot_classes = []
        self.few_shot_classes = []
        self.warm_classes = []

        for c, count in self.class_counts.items():
            if count == 0:
                self.class_tiers[c] = ClassLifecycleTier.TIER_1_ZERO_SHOT
                self.zero_shot_classes.append(c)
            elif 1 <= count < self.few_shot_threshold:
                self.class_tiers[c] = ClassLifecycleTier.TIER_2_FEW_SHOT
                self.few_shot_classes.append(c)
            else:
                self.class_tiers[c] = ClassLifecycleTier.TIER_3_WARM_CENTROID
                self.warm_classes.append(c)

        self.zero_shot_classes.sort()
        self.few_shot_classes.sort()
        self.warm_classes.sort()

    def _update_single_zero_shot_embedding(self, tag: str, embed_engine: EmbeddingModel) -> None:
        """Appends or updates the bi-encoder embedding for a single zero-shot class."""
        desc_text = self.class_descriptions.get(tag, tag)
        formatted_prompt = (
            f"Basic Type: {tag} - {desc_text}"
            if desc_text and desc_text != tag
            else f"Basic Type: {tag}"
        )
        res = embed_engine.encode([formatted_prompt])
        vec = res["dense"][0].astype(np.float32)

        if tag in self.zero_shot_index_to_class:
            idx = self.zero_shot_index_to_class.index(tag)
            self.zero_shot_embeddings[idx] = vec
        else:
            self.zero_shot_index_to_class.append(tag)
            if self.zero_shot_embeddings.shape[0] == 0:
                self.zero_shot_embeddings = vec.reshape(1, -1)
            else:
                self.zero_shot_embeddings = np.vstack([self.zero_shot_embeddings, vec])

    def sync_from_catalog(
        self,
        registered_basic_types: list[str],
        descriptions: dict[str, str],
        cat_df: pd.DataFrame | None = None,
        embed_engine: EmbeddingModel | None = None,
        force_rebuild: bool = False,
    ) -> None:
        """
        Initializes the taxonomy lifecycle registry from catalog counts and precomputed prototypes.
        """
        with self._lock:
            for basic_type in registered_basic_types:
                clean_basic_type = basic_type.strip()
                if clean_basic_type:
                    self.class_descriptions[clean_basic_type] = descriptions.get(
                        clean_basic_type, clean_basic_type
                    )

            counts: dict[str, int] = {}
            if cat_df is not None and not cat_df.empty:
                if "basic_type" in cat_df.columns:
                    vc = cat_df["basic_type"].astype(str).str.strip().value_counts()
                    counts = {str(k): int(v) for k, v in vc.items() if str(k).strip()}
            else:
                feather_path = self.cache_dir / f"{self.domain}_catalog_mmap.feather"
                if feather_path.exists():
                    try:
                        f_df = pd.read_feather(feather_path)
                        if "basic_type" in f_df.columns:
                            vc = f_df["basic_type"].astype(str).str.strip().value_counts()
                            counts = {str(k): int(v) for k, v in vc.items() if str(k).strip()}
                    except Exception as fe_err:
                        logger.warning(f"[{self.domain}] Could not read feather cache: {fe_err}")

            self.class_counts = {
                basic_type: counts.get(basic_type, 0)
                for basic_type in self.class_descriptions.keys()
            }
            for basic_type, cnt in counts.items():
                if basic_type not in self.class_counts:
                    self.class_counts[basic_type] = cnt
                    if basic_type not in self.class_descriptions:
                        self.class_descriptions[basic_type] = basic_type

            self._partition_classes()
            logger.info(
                f"[TAXONOMY] [{self.domain.upper()}] Partitioned {len(self.class_counts)} classes: "
                f"{len(self.zero_shot_classes)} Zero-Shot (N_c=0) | "
                f"{len(self.few_shot_classes)} Few-Shot (1<=N_c<15) | "
                f"{len(self.warm_classes)} Warm Centroids (N_c>=15)"
            )

            self._build_or_load_centroids(cat_df, embed_engine, force_rebuild)

    def _build_or_load_centroids(
        self,
        cat_df: pd.DataFrame | None,
        embed_engine: EmbeddingModel | None,
        force_rebuild: bool,
    ) -> None:
        """Precomputes or loads L2-normalized centroid vectors for all warm classes (N_c >= 15)."""
        cache_path = self.cache_dir / f"{self.domain}_warm_centroids.pkl"
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        if not force_rebuild and cache_path.exists():
            try:
                cached = joblib.load(cache_path)
                cached_classes = cached.get("classes", [])
                cached_emb = cached.get("embedding_model") if isinstance(cached, dict) else None
                has_model_marker = (self.cache_dir / "qdrant_embedding_models.json").exists() or (
                    self.cache_dir / "active_embedding_model.txt"
                ).exists()
                model_ok = cached_emb == config.EMBEDDING_MODEL or (
                    cached_emb is None and not has_model_marker
                )
                if model_ok and set(cached.get("warm_classes", cached_classes)) == set(
                    self.warm_classes
                ):
                    self.warm_centroids = cached["centroids"]
                    self.warm_index_to_class = cached_classes
                    self.class_to_warm_index = {
                        c: i for i, c in enumerate(self.warm_index_to_class)
                    }
                    logger.info(
                        f"[CENTROIDS] Loaded {len(self.warm_index_to_class)} warm centroids from cache ({self.domain})."
                    )
                    return
            except Exception as e:
                logger.warning(
                    f"[CENTROIDS] Cache read failed for {self.domain} ({e}); recomputing."
                )

        if cat_df is None or cat_df.empty:
            logger.debug(
                f"[CENTROIDS] No cat_df available for {self.domain} centroid precomputation."
            )
            return

        if "basic_type" not in cat_df.columns or not self.warm_classes:
            return

        df_clean = cat_df.dropna(subset=["basic_type"]).copy()
        df_clean["basic_type"] = df_clean["basic_type"].astype(str).str.strip()

        names = (
            df_clean["name"].astype("string").fillna("").str.strip().tolist()
            if "name" in df_clean.columns
            else [""] * len(df_clean)
        )
        descs = (
            df_clean["description"].astype("string").fillna("").str.strip().tolist()
            if "description" in df_clean.columns
            else [""] * len(df_clean)
        )
        col_cat = config.resolve_input_category_col(df_clean.columns)
        cats = (
            df_clean[col_cat].astype("string").fillna("").str.strip().tolist()
            if col_cat
            else [""] * len(df_clean)
        )

        centroids_list = []
        valid_warm_classes = []

        weighted_cache_path = self.cache_dir / f"{self.domain}_weighted_skus_cache.pkl"
        if weighted_cache_path.exists():
            try:
                sku_cache = joblib.load(weighted_cache_path)
                keys = [
                    f"{str(n).strip()}||{str(d).strip()}||{str(c).strip()}"
                    for n, d, c in zip(names, descs, cats)
                ]
                labels = df_clean["basic_type"].values

                for c in self.warm_classes:
                    cls_indices = np.nonzero(labels == c)[0]
                    cls_vecs = [
                        sku_cache[keys[idx]] for idx in cls_indices if keys[idx] in sku_cache
                    ]
                    if not cls_vecs:
                        continue
                    class_matrix = np.vstack(cls_vecs)
                    raw_centroid = np.mean(class_matrix, axis=0)
                    norm = np.linalg.norm(raw_centroid)
                    normed_centroid = (raw_centroid / norm) if norm > 0 else raw_centroid
                    centroids_list.append(normed_centroid)
                    valid_warm_classes.append(c)

                logger.info(
                    f"[CENTROIDS] Precomputed {len(valid_warm_classes)} centroids from cached SKU embeddings ({self.domain})."
                )
            except Exception as cache_err:
                logger.warning(
                    f"[CENTROIDS] Error reading weighted_skus_cache ({cache_err}); skipping."
                )

        if centroids_list:
            self.warm_centroids = np.vstack(centroids_list).astype(np.float32)
            self.warm_index_to_class = valid_warm_classes
            self.class_to_warm_index = {c: i for i, c in enumerate(self.warm_index_to_class)}

            joblib.dump(
                {
                    "embedding_model": config.EMBEDDING_MODEL,
                    "classes": self.warm_index_to_class,
                    "centroids": self.warm_centroids,
                    "warm_classes": list(self.warm_classes),
                },
                cache_path,
            )
            logger.info(f"[CENTROIDS] Successfully cached {len(self.warm_centroids)} prototypes.")

    def ensure_zero_shot_embeddings(self, embed_engine: EmbeddingModel) -> None:
        """Lazily precomputes bi-encoder embeddings for zero-shot class descriptions when queried."""
        with self._lock:
            if not self.zero_shot_classes:
                self.zero_shot_embeddings = np.empty((0, config.EMBEDDING_DIM), dtype=np.float32)
                self.zero_shot_index_to_class = []
                return

            if self.zero_shot_embeddings.shape[0] == len(self.zero_shot_classes):
                return

            prompts = []
            for c in self.zero_shot_classes:
                desc = self.class_descriptions.get(c, "")
                prompt = f"Basic Type: {c} - {desc}" if desc and desc != c else f"Basic Type: {c}"
                prompts.append(prompt)

            res = embed_engine.encode(prompts)
            self.zero_shot_embeddings = res["dense"].astype(np.float32)
            self.zero_shot_index_to_class = list(self.zero_shot_classes)


class Tier1ZeroShotClassifier:
    """
    Tier 1: Pure Zero-Shot (N_c = 0 examples in Qdrant).
    Method: Reranker Text Classification (configured RERANKER_MODEL).
    """

    @property
    def cache_dir(self) -> Path:
        return getattr(self, "_cache_dir", Path(config.CACHE_DIR))

    @cache_dir.setter
    def cache_dir(self, value) -> None:
        self._cache_dir = Path(value or config.CACHE_DIR)

    def __init__(
        self,
        embed_engine: EmbeddingModel,
        registry: TaxonomyLifecycleRegistry,
        confidence_threshold: float = config.REVIEW_THRESHOLD,
        max_candidate_cross_eval: int = config.ZERO_SHOT_MAX_CANDIDATES,
        rerank_engine: RerankerModel | EmbeddingModel | None = None,
    ):
        self.embed_engine = embed_engine
        self.rerank_engine = rerank_engine if rerank_engine is not None else embed_engine
        self.registry = registry
        self.confidence_threshold = confidence_threshold
        self.max_candidate_cross_eval = max_candidate_cross_eval

    def predict(
        self,
        sku_name: str,
        sku_description: str = "",
        query_dense: np.ndarray | None = None,
    ) -> tuple[str, float, str]:
        """Evaluates an SKU against zero-shot classes. Returns (basic_type_label, confidence, source)."""
        zero_shot_classes = self.registry.zero_shot_classes
        if not zero_shot_classes:
            return "", 0.0, "zero-shot"

        candidate_classes = zero_shot_classes
        if len(zero_shot_classes) > self.max_candidate_cross_eval and query_dense is not None:
            self.registry.ensure_zero_shot_embeddings(self.embed_engine)
            zs_embs = self.registry.zero_shot_embeddings
            if zs_embs.shape[0] == len(zero_shot_classes):
                q_vec = query_dense.reshape(1, -1)
                sims = (q_vec @ zs_embs.T)[0]
                top_k_indices = np.argsort(sims)[::-1][: self.max_candidate_cross_eval]
                candidate_classes = [
                    self.registry.zero_shot_index_to_class[i] for i in top_k_indices
                ]

        query_text = (
            f"{sku_name} {sku_description}".strip() if sku_description else sku_name.strip()
        )
        pairs = []
        for basic_type in candidate_classes:
            desc = self.registry.class_descriptions.get(basic_type, "")
            basic_type_str = (
                f"Basic Type: {basic_type} - {desc}"
                if desc and desc != basic_type
                else f"Basic Type: {basic_type}"
            )
            pairs.append([query_text, basic_type_str])

        raw_scores = self.rerank_engine.score_cross_encoder(pairs)
        if len(raw_scores) == 0:
            return "", 0.0, "zero-shot"

        confs = np.clip(np.asarray(raw_scores, dtype=np.float32), 0.0, 1.0)
        best_idx = int(np.argmax(confs))
        best_conf = float(confs[best_idx])
        best_class = candidate_classes[best_idx]

        if best_conf >= self.confidence_threshold:
            return best_class, best_conf, "zero-shot"
        return "", 0.0, "zero-shot"

    def batch_predict(
        self,
        sku_names: list[str],
        sku_descriptions: list[str] | None = None,
        query_dense_matrix: np.ndarray | None = None,
    ) -> list[tuple[str, float, str]]:
        """Batch version of Tier 1 Zero-Shot prediction with Cross-Encoder inference."""
        n = len(sku_names)
        if n == 0:
            return []

        if sku_descriptions is None:
            sku_descriptions = [""] * n

        zero_shot_classes = self.registry.zero_shot_classes
        if not zero_shot_classes:
            return [("", 0.0, "zero-shot")] * n

        candidate_classes_per_sku = [zero_shot_classes] * n
        if (
            len(zero_shot_classes) > self.max_candidate_cross_eval
            and query_dense_matrix is not None
        ):
            self.registry.ensure_zero_shot_embeddings(self.embed_engine)
            zs_embs = self.registry.zero_shot_embeddings
            if zs_embs.shape[0] == len(zero_shot_classes):
                sims_matrix = query_dense_matrix @ zs_embs.T
                for i in range(n):
                    top_k_indices = np.argsort(sims_matrix[i])[::-1][
                        : self.max_candidate_cross_eval
                    ]
                    candidate_classes_per_sku[i] = [
                        self.registry.zero_shot_index_to_class[idx] for idx in top_k_indices
                    ]

        all_pairs = []
        flat_meta = []

        for i in range(n):
            if not sku_names[i]:
                continue
            name_txt = sku_names[i]
            desc_txt = sku_descriptions[i]
            query_text = f"{name_txt} {desc_txt}".strip() if desc_txt else name_txt.strip()

            for basic_type in candidate_classes_per_sku[i]:
                desc = self.registry.class_descriptions.get(basic_type, "")
                basic_type_str = (
                    f"Basic Type: {basic_type} - {desc}"
                    if desc and desc != basic_type
                    else f"Basic Type: {basic_type}"
                )
                all_pairs.append([query_text, basic_type_str])
                flat_meta.append((i, basic_type))

        if not all_pairs:
            return [("", 0.0, "zero-shot")] * n

        raw_scores = self.rerank_engine.score_cross_encoder(all_pairs)
        if len(raw_scores) == 0:
            return [("", 0.0, "zero-shot")] * n

        confs = np.clip(np.asarray(raw_scores, dtype=np.float32), 0.0, 1.0)

        best_conf_per_sku = [0.0] * n
        best_class_per_sku = [""] * n

        for flat_idx, (sku_idx, basic_type) in enumerate(flat_meta):
            conf = float(confs[flat_idx])
            if conf > best_conf_per_sku[sku_idx]:
                best_conf_per_sku[sku_idx] = conf
                best_class_per_sku[sku_idx] = basic_type

        results: list[tuple[str, float, str]] = []
        for i in range(n):
            if best_conf_per_sku[i] >= self.confidence_threshold:
                results.append((best_class_per_sku[i], best_conf_per_sku[i], "zero-shot"))
            else:
                results.append(("", 0.0, "zero-shot"))

        return results


def build_generic_keywords_by_uid(
    cat_df: pd.DataFrame | None,
    domain: str,
    cache_dir: Path | None = None,
) -> dict[str, str]:
    """Builds a compact `{db_uid: generic_keywords}` lookup from catalog DataFrame or Feather."""
    source_df = cat_df
    if (source_df is None or source_df.empty) and cache_dir is not None:
        feather_path = Path(cache_dir) / f"{domain}_catalog_mmap.feather"
        if feather_path.exists():
            try:
                source_df = pd.read_feather(feather_path)
            except Exception as exc:
                logger.warning(
                    "[%s] Could not read feather cache for generic keywords lookup: %s",
                    domain,
                    exc,
                )
                return {}
    if source_df is None or source_df.empty or "generic_keywords" not in source_df.columns:
        return {}

    if "db_uid" in source_df.columns:
        uids = source_df["db_uid"].tolist()
    elif "name" in source_df.columns:
        slug_counts: dict[str, int] = {}
        uids = []
        for raw_name in source_df["name"].tolist():
            key = slugify_uid_base(raw_name)
            slug_counts[key] = slug_counts.get(key, 0) + 1
            uids.append(f"{key}#occ_{slug_counts[key]}")
    else:
        return {}

    generic_keywords_map: dict[str, str] = {}
    for uid, raw_generic_keywords in zip(uids, source_df["generic_keywords"].tolist()):
        if not uid or raw_generic_keywords is None or raw_generic_keywords is pd.NA:
            continue
        if isinstance(raw_generic_keywords, float) and math.isnan(raw_generic_keywords):
            continue
        generic_keywords_str = str(raw_generic_keywords).strip()
        if generic_keywords_str and generic_keywords_str.lower() not in ("nan", "none", "<na>", "null"):
            generic_keywords_map[str(uid)] = generic_keywords_str
    return generic_keywords_map


class Tier2FewShotClassifier:
    """
    Tier 2: Few-Shot Instance Matching (1 <= N_c < 15 examples).
    Method: Cosine-Weighted k-Nearest Neighbors (k-NN) + ML-kNN via Qdrant.
    """

    @property
    def cache_dir(self) -> Path:
        return getattr(self, "_cache_dir", Path(config.CACHE_DIR))

    @cache_dir.setter
    def cache_dir(self, value) -> None:
        self._cache_dir = Path(value or config.CACHE_DIR)

    def __init__(
        self,
        registry: TaxonomyLifecycleRegistry,
        vector_store: Any,
        top_k: int = config.FEW_SHOT_TOP_K,
        confidence_threshold: float = config.REVIEW_THRESHOLD,
        generic_keywords_weight_threshold: float = config.FEW_SHOT_GENERIC_KEYWORDS_WEIGHT_THRESHOLD,
        generic_keywords_by_uid: dict[str, str] | None = None,
    ):
        self.registry = registry
        self.vector_store = vector_store
        self.top_k = top_k
        self.confidence_threshold = confidence_threshold
        self.generic_keywords_weight_threshold = generic_keywords_weight_threshold
        self.generic_keywords_by_uid = generic_keywords_by_uid or {}

    def evaluate_neighbors(
        self,
        neighbor_hits: list[dict[str, Any]],
    ) -> tuple[str, float, list[str], str]:
        """Computes cosine-weighted class probabilities and ML-kNN generic keywords from top-k neighbors."""
        if not neighbor_hits:
            return "", 0.0, [], "few-shot"

        sims = []
        basic_types = []
        generic_keywords_per_hit = []
        generic_keywords_lookup = getattr(self, "generic_keywords_by_uid", None) or {}

        for hit in neighbor_hits:
            score = float(hit.get("_qdrant_score_", 0.0))
            sims.append(max(0.0, score))

            basic_type = str(hit.get("basic_type") or "").strip()
            basic_types.append(basic_type)

            raw_generic_keywords = str(
                hit.get("generic_keywords")
                or generic_keywords_lookup.get(str(hit.get("db_uid") or ""), "")
                or ""
            )
            generic_keywords_per_hit.append(
                [tag.strip() for tag in raw_generic_keywords.split(",") if tag.strip()]
            )

        total_sim = sum(sims)
        if total_sim <= 1e-9:
            return "", 0.0, [], "few-shot"

        class_sim_sums: dict[str, float] = {}
        for basic_type, sim in zip(basic_types, sims):
            if basic_type:
                class_sim_sums[basic_type] = class_sim_sums.get(basic_type, 0.0) + sim

        few_shot_class_probs: dict[str, float] = {}
        all_class_probs: dict[str, float] = {}

        for basic_type, sim_sum in class_sim_sums.items():
            prob = sim_sum / total_sim
            all_class_probs[basic_type] = prob
            if self.registry.get_tier(basic_type) == ClassLifecycleTier.TIER_2_FEW_SHOT:
                few_shot_class_probs[basic_type] = prob

        if few_shot_class_probs:
            best_basic_type = max(few_shot_class_probs.items(), key=lambda x: x[1])[0]
            best_prob = few_shot_class_probs[best_basic_type]
        elif all_class_probs:
            best_basic_type = max(all_class_probs.items(), key=lambda x: x[1])[0]
            best_prob = all_class_probs[best_basic_type]
        else:
            best_basic_type = ""
            best_prob = 0.0

        generic_keyword_weights: dict[str, float] = {}
        for generic_keywords, sim in zip(generic_keywords_per_hit, sims):
            for kw in generic_keywords:
                generic_keyword_weights[kw] = generic_keyword_weights.get(kw, 0.0) + sim

        propagated_generic_keywords = [
            kw
            for kw, weight_sum in sorted(generic_keyword_weights.items(), key=lambda x: -x[1])
            if (weight_sum / total_sim) >= self.generic_keywords_weight_threshold
        ]

        return best_basic_type, best_prob, propagated_generic_keywords, "few-shot"

    def predict(self, dense_vec: np.ndarray, domain: str) -> tuple[str, float, list[str], str]:
        """Queries Qdrant for nearest neighbors and executes Tier 2 few-shot matching."""
        if self.vector_store is None:
            return "", 0.0, [], "few-shot"

        try:
            hits = self.vector_store.search_catalog_neighbors(
                dense_vec, domain=domain, top_k=self.top_k
            )
            return self.evaluate_neighbors(hits)
        except Exception as e:
            logger.warning(f"[{domain}] Tier 2 nearest neighbors query failed: {e}")
            return "", 0.0, [], "few-shot"

    def batch_predict(
        self,
        dense_vecs: list[np.ndarray],
        domain: str,
    ) -> list[tuple[str, float, list[str], str]]:
        """Batch-queries Qdrant and evaluates Tier 2 few-shot matching."""
        n = len(dense_vecs)
        if n == 0:
            return []

        if self.vector_store is None:
            return [("", 0.0, [], "few-shot")] * n

        try:
            batch_hits = self.vector_store.search_batch_catalog_neighbors(
                dense_vecs, domain=domain, top_k=self.top_k
            )
            return [self.evaluate_neighbors(hits) for hits in batch_hits]
        except Exception as e:
            logger.warning(f"[{domain}] Tier 2 batch nearest neighbors query failed: {e}")
            return [("", 0.0, [], "few-shot")] * n


class Tier3CentroidClassifier:
    """
    Tier 3: Warm/Dense Centroids (N_c >= 15 examples).
    Method: Class Prototype / Centroid Classifier with temperature scaling.
    """

    @property
    def cache_dir(self) -> Path:
        return getattr(self, "_cache_dir", Path(config.CACHE_DIR))

    @cache_dir.setter
    def cache_dir(self, value) -> None:
        self._cache_dir = Path(value or config.CACHE_DIR)

    def __init__(
        self,
        registry: TaxonomyLifecycleRegistry,
        tau: float = config.COLD_START_TAU,
        confidence_threshold: float = config.REVIEW_THRESHOLD,
    ):
        self.registry = registry
        self.tau = tau
        self.confidence_threshold = confidence_threshold
        self._centroid_model = CentroidPrototypeModel(tau=tau)

    def predict(self, dense_vec: np.ndarray) -> tuple[str, float, str]:
        """Calculates temperature-scaled class probability against warm centroids."""
        return self._centroid_model.predict_single(
            dense_vec, self.registry.warm_centroids, self.registry.warm_index_to_class
        )

    def batch_predict(self, dense_vecs: np.ndarray) -> list[tuple[str, float, str]]:
        """Batch temperature-scaled matrix multiplication against warm centroids."""
        return self._centroid_model.predict_batch(
            dense_vecs, self.registry.warm_centroids, self.registry.warm_index_to_class
        )


class ColdStartRouter:
    """
    Multi-Tier Cold-Start to Warm-Start Classifier & Fallback Engine across:
      Tier 1: Pure Zero-Shot (N_c = 0)
      Tier 2: Few-Shot Instance Matching (1 <= N_c < 15) + ML-kNN Keyword Propagation
      Tier 3: Warm Centroid Matrix Multiplication (N_c >= 15)
    """

    @property
    def cache_dir(self) -> Path:
        return getattr(self, "_cache_dir", Path(config.CACHE_DIR))

    @cache_dir.setter
    def cache_dir(self, value) -> None:
        self._cache_dir = Path(value or config.CACHE_DIR)

    def __init__(
        self,
        domain: str,
        embed_engine: EmbeddingModel,
        vector_store: Any,
        descriptions: dict[str, Any],
        cat_df: pd.DataFrame | None = None,
        cache_dir: Path | str | None = None,
        few_shot_threshold: int = config.LIFECYCLE_FEW_SHOT_THRESHOLD,
        tau: float = config.COLD_START_TAU,
        rerank_engine: RerankerModel | EmbeddingModel | None = None,
    ):
        self.domain = domain
        self.embed_engine = embed_engine
        self.rerank_engine = rerank_engine if rerank_engine is not None else embed_engine
        self.vector_store = vector_store
        self.cache_dir = Path(cache_dir or config.CACHE_DIR)
        self.tau = tau

        self.registry = TaxonomyLifecycleRegistry(
            domain=domain,
            cache_dir=self.cache_dir,
            few_shot_threshold=few_shot_threshold,
        )

        basic_type_descs = descriptions.get("basic_type_descriptions", {})
        registered_basic_types = list(basic_type_descs.keys())
        self.registry.sync_from_catalog(
            registered_basic_types=registered_basic_types,
            descriptions=basic_type_descs,
            cat_df=cat_df,
            embed_engine=embed_engine,
        )

        self.tier1_zero_shot = Tier1ZeroShotClassifier(
            embed_engine=embed_engine,
            registry=self.registry,
            confidence_threshold=config.BASIC_TYPE_ZERO_SHOT_CONFIDENCE_THRESHOLD,
            rerank_engine=self.rerank_engine,
        )
        self.generic_keywords_by_uid = build_generic_keywords_by_uid(
            cat_df, domain=domain, cache_dir=self.cache_dir
        )
        self.tier2_few_shot = Tier2FewShotClassifier(
            registry=self.registry,
            vector_store=vector_store,
            top_k=15,
            confidence_threshold=config.REVIEW_THRESHOLD,
            generic_keywords_weight_threshold=0.35,
            generic_keywords_by_uid=self.generic_keywords_by_uid,
        )
        self.tier3_centroid = Tier3CentroidClassifier(
            registry=self.registry,
            tau=self.tau,
            confidence_threshold=config.REVIEW_THRESHOLD,
        )

    def register_new_tag(self, tag: str, description: str = "") -> None:
        """Dynamically registers a newly introduced tag (with N_c = 0) at runtime."""
        self.registry.register_tag(
            tag=tag,
            description=description,
            sample_count=0,
            embed_engine=self.embed_engine,
        )
        logger.info(f"[{self.domain.upper()}] Dynamically registered new Zero-Shot tag: '{tag}'")

    def route_single(
        self,
        dense_vec: np.ndarray,
        sku_name: str = "",
        sku_description: str = "",
        price: float | None = None,
    ) -> tuple[str, float, str, list[str]]:
        """Routes a single SKU through the multi-tier hierarchy."""
        if self.registry.warm_centroids.shape[0] > 0:
            c_tag, c_conf, c_source = self.tier3_centroid.predict(dense_vec)
            if c_conf >= config.AUTO_THRESHOLD:
                return c_tag, c_conf, c_source, []

        (
            few_shot_tag,
            few_shot_conf,
            few_shot_generic_keywords,
            few_shot_src,
        ) = self.tier2_few_shot.predict(dense_vec, domain=self.domain)
        if (
            few_shot_tag
            and self.registry.get_tier(few_shot_tag) == ClassLifecycleTier.TIER_2_FEW_SHOT
            and few_shot_conf >= config.REVIEW_THRESHOLD
        ):
            return few_shot_tag, few_shot_conf, few_shot_src, few_shot_generic_keywords

        if sku_name and self.registry.zero_shot_classes:
            zs_tag, zs_conf, zs_source = self.tier1_zero_shot.predict(
                sku_name, sku_description, query_dense=dense_vec
            )
            if zs_conf >= config.BASIC_TYPE_ZERO_SHOT_CONFIDENCE_THRESHOLD and zs_tag:
                return zs_tag, zs_conf, zs_source, []

        if self.registry.warm_centroids.shape[0] > 0:
            c_tag, c_conf, c_source = self.tier3_centroid.predict(dense_vec)
            if c_conf >= config.REVIEW_THRESHOLD:
                return c_tag, c_conf, c_source, []

        if few_shot_tag and few_shot_conf >= config.REVIEW_THRESHOLD:
            return few_shot_tag, few_shot_conf, few_shot_src, few_shot_generic_keywords

        return "", 0.0, "zero-shot", []

    def route_batch(
        self,
        dense_vecs: np.ndarray,
        sku_names: list[str] | None = None,
        sku_descriptions: list[str] | None = None,
        prices: list[float] | None = None,
    ) -> list[tuple[str, float, str, list[str]]]:
        """Batch version of multi-tier routing."""
        n = dense_vecs.shape[0]
        if n == 0:
            return []

        if sku_names is None:
            sku_names = [""] * n
        if sku_descriptions is None:
            sku_descriptions = [""] * n

        results: list[tuple[str, float, str, list[str]] | None] = [None] * n

        warm_preds = []
        if self.registry.warm_centroids.shape[0] > 0:
            warm_preds = self.tier3_centroid.batch_predict(dense_vecs)

        unresolved_indices = []
        for i in range(n):
            if warm_preds and warm_preds[i][1] >= config.AUTO_THRESHOLD:
                c_tag, c_conf, c_src = warm_preds[i]
                results[i] = (c_tag, c_conf, c_src, [])
            else:
                unresolved_indices.append(i)

        if not unresolved_indices:
            return [r for r in results if r is not None]

        unresolved_vecs = [dense_vecs[i] for i in unresolved_indices]
        few_shot_results = self.tier2_few_shot.batch_predict(unresolved_vecs, domain=self.domain)

        still_unresolved = []
        for list_idx, orig_idx in enumerate(unresolved_indices):
            fs_tag, fs_conf, fs_generic_keywords, fs_src = few_shot_results[list_idx]
            if (
                fs_tag
                and self.registry.get_tier(fs_tag) == ClassLifecycleTier.TIER_2_FEW_SHOT
                and fs_conf >= config.REVIEW_THRESHOLD
            ):
                results[orig_idx] = (fs_tag, fs_conf, fs_src, fs_generic_keywords)
            else:
                still_unresolved.append((orig_idx, fs_tag, fs_conf, fs_generic_keywords, fs_src))

        if still_unresolved and self.registry.zero_shot_classes:
            zs_names = [sku_names[idx] for idx, _, _, _, _ in still_unresolved]
            zs_descs = [sku_descriptions[idx] for idx, _, _, _, _ in still_unresolved]
            zs_vecs = np.vstack([dense_vecs[idx] for idx, _, _, _, _ in still_unresolved])

            zs_preds = self.tier1_zero_shot.batch_predict(
                zs_names, zs_descs, query_dense_matrix=zs_vecs
            )
        else:
            zs_preds = [("", 0.0, "zero-shot")] * len(still_unresolved)

        for list_idx, (orig_idx, fs_tag, fs_conf, fs_generic_keywords, fs_src) in enumerate(
            still_unresolved
        ):
            zs_tag, zs_conf, zs_src = zs_preds[list_idx]

            if zs_conf >= config.BASIC_TYPE_ZERO_SHOT_CONFIDENCE_THRESHOLD and zs_tag:
                results[orig_idx] = (zs_tag, zs_conf, zs_src, [])
            elif warm_preds and warm_preds[orig_idx][1] >= config.REVIEW_THRESHOLD:
                c_tag, c_conf, c_src = warm_preds[orig_idx]
                results[orig_idx] = (c_tag, c_conf, c_src, [])
            elif fs_tag and fs_conf >= config.REVIEW_THRESHOLD:
                results[orig_idx] = (fs_tag, fs_conf, fs_src, fs_generic_keywords)
            else:
                results[orig_idx] = ("", 0.0, "zero-shot", [])

        return [r for r in results if r is not None]
