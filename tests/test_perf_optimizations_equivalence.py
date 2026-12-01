import csv
import io
import threading
from collections import OrderedDict
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import grpc
import numpy as np
import pandas as pd
import pytest
from fastapi import HTTPException

from backend.api.endpoints.history_router import export_processed_skus
from backend.services import history_service, job_service
from engine.core import config
from engine.grpc import callback_client
from engine.inference.gliner_model import GlinerModel
from engine.inference.reranker_model import RerankerModel
from engine.pipelines import worker_pipeline as worker_runner
from engine.pipelines.matching_logic_pipeline import LogicGates
from engine.pipelines.matching_pipeline import SKUMatcher
from engine.preprocessing.text_normalizer import (
    build_ner_input_text,
    normalize_sku_text,
    prepare_ner_text,
    standardize_sku_units,
    strip_weight_tokens,
)
from engine.vector_store.qdrant_client_store import QdrantClientManager
from engine.vector_store.vector_store import VectorStore


def _norm_row(row: dict) -> dict:
    clean = normalize_sku_text(standardize_sku_units(row["name"]))
    return {
        **row,
        "clean_text": row.get("clean_text", clean),
        "clean_no_weights": row.get("clean_no_weights", strip_weight_tokens(clean)),
    }


def _make_matcher(catalog_rows: list[dict], classifier=None, domain: str = "market"):
    catalog_df = pd.DataFrame([_norm_row(r) for r in catalog_rows])
    mock_cache = MagicMock()
    mock_vs = MagicMock()
    mock_cache.manage_catalog_cache.return_value = (catalog_df, mock_vs)
    mock_ner = MagicMock()
    mock_ner.batch_extract_entities.side_effect = lambda texts: [{} for _ in texts]
    mock_embed = MagicMock()
    logic_gates = LogicGates(embed_engine=mock_embed)
    matcher = SKUMatcher(
        catalog_df=catalog_df,
        brands_df=pd.DataFrame(),
        ner_engine=mock_ner,
        embed_engine=mock_embed,
        cache_manager=mock_cache,
        logic_gates=logic_gates,
        domain=domain,
        classifier=classifier,
    )
    return matcher, mock_embed, mock_vs, mock_ner


def test_matcher_skips_onnx_on_unambiguous_exact_and_multisize_fuzzy_bypass():
    """Items 4 & 11: Unambiguous single-BT exact and multi-size fuzzy bypasses skip ONNX embed + BT."""
    catalog_rows = [
        {
            "name": "Coca Cola Can 330ml",
            "brand": "coca cola",
            "basic_type": "Soft Drinks",
            "generic_keywords": "Cola, Soda",
            "weight_val": (330.0, "ml", "liquid"),
        },
        {
            "name": "Smak Hot & Spicy Mixture 200g",
            "brand": "smak",
            "flavor": "hot, spicy",
            "basic_type": "Snacks",
            "generic_keywords": "Mixture",
            "weight_val": (200.0, "g", "solid"),
        },
        {
            "name": "Smak Hot & Spicy Mixture 150g",
            "brand": "smak",
            "flavor": "hot, spicy",
            "basic_type": "Snacks",
            "generic_keywords": "Mixture",
            "weight_val": (150.0, "g", "solid"),
        },
    ]
    mock_classifier = MagicMock()
    matcher, mock_embed, mock_vs, _ = _make_matcher(catalog_rows, classifier=mock_classifier)

    input_df = pd.DataFrame(
        [
            {"name": "Coca Cola Can 330ML"},  # Exact match
            {
                "name": "Smak Spicy Hot Mixture 150G"
            },  # Multi-size token-sorted fuzzy match (same BT)
        ]
    )
    res = matcher.process_inputs(input_df)

    # Zero ONNX embedding, zero ArcFace Basic Type classification, zero Qdrant searches
    mock_embed.embed_weighted_sku.assert_not_called()
    mock_classifier.batch_predict_basic_type.assert_not_called()
    mock_vs.search_catalog_hybrid_batch.assert_not_called()

    assert res.iloc[0]["matched_catalog_name"] == "Coca Cola Can 330ml"
    assert res.iloc[0]["score"] == 1.0
    assert res.iloc[0]["status"] == "High Confidence"
    assert res.iloc[0]["logic_notes"] == "Exact Text Match"

    assert res.iloc[1]["matched_catalog_name"] == "Smak Hot & Spicy Mixture 150g"
    assert res.iloc[1]["score"] == 1.0
    assert res.iloc[1]["status"] == "High Confidence"
    assert "Fuzzy Match (100%)" in res.iloc[1]["logic_notes"]


def test_matcher_multi_bt_bypass_runs_bt_only_for_ambiguous_rows():
    """Item 4: Ambiguous multi-BT exact/fuzzy collisions run BT tie-breaking accurately."""
    catalog_rows = [
        {
            "name": "Classic Mint 100g",
            "basic_type": "Confectionery",
            "generic_keywords": "Mint",
            "weight_val": (100.0, "g", "solid"),
        },
        {
            "name": "Classic Mint 100g",
            "basic_type": "Herbs",
            "generic_keywords": "Fresh Herbs",
            "weight_val": (100.0, "g", "solid"),
        },
        {
            "name": "Pure Honey 500g",
            "basic_type": "Spreads",
            "generic_keywords": "Honey",
            "weight_val": (500.0, "g", "solid"),
        },
    ]
    mock_classifier = MagicMock()
    mock_classifier.batch_predict_basic_type.return_value = [("Herbs", 0.95, "arcface", None)]
    matcher, mock_embed, _, _ = _make_matcher(catalog_rows, classifier=mock_classifier)
    mock_embed.embed_weighted_sku.return_value = {
        "dense": np.ones((1, 8), dtype=np.float32),
        "sparse": [{1: 0.8}],
    }

    input_df = pd.DataFrame(
        [
            {"name": "Pure Honey 500g"},  # Unambiguous -> skipped from ONNX
            {"name": "Classic Mint 100g"},  # Multi-BT -> encoded & classified
        ]
    )
    res = matcher.process_inputs(input_df)

    expected_clean = normalize_sku_text(standardize_sku_units("Classic Mint 100g"))
    assert mock_embed.embed_weighted_sku.call_count == 1
    assert mock_embed.embed_weighted_sku.call_args[0][0] == [expected_clean]
    assert res.iloc[0]["basic_type"] == "Spreads"
    assert res.iloc[1]["basic_type"] == "Herbs"


def test_matcher_candidate_evaluation_matches_dataframe_reference_and_skips_noop_strip():
    """Item 11: Dict candidate evaluation & brand-strip guard match exact legacy DataFrame behavior."""
    catalog_rows = [
        {
            "name": "Acme Almond Milk 1L",
            "basic_type": "Dairy Alternatives",
            "generic_keywords": "Milk, Almond, Vanilla",
            "category": "Beverages",
            "region": "Global",
            "weight_val": (1000.0, "ml", "liquid"),
            "brand": "acme",
            "flavor": "vanilla",
        }
    ]
    mock_classifier = MagicMock()
    mock_classifier.batch_predict_basic_type.return_value = [
        ("Dairy Alternatives", 0.92, "arcface", None),
        ("Snacks", 0.88, "arcface", None),
    ]
    matcher, mock_embed, mock_vs, mock_ner = _make_matcher(catalog_rows, classifier=mock_classifier)

    # SKU 0 has brand "acme" present in clean_input -> stripped != clean_input (runs stripped search)
    # SKU 1 has brand "ghostbrand" NOT in clean_input -> stripped == clean_input (skips no-op stripped search)
    mock_ner.batch_extract_entities.side_effect = None
    mock_ner.batch_extract_entities.return_value = [
        {"brand": {"acme"}, "flavor": {"vanilla"}},
        {"brand": {"ghostbrand"}, "flavor": {"vanilla"}},
    ]

    mock_embed.embed_weighted_sku.side_effect = [
        {
            "dense": np.ones((2, 8), dtype=np.float32),
            "sparse": [{1: 0.9}, {2: 0.7}],
        },
        {
            "dense": np.ones((1, 8), dtype=np.float32),
            "sparse": [{3: 0.8}],
        },
    ]

    cand_hit = {
        **_norm_row(catalog_rows[0]),
        "_qdrant_score_": 0.91,
    }
    cand_alt = {
        **_norm_row(
            {
                "name": "Snack Bar 50g",
                "basic_type": "Snacks",
                "generic_keywords": "Bar, Chocolate",
                "category": "Snacks",
                "region": "Global",
                "weight_val": (50.0, "g", "solid"),
                "flavor": "chocolate",
            }
        ),
        "_qdrant_score_": 0.72,
    }

    mock_vs.search_catalog_hybrid_batch.return_value = [
        [cand_hit],  # SKU 0 filtered
        [cand_hit],  # SKU 0 unfiltered
        [cand_hit],  # SKU 0 stripped
        [cand_alt],  # SKU 1 filtered (low score -> fallback)
        [cand_alt, cand_hit],  # SKU 1 unfiltered
    ]
    mock_embed.score_cross_encoder.side_effect = lambda pairs: np.array(
        [0.88 if "almond" in p[1] else 0.20 for p in pairs], dtype=np.float32
    )

    input_df = pd.DataFrame(
        [
            {"name": "Acme Vanilla Almond Milk 1L"},
            {"name": "Vanilla Almond Beverage 1L"},
        ]
    )
    res = matcher.process_inputs(input_df)

    expected_stripped = normalize_sku_text(standardize_sku_units("Vanilla Almond Milk 1L"))
    assert mock_embed.embed_weighted_sku.call_count == 2
    stripped_call_names = mock_embed.embed_weighted_sku.call_args_list[1][0][0]
    assert stripped_call_names == [expected_stripped]
    assert len(mock_vs.search_catalog_hybrid_batch.call_args[0][0]) == 5

    assert res.iloc[0]["matched_catalog_name"] == "Acme Almond Milk 1L"
    assert res.iloc[0]["status"] == "High Confidence"
    assert res.iloc[0]["logic_notes"].startswith("Basic Type Filtered (Dairy Alternatives) |")
    assert res.iloc[0]["generic_keywords"] == "Milk, Almond"

    assert res.iloc[1]["matched_catalog_name"] == "Acme Almond Milk 1L"
    assert res.iloc[1]["logic_notes"].startswith("Basic Type Fallback (Basic Type: Snacks,")


def test_cross_encoder_int8_exact_batch_and_activation():
    """Item 11: Strict INT8 Cross-Encoder preserves exact batch composition and applies configured activation."""
    eng = RerankerModel.__new__(RerankerModel)
    eng.rerank_tokenizer = MagicMock(
        side_effect=lambda t1, t2, **kw: {
            "input_ids": np.ones((len(t1), 4), dtype=np.int64),
            "attention_mask": np.ones((len(t1), 4), dtype=np.int64),
        }
    )
    eng.cross_session = MagicMock()

    # 1. Identity activation: preserves exact dynamic quantization batch composition
    eng._score_activation = "identity"
    eng.cross_session.run.side_effect = lambda _, inp: [
        np.arange(len(inp["input_ids"]), dtype=np.float32)
    ]
    pairs = [["sku a", "cand 1"], ["sku a", "cand 1"], ["sku a", "cand 2"]]
    out_int8 = eng.score_cross_encoder(pairs, batch_size=64)
    assert len(out_int8) == 3
    assert eng.rerank_tokenizer.call_args[0][0] == ["sku a", "sku a", "sku a"]
    np.testing.assert_allclose(out_int8, [0.0, 1.0, 2.0], atol=1e-6)

    # 2. Sigmoid activation: calibrates cross-encoder logits into (0.0, 1.0)
    eng._score_activation = "sigmoid"
    eng.cross_session.run.side_effect = lambda _, inp: [
        np.array([[0.0], [2.0], [-2.0]], dtype=np.float32)
    ]
    out_sig = eng.score_cross_encoder(pairs, batch_size=64)
    np.testing.assert_allclose(
        out_sig,
        [0.5, 1.0 / (1.0 + np.exp(-2.0)), 1.0 / (1.0 + np.exp(2.0))],
        atol=1e-5,
    )


def test_ner_engine_deduplicates_and_caches_food_prepass_to_tagger():
    """Item 5: processor.py food prepass and tagger.py share identical NER cache keys (zero duplicate GLiNER)."""
    ner = GlinerModel.__new__(GlinerModel)
    ner.domain = config.DOMAIN_FOOD
    ner.labels = ["flavor"]
    ner.target_label = "flavor"
    ner._ner_cache = OrderedDict()
    ner._ner_cache_max = 50000
    ner._get_dict_entities = lambda _txt: (set(), set())
    ner._resolve_entity_text = lambda txt: {txt.lower()}

    mock_model = MagicMock()
    mock_model.inference.side_effect = lambda texts, labels, threshold=0.25, batch_size=32: [
        [{"label": "flavor", "text": "peri peri"}] for _ in texts
    ]
    ner.model = mock_model

    raw_name, raw_desc, raw_cat = "Grilled Peri Peri Platter", "Served hot", "Mains"
    prepass_txt = prepare_ner_text(build_ner_input_text(raw_name, raw_desc, raw_cat))
    tagger_txt = prepare_ner_text(build_ner_input_text(raw_name, raw_desc, raw_cat))
    assert prepass_txt == tagger_txt

    # Pass 1 with duplicate rows in same batch -> GLiNER runs once on 1 unique text
    res1 = ner.batch_extract_entities([prepass_txt, prepass_txt])
    assert mock_model.inference.call_count == 1
    assert len(mock_model.inference.call_args[0][0]) == 1
    assert res1[0]["flavor"] == {"peri peri"}
    assert res1[1]["flavor"] == {"peri peri"}

    # Mutating returned set must not corrupt cached sets
    res1[0]["flavor"].add("mutated")

    # Pass 2 (Tagger) -> 100% cache hit, 0 GLiNER calls, clean unmutated entities
    res2 = ner.batch_extract_entities([tagger_txt])
    assert mock_model.inference.call_count == 1
    assert res2[0]["flavor"] == {"peri peri"}


def test_vector_store_retry_rebinds_client_and_falls_back_from_grpc():
    """Items 2, 9, 10: execute_with_retry rebinds bound client methods, falls back on gRPC UNAVAILABLE, skips NOT_FOUND."""
    vs = VectorStore.__new__(VectorStore)

    client_1 = MagicMock(name="client_1")
    client_2 = MagicMock(name="client_2")
    client_3 = MagicMock(name="client_3")

    class FakeUnavailableRpcError(grpc.RpcError):
        def code(self):
            return grpc.StatusCode.UNAVAILABLE

    client_1.get_collections.side_effect = FakeUnavailableRpcError("grpc port 6334 refused")
    client_2.get_collections.return_value = SimpleNamespace(collections=["ok"])
    client_3.get_collections.return_value = SimpleNamespace(collections=["reconnected"])

    orig_client = QdrantClientManager._client
    orig_override = QdrantClientManager._prefer_grpc_override
    try:
        QdrantClientManager._client = client_1
        QdrantClientManager._prefer_grpc_override = None
        vs.client = client_1

        with (
            patch("engine.vector_store.qdrant_client_store.time.sleep"),
            patch(
                "engine.vector_store.qdrant_client_store.QdrantClient", return_value=client_2
            ) as mock_qc,
        ):
            out = vs.execute_with_retry("get_collections", vs.client.get_collections)

        assert out.collections == ["ok"]
        assert QdrantClientManager._prefer_grpc_override is False
        assert mock_qc.call_args.kwargs["prefer_grpc"] is False
        client_1.close.assert_called_once()
        client_2.get_collections.assert_called_once()

        # Also verify attempt >= 2 transient network reconnect rebinds bound method
        client_2.get_collections.side_effect = ConnectionError("connection reset")
        with (
            patch("engine.vector_store.qdrant_client_store.time.sleep"),
            patch("engine.vector_store.qdrant_client_store.QdrantClient", return_value=client_3),
        ):
            out2 = vs.execute_with_retry("get_collections", vs.client.get_collections)
        assert out2.collections == ["reconnected"]
        client_2.close.assert_called_once()
        client_3.get_collections.assert_called_once()

        # Non-transient NOT_FOUND error must NOT retry
        class FakeNotFoundError(grpc.RpcError):
            def code(self):
                return grpc.StatusCode.NOT_FOUND

        client_3.get_collection.side_effect = FakeNotFoundError("not found")
        with pytest.raises(FakeNotFoundError):
            vs.execute_with_retry("get_collection", vs.client.get_collection, "missing_col")
        assert client_3.get_collection.call_count == 1
    finally:
        QdrantClientManager._client = orig_client
        QdrantClientManager._prefer_grpc_override = orig_override


def test_vector_store_search_hybrid_tags_uses_single_batch_query_and_minimal_payload(monkeypatch):
    """Item 10: search_tags_hybrid combines dense+bm25(+optional BGE-M3 sparse) into 1 query_batch_points call."""
    vs = VectorStore.__new__(VectorStore)
    vs._prefer_grpc = True
    vs._checked_collections = {"market_tags"}
    vs.client = MagicMock()
    dense_pt = SimpleNamespace(payload={"tag": "Beverages"}, score=0.91)
    bm25_pt = SimpleNamespace(payload={"tag": "Soft Drinks"}, score=0.84)
    sparse_pt = SimpleNamespace(payload={"tag": "Soda"}, score=0.79)

    # 1. Non-BGE-M3: Dense + BM25 (2 requests)
    monkeypatch.setattr(config, "check_learned_sparse_enabled", lambda: False)
    vs.client.query_batch_points.return_value = [
        SimpleNamespace(points=[dense_pt]),
        SimpleNamespace(points=[bm25_pt]),
    ]

    dense_hits, bm25_hits, sparse_hits = vs.search_tags_hybrid(
        dense_query=np.ones(8, dtype=np.float32),
        sparse_query={10: 0.5},
        limit=5,
        filter_dict_type="basic_type",
        domain="market",
        bm25_query={20: 0.6},
    )

    vs.client.query_batch_points.assert_called_once()
    call_kwargs = vs.client.query_batch_points.call_args.kwargs
    assert call_kwargs["collection_name"] == "market_tags"
    assert [req.using for req in call_kwargs["requests"]] == ["dense", "bm25"]
    assert all(req.with_payload == ["tag"] for req in call_kwargs["requests"])
    assert dense_hits == [dense_pt]
    assert bm25_hits == [bm25_pt]
    assert sparse_hits == []

    # 2. BGE-M3: Dense + BM25 + Sparse (3 requests)
    vs.client.query_batch_points.reset_mock()
    monkeypatch.setattr(config, "check_learned_sparse_enabled", lambda: True)
    vs.client.query_batch_points.return_value = [
        SimpleNamespace(points=[dense_pt]),
        SimpleNamespace(points=[bm25_pt]),
        SimpleNamespace(points=[sparse_pt]),
    ]
    d3, b3, s3 = vs.search_tags_hybrid(
        dense_query=np.ones(8, dtype=np.float32),
        sparse_query={10: 0.5},
        limit=5,
        filter_dict_type="basic_type",
        domain="market",
        bm25_query={20: 0.6},
    )
    assert [req.using for req in vs.client.query_batch_points.call_args.kwargs["requests"]] == [
        "dense",
        "bm25",
        "sparse",
    ]
    assert d3 == [dense_pt]
    assert b3 == [bm25_pt]
    assert s3 == [sparse_pt]


def test_worker_exec_gate_releases_before_outbound_webhook():
    """Item 3: _execute_job releases _exec_lock before callback_url POST so next job starts inference immediately."""
    webhook_started = threading.Event()
    allow_webhook_finish = threading.Event()
    second_worker_acquired_lock = threading.Event()

    def slow_webhook(*args, **kwargs):
        webhook_started.set()
        allow_webhook_finish.wait(timeout=3.0)
        resp = MagicMock()
        resp.status_code = 200
        resp.text = "ok"
        return resp

    payload = {
        "job_id": "job-1",
        "skus": [{"Name": "Coca Cola 330ml"}],
        "task": "matcher",
        "domain": "market",
        "callback_url": "https://example.invalid/webhook",
    }

    with (
        patch.object(worker_runner, "sync_rules_version"),
        patch.object(worker_runner, "snapshot_rules", return_value=SimpleNamespace(version="v1")),
        patch.object(worker_runner, "pinned_rules"),
        patch.object(
            worker_runner,
            "process_request",
            return_value={"results": [{"status": "High Confidence"}]},
        ),
        patch.object(worker_runner._http_session, "post", side_effect=slow_webhook),
        patch.object(callback_client, "_get_backend_stub") as mock_stub_fn,
    ):
        mock_stub = MagicMock()
        mock_stub_fn.return_value = mock_stub

        def run_job_1():
            worker_runner._exec_lock.acquire()
            try:
                worker_runner._execute_job(payload)
            finally:
                worker_runner._exec_lock.release()

        t1 = threading.Thread(target=run_job_1)
        t1.start()

        assert webhook_started.wait(timeout=2.0), "Webhook should have started"

        def run_job_2_probe():
            with worker_runner._exec_lock:
                second_worker_acquired_lock.set()

        t2 = threading.Thread(target=run_job_2_probe)
        t2.start()
        assert second_worker_acquired_lock.wait(timeout=1.0), (
            "_exec_lock remained held during outbound webhook POST!"
        )
        t2.join(timeout=1.0)

        allow_webhook_finish.set()
        t1.join(timeout=2.0)


def test_backend_enrich_job_rows_skips_redis_unless_running():
    """Item 14: 0 Redis calls when no jobs are running; 1 pipelined batch call when multiple are running."""
    non_running = [
        {"id": "1", "status": "completed", "total_items": 10},
        {"id": "2", "status": "failed", "total_items": 10},
        {"id": "3", "status": "cancelled", "total_items": 10},
        {"id": "4", "status": "queued", "total_items": 100},
    ]
    with (
        patch(
            "backend.repositories.job_progress_repository.fetch_bulk_job_progress_states"
        ) as mock_bulk,
        patch(
            "backend.repositories.job_progress_repository.fetch_job_progress_state"
        ) as mock_single,
        patch.dict(
            "backend.repositories.job_progress_repository._job_progress", {"2": 30.0, "3": 50.0}
        ),
    ):
        enriched = job_service.enrich_job_rows(non_running)
        mock_bulk.assert_not_called()
        mock_single.assert_not_called()
        assert enriched[0]["progress_pct"] == 100.0
        assert enriched[1]["progress_pct"] == 30.0
        assert enriched[2]["progress_pct"] == 50.0
        assert enriched[3]["progress_pct"] == 0.0

    mixed_with_running = [
        {"id": "10", "status": "running", "total_items": 50},
        {"id": "11", "status": "running", "total_items": 80},
        {"id": "12", "status": "completed", "total_items": 20},
    ]
    with (
        patch(
            "backend.repositories.job_progress_repository.fetch_bulk_job_progress_states",
            return_value={"10": (42.5, 12), "11": (85.0, 4)},
        ) as mock_bulk,
        patch(
            "backend.repositories.job_progress_repository.fetch_job_progress_state"
        ) as mock_single,
    ):
        enriched_run = job_service.enrich_job_rows(mixed_with_running)
        mock_bulk.assert_called_once_with(["10", "11"])
        mock_single.assert_not_called()
        assert enriched_run[0]["progress_pct"] == 42.5
        assert enriched_run[0]["eta_seconds"] == 12
        assert enriched_run[1]["progress_pct"] == 85.0
        assert enriched_run[1]["eta_seconds"] == 4


def test_streaming_csv_export_matches_buffered_csv_and_sanitizes_formulas():
    """Item 16: Streaming CSV export matches buffered DictWriter byte-for-byte and validates format upfront."""
    sample_rows = [
        {
            "id": "sku-1",
            "sku_name": "Coca Cola 330ml",
            "basic_type": "Soft Drinks",
            "confidence": 0.99,
            "formula_col": "=CMD|' /C calc'!A0",
        },
        {
            "id": "sku-2",
            "sku_name": "+Plus Energy 250ml",
            "basic_type": "Energy Drinks",
            "confidence": 0.87,
            "formula_col": "@SUM(1,2)",
        },
    ]

    mock_mappings = MagicMock()
    mock_mappings.partitions.return_value = [[sample_rows[0]], [sample_rows[1]]]
    mock_result = MagicMock()
    mock_result.mappings.return_value = mock_mappings
    mock_conn = MagicMock()
    mock_conn.execution_options.return_value = mock_conn
    mock_conn.execute.return_value = mock_result

    with pytest.raises(HTTPException) as exc_info:
        export_processed_skus(ids=None, format="xlsx")
    assert exc_info.value.status_code == 400

    with patch("backend.api.endpoints.history_router.StreamingResponse") as mock_sr:
        export_processed_skus(ids="sku-1,sku-2", format="csv")
        mock_sr.assert_called_once()
    streamed_csv = "".join(
        list(history_service.generate_csv_chunks(ids="sku-1,sku-2", db=mock_conn))
    )
    mock_result.close.assert_called_once()

    ref_buf = io.StringIO()
    ref_writer = csv.DictWriter(ref_buf, fieldnames=sample_rows[0].keys())
    ref_writer.writeheader()
    for row in sample_rows:
        ref_writer.writerow({k: history_service.sanitize_csv_cell(v) for k, v in row.items()})

    assert streamed_csv == ref_buf.getvalue()
    assert "\t=CMD|" in streamed_csv
    assert "\t+Plus Energy 250ml" in streamed_csv
    assert "\t@SUM(1,2)" in streamed_csv


def test_graceful_shutdown_lease_release_and_fast_reclaim():
    """SIGTERM shutdown releases active idempotent leases immediately (0 attempts/0s); hard-crash first reclaim has 0s delay."""
    import json

    from engine.pipelines import queue_pipeline as task_queue
    from engine.pipelines.queue_pipeline import INFLIGHT, REALTIME, TaskQueue

    fake_r = MagicMock()
    fake_pipe = MagicMock()
    fake_r.pipeline.return_value = fake_pipe
    fake_r.register_script.return_value = MagicMock()

    q = TaskQueue(fake_r, max_attempts=3, lease_seconds=30.0, backoff_seconds=5.0)

    # 1. Graceful shutdown releases pipeline task immediately without burning attempts
    active_task = {
        "task_id": "t-1244",
        "job_id": "1244",
        "queue": REALTIME,
        "attempts": 0,
        "max_attempts": 3,
        "payload": {"job_id": "1244", "task": "pipeline"},
    }
    upload_task = {
        "task_id": "t-up",
        "job_id": "1245",
        "queue": REALTIME,
        "attempts": 0,
        "max_attempts": 1,
        "payload": {"job_id": "1245", "task": "upload"},
    }
    fake_r.zrem.return_value = 1
    try:
        with task_queue._active_lock:
            task_queue._active_tasks["t-1244"] = (q, active_task)
            task_queue._active_tasks["t-up"] = (q, upload_task)

        worker_runner.shutdown_workers()
        assert worker_runner._worker_stop.is_set()
        fake_r.zrem.assert_called_once_with(INFLIGHT, "t-1244")
        fake_r.lpush.assert_called_once_with(REALTIME, "t-1244")
        assert active_task["attempts"] == 0
    finally:
        with task_queue._active_lock:
            task_queue._active_tasks.clear()
        worker_runner._worker_stop.clear()

    # 2. Hard crash: first lease-expiry reclaim uses 0.0s delay; second uses exponential backoff
    fake_r.reset_mock()
    fake_pipe.reset_mock()
    fake_r.zrangebyscore.return_value = ["t-1244"]
    fake_r.zrem.return_value = 1
    fake_r.hget.return_value = json.dumps(active_task)

    with patch("engine.pipelines.queue_pipeline._now", return_value=1000.0):
        q.reclaim_expired()
    first_zadd_mapping = fake_pipe.zadd.call_args[0][1]
    assert first_zadd_mapping["t-1244"] == 1000.0  # 0.0s delay on attempt 1!

    saved_after_1 = json.loads(fake_pipe.hset.call_args[0][2])
    assert saved_after_1["attempts"] == 1

    fake_pipe.reset_mock()
    fake_r.hget.return_value = json.dumps(saved_after_1)
    with patch("engine.pipelines.queue_pipeline._now", return_value=1000.0):
        q.reclaim_expired()
    second_zadd_mapping = fake_pipe.zadd.call_args[0][1]
    assert second_zadd_mapping["t-1244"] == 1010.0  # 5.0 * 2**(2-1) = 10.0s backoff on attempt 2!


def test_matcher_deduplicates_identical_cross_encoder_pairs():
    """Identical (formatted_query, formatted_cand) pairs are scored once and mapped to every candidate key."""
    catalog_rows = [
        {
            "db_uid": "uid-1",
            "name": "Chicken Fried Rice 250g",
            "basic_type": "Fried Rice",
            "generic_keywords": "Fried Rice, Chicken",
            "region": "Chinese",
            "weight_val": (250.0, "g", "solid"),
            "flavor": "chicken",
        },
        {
            "db_uid": "uid-2",
            "name": "Chicken Fried Rice 500g",
            "basic_type": "Fried Rice",
            "generic_keywords": "Fried Rice, Chicken",
            "region": "Chinese",
            "weight_val": (500.0, "g", "solid"),
            "flavor": "chicken",
        },
    ]
    matcher, mock_embed, mock_vs, _ = _make_matcher(catalog_rows, domain="food")
    mock_embed.embed_weighted_sku.return_value = {
        "dense": np.ones((2, 8), dtype=np.float32),
        "bm25": [{}, {}],
        "sparse": [None, None],
    }

    cand1 = {**_norm_row(catalog_rows[0]), "_qdrant_score_": 0.90}
    cand2 = {**_norm_row(catalog_rows[1]), "_qdrant_score_": 0.85}
    mock_vs.search_catalog_hybrid_batch.return_value = [
        [cand1, cand2],
        [cand1, cand2],
    ]

    recorded_pairs = []

    def fake_score(pairs, progress_callback=None):
        recorded_pairs.extend(pairs)
        return np.full(len(pairs), 0.91, dtype=np.float32)

    mock_embed.score_cross_encoder.side_effect = fake_score

    input_df = pd.DataFrame(
        [
            {"name": "Special Chicken Fried Rice"},
            {"name": "Special Chicken Fried Rice"},
        ]
    )
    res = matcher.process_inputs(input_df)

    # 2 identical queries x 2 catalog rows sharing the same weight-stripped formatted text -> scored once!
    assert len(recorded_pairs) == 1
    assert len(res) == 2
    assert res.iloc[0]["status"] == "High Confidence"
    assert res.iloc[1]["status"] == "High Confidence"


def test_matcher_hydrates_lean_qdrant_hits_from_in_memory_catalog():
    """Lean Qdrant search hits hydrate GK, category, brand, and weight from RAM."""
    catalog_rows = [
        {
            "db_uid": "niromac_aloevera_jelly_80g#occ_1",
            "name": "Niromac Aloevera Jelly 80g",
            "brand": "niromac",
            "seller_category": "CONFECTIONERY",
            "category": "Groceries",
            "basic_type": "Jelly",
            "generic_keywords": "Jelly, Groceries, Aloe Vera Jelly",
            "price": 100.0,
            "weight_val": (80.0, "g", "solid"),
        }
    ]
    matcher, mock_embed, mock_vs, _ = _make_matcher(catalog_rows, domain="market")
    mock_embed.embed_weighted_sku.return_value = {
        "dense": np.ones((1, 8), dtype=np.float32),
        "bm25": [{}],
        "sparse": [None],
    }
    lean_hit = {
        "db_uid": "niromac_aloevera_jelly_80g#occ_1",
        "name": "Niromac Aloevera Jelly 80g",
        "description": "",
        "seller_category": "CONFECTIONERY",
        "price": 100.0,
        "basic_type": "Jelly",
        "_qdrant_score_": 0.92,
    }
    mock_vs.search_catalog_hybrid_batch.return_value = [[lean_hit]]
    mock_embed.score_cross_encoder.return_value = np.array([0.85], dtype=np.float32)

    res = matcher.process_inputs(
        pd.DataFrame([{"name": "Niromac Aloe Jelly 80g", "category": "Groceries", "price": 100.0}])
    )
    assert len(res) == 1
    row = res.iloc[0]
    assert row["matched_catalog_name"] == "Niromac Aloevera Jelly 80g"
    assert row["basic_type"] == "Jelly"
    assert row["generic_keywords"] == "Jelly, Groceries, Aloe Vera Jelly"
    assert row["category"] == "Groceries"
    assert matcher._catalog_by_uid["niromac_aloevera_jelly_80g#occ_1"]["brand"] == "niromac"
