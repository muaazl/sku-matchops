from unittest.mock import MagicMock

from qdrant_client.http.models import Modifier

from engine.core import config
from engine.vector_store.vector_store import VectorStore


def test_vector_store_lifecycle_and_alias_swapping(monkeypatch):
    store = VectorStore.__new__(VectorStore)
    store.client = MagicMock()
    store._checked_collections = set()

    # Mock collection_exists and get_aliases
    store.client.collection_exists.return_value = True
    aliases_mock = MagicMock()
    alias_item = MagicMock()
    alias_item.alias_name = "food_catalog"
    aliases_mock.aliases = [alias_item]
    store.client.get_aliases.return_value = aliases_mock

    # Test create_versioned_collection
    phys_col = store.create_versioned_collection("food_catalog", version=2)
    assert phys_col == "food_catalog_v2"
    assert "food_catalog_v2" in store._checked_collections

    # Test swap_collection_alias
    store.swap_collection_alias("food_catalog", "food_catalog_v2")
    assert store.client.update_collection_aliases.called
    kwargs = store.client.update_collection_aliases.call_args[1]
    ops = kwargs.get("change_aliases_operations", [])
    assert len(ops) == 2  # Delete old alias + Create new alias

    # Test get_collection_schema_info
    coll_info_mock = MagicMock()
    coll_info_mock.status = "green"
    coll_info_mock.vectors_count = 1200
    coll_info_mock.points_count = 1200
    store.client.get_collection.return_value = coll_info_mock
    info = store.get_collection_schema_info("food_catalog_v2")
    assert info["status"] == "green"
    assert info["points_count"] == 1200


def test_ensure_collection_uses_embedding_dim_and_bm25_idf(monkeypatch, tmp_path):
    store = VectorStore.__new__(VectorStore)
    store.client = MagicMock()
    store._checked_collections = set()
    store.client.collection_exists.return_value = False

    monkeypatch.setattr(config, "QDRANT_DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "check_learned_sparse_enabled", lambda: False)
    store.ensure_collection_ready("market_catalog")

    kwargs = store.client.create_collection.call_args[1]
    assert kwargs["vectors_config"]["dense"].size == config.EMBEDDING_DIM
    assert kwargs["sparse_vectors_config"]["bm25"].modifier == Modifier.IDF
    assert "sparse" not in kwargs["sparse_vectors_config"]

    store._checked_collections.clear()
    store.client.create_collection.reset_mock()
    monkeypatch.setattr(config, "check_learned_sparse_enabled", lambda: True)
    store.ensure_collection_ready("food_catalog")

    kwargs_bge = store.client.create_collection.call_args[1]
    assert kwargs_bge["sparse_vectors_config"]["bm25"].modifier == Modifier.IDF
    assert "sparse" in kwargs_bge["sparse_vectors_config"]
    assert kwargs_bge["sparse_vectors_config"]["sparse"].modifier is None


def test_remote_qdrant_mode_never_deletes_local_storage_dirs(monkeypatch, tmp_path):
    col_dir = tmp_path / "collections" / "market_catalog" / "0"
    col_dir.mkdir(parents=True)
    sentinel = col_dir / "segment.json"
    sentinel.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(config, "QDRANT_DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "QDRANT_URL", "http://localhost:6333")

    store = VectorStore.__new__(VectorStore)
    store.client = MagicMock()
    store._checked_collections = set()
    store.client.collection_exists.return_value = False

    store.ensure_collection_ready("market_catalog")
    store.delete_named_collection("market_catalog")
    VectorStore.cleanup_local_collection_dir("market_catalog")

    assert sentinel.exists()
    assert not (tmp_path / ".deleted").exists()


def test_embedded_qdrant_mode_cleans_local_collection_dir_when_url_unset(monkeypatch, tmp_path):
    col_dir = tmp_path / "collections" / "orphaned_catalog" / "0"
    col_dir.mkdir(parents=True)
    (col_dir / "segment.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(config, "QDRANT_DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "QDRANT_URL", "")

    VectorStore.cleanup_local_collection_dir("orphaned_catalog")

    assert not (tmp_path / "collections" / "orphaned_catalog").exists()
    assert (tmp_path / ".deleted").exists()


def test_search_from_vectors_uses_2way_or_3way_rrf(monkeypatch):
    import numpy as np

    store = VectorStore.__new__(VectorStore)
    store.client = MagicMock()
    store._checked_collections = {config.QDRANT_COLLECTION_MARKET}
    store.client.query_points.return_value = MagicMock(points=[])

    # Non-BGE-M3: Dense + BM25 only (2-way RRF), even if sparse dict passed
    monkeypatch.setattr(config, "check_learned_sparse_enabled", lambda: False)
    store.search_catalog_hybrid(
        dense_vec=np.ones(4, dtype=np.float32),
        sparse_vec_dict={10: 0.9},
        bm25_vec_dict={20: 0.5},
        domain="market",
    )
    pref_non_bge = store.client.query_points.call_args.kwargs["prefetch"]
    assert [p.using for p in pref_non_bge] == ["dense", "bm25"]

    # BGE-M3: Dense + BM25 + Sparse (3-way RRF)
    store.client.query_points.reset_mock()
    monkeypatch.setattr(config, "check_learned_sparse_enabled", lambda: True)
    store.search_catalog_hybrid(
        dense_vec=np.ones(4, dtype=np.float32),
        sparse_vec_dict={10: 0.9},
        bm25_vec_dict={20: 0.5},
        domain="market",
    )
    pref_bge = store.client.query_points.call_args.kwargs["prefetch"]
    assert [p.using for p in pref_bge] == ["dense", "bm25", "sparse"]


def test_ensure_collection_raises_on_schema_mismatch_and_get_existing_hashes(monkeypatch):
    import pytest
    from qdrant_client.http.models import (
        CollectionParams,
        Distance,
        PayloadSelectorExclude,
        SparseVectorParams,
        VectorParams,
    )

    store = VectorStore.__new__(VectorStore)
    store.client = MagicMock()
    store._checked_collections = set()

    # 1. Schema mismatch detection in ensure_collection_ready
    monkeypatch.setattr(config, "EMBEDDING_DIM", 1024)
    monkeypatch.setattr(config, "check_learned_sparse_enabled", lambda: False)
    store.client.collection_exists.return_value = True
    bad_info = MagicMock()
    bad_info.config.params = CollectionParams(
        vectors={"dense": VectorParams(size=768, distance=Distance.COSINE)},
        sparse_vectors={"bm25": SparseVectorParams(modifier=Modifier.IDF)},
    )
    store.client.get_collection.return_value = bad_info

    with pytest.raises(RuntimeError, match="--qdrant rebuild"):
        store.ensure_collection_ready("market_catalog")

    # 2. Preserving row_hash in payload while excluding from searches
    sanitized = VectorStore.sanitize_catalog_payload(
        {"name": "Test Item", "row_hash": "abc123", "price": "15.0"},
        domain="market",
    )
    assert sanitized["row_hash"] == "abc123"

    pt = MagicMock(payload={"db_uid": "test_item#occ_1", "row_hash": "abc123"})
    store.client.scroll.return_value = ([pt], None)
    assert store.fetch_existing_hashes("market") == {"test_item#occ_1": "abc123"}

    store._checked_collections.add(config.QDRANT_COLLECTION_MARKET)
    hit = MagicMock(payload={"name": "Test Item", "row_hash": "abc123"}, score=0.91)
    store.client.query_points.return_value = MagicMock(points=[hit])
    hits = store.search_catalog_hybrid(dense_vec=[0.1, 0.2], domain="market")
    assert hits == [{"name": "Test Item", "_qdrant_score_": 0.91}]
    assert isinstance(
        store.client.query_points.call_args.kwargs["with_payload"], PayloadSelectorExclude
    )


def test_sanitize_catalog_payload_uses_fixed_lean_schema_and_order():
    from engine.vector_store.vector_query_store import CATALOG_PAYLOAD_KEYS

    market_row = {
        "name": "Niromac Aloevera Jelly 80g",
        "price": "100.00",
        "seller_category": "CONFECTIONERY",
        "category": "Groceries",
        "brand": "Niromac",
        "generic_keywords": "Jelly, Groceries",
        "basic_type": "Jelly",
        "clean_text": "niromac aloevera jelly 80g",
        "clean_no_weights": "niromac aloevera jelly",
        "token_count": 4,
        "weight_val": (80.0, "g", "solid"),
        "db_uid": "niromac_aloevera_jelly_80g#occ_1",
        "row_hash": "hash_m",
        "id": 99,
        "domain": "market",
    }
    food_row = {
        "name": "Chicken Burger",
        "description": "Grilled chicken burger",
        "price": 1450.0,
        "seller_category": "BURGERS",
        "region": "Western",
        "flavor": "Chicken",
        "generic_keywords": "Burger, Chicken Burger",
        "basic_type": "Burger",
        "clean_text": "chicken burger",
        "token_count": 2,
        "db_uid": "chicken_burger#occ_1",
        "row_hash": "hash_f",
    }

    s_market = VectorStore.sanitize_catalog_payload(market_row, domain="market")
    s_food = VectorStore.sanitize_catalog_payload(food_row, domain="food")

    assert tuple(s_market.keys()) == CATALOG_PAYLOAD_KEYS
    assert tuple(s_food.keys()) == CATALOG_PAYLOAD_KEYS
    assert s_market == {
        "db_uid": "niromac_aloevera_jelly_80g#occ_1",
        "name": "Niromac Aloevera Jelly 80g",
        "description": "",
        "seller_category": "CONFECTIONERY",
        "price": 100.0,
        "basic_type": "Jelly",
        "row_hash": "hash_m",
    }
    assert s_food == {
        "db_uid": "chicken_burger#occ_1",
        "name": "Chicken Burger",
        "description": "Grilled chicken burger",
        "seller_category": "BURGERS",
        "price": 1450.0,
        "basic_type": "Burger",
        "row_hash": "hash_f",
    }


def test_search_collection_points_lexical_works_on_lean_payload_and_orders_keys():
    store = VectorStore.__new__(VectorStore)
    store.client = MagicMock()
    store._checked_collections = {"market_catalog"}

    # Unordered payload from Qdrant without clean_text / token_count
    p_exact = MagicMock(
        id="id-1",
        score=2.0,
        payload={
            "basic_type": "Butter",
            "name": "Anchor Butter 200g",
            "price": 900.0,
            "db_uid": "anchor_butter_200g#occ_1",
            "description": "",
            "seller_category": "DAIRY",
        },
    )
    p_longer = MagicMock(
        id="id-2",
        score=2.0,
        payload={
            "name": "Anchor Salted Butter Spread Pack 200g",
            "db_uid": "anchor_salted_butter_spread_pack_200g#occ_1",
        },
    )
    store.client.query_points.return_value = MagicMock(points=[p_longer, p_exact])

    results = store.search_collection_points(
        collection_name="market_catalog",
        dense_vec=[0.1, 0.2],
        bm25_vec_dict={"1": 1.0},
        mode="lexical",
        normalized_query="anchor butter 200g",
        limit=10,
    )

    assert store.client.query_points.call_args.kwargs["using"] == "bm25"
    assert [r["id"] for r in results] == ["id-1", "id-2"]
    assert list(results[0]["payload"].keys()) == [
        "db_uid",
        "name",
        "description",
        "seller_category",
        "price",
        "basic_type",
    ]


def test_search_collection_points_learned_sparse_queries_sparse_or_rejects_when_disabled(
    monkeypatch,
):
    import pytest

    store = VectorStore.__new__(VectorStore)
    store.client = MagicMock()
    store._checked_collections = {"market_catalog"}

    p_sparse = MagicMock(
        id="id-sparse-1",
        score=3.4,
        payload={"name": "Anchor Butter 200g", "db_uid": "anchor_butter_200g#occ_1"},
    )
    store.client.query_points.return_value = MagicMock(points=[p_sparse])

    monkeypatch.setattr(config, "check_learned_sparse_enabled", lambda: True)
    results = store.search_collection_points(
        collection_name="market_catalog",
        dense_vec=[0.1, 0.2],
        sparse_vec_dict={"42": 1.75},
        mode="sparse",
        normalized_query="anchor butter 200g",
        limit=5,
    )
    assert store.client.query_points.call_args.kwargs["using"] == "sparse"
    assert results[0]["id"] == "id-sparse-1"

    monkeypatch.setattr(config, "check_learned_sparse_enabled", lambda: False)
    with pytest.raises(ValueError, match="not supported"):
        store.search_collection_points(
            collection_name="market_catalog",
            dense_vec=[0.1, 0.2],
            sparse_vec_dict={"42": 1.75},
            mode="sparse",
            normalized_query="anchor butter 200g",
            limit=5,
        )


def test_vector_search_pipeline_lists_model_capabilities_and_validates_sparse_mode(monkeypatch):
    import numpy as np
    import pytest

    from engine.pipelines import vector_search_pipeline

    fake_vs = MagicMock()
    fake_vs.list_collection_details.return_value = {
        "collections": ["market_catalog"],
        "details": {},
    }
    monkeypatch.setattr(vector_search_pipeline, "_create_vector_store_handle", lambda: fake_vs)

    monkeypatch.setattr(config, "EMBEDDING_MODEL", "jinaai/jina-embeddings-v5-text-small")
    monkeypatch.setattr(config, "check_learned_sparse_enabled", lambda: False)
    jina_payload = vector_search_pipeline.list_vector_collections()
    assert jina_payload["embedding_model"] == "jinaai/jina-embeddings-v5-text-small"
    assert jina_payload["has_learned_sparse"] is False
    assert jina_payload["supported_modes"] == ["dense", "lexical", "hybrid"]

    with pytest.raises(ValueError, match="not supported"):
        vector_search_pipeline.search_vector_collection(
            collection_name="market_catalog",
            query="milk",
            mode="sparse",
        )

    monkeypatch.setattr(config, "EMBEDDING_MODEL", "BAAI/bge-m3")
    monkeypatch.setattr(config, "check_learned_sparse_enabled", lambda: True)
    bge_payload = vector_search_pipeline.list_vector_collections()
    assert bge_payload["embedding_model"] == "BAAI/bge-m3"
    assert bge_payload["has_learned_sparse"] is True
    assert bge_payload["supported_modes"] == ["dense", "sparse", "lexical", "hybrid"]

    fake_embed = MagicMock()
    fake_embed.encode.return_value = {
        "dense": [np.zeros(4, dtype=np.float32)],
        "bm25": [{1: 0.8}],
        "sparse": [{42: 1.5}],
    }
    monkeypatch.setattr(vector_search_pipeline, "_get_shared_models", lambda: (fake_embed, None))
    fake_vs.search_collection_points.return_value = [{"id": "1", "score": 1.2, "payload": {}}]
    res = vector_search_pipeline.search_vector_collection(
        collection_name="market_catalog",
        query="milk",
        mode="lexical",
        score_threshold=0.25,
        has_score_threshold=True,
        limit=5,
    )
    assert res == {"results": [{"id": "1", "score": 1.2, "payload": {}}]}
    assert fake_vs.search_collection_points.call_args.kwargs["mode"] == "lexical"
    assert fake_vs.search_collection_points.call_args.kwargs["score_threshold"] == 0.25
