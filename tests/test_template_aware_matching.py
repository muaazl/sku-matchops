"""Unit tests for template-based tag enrichment behavior in engine.pipelines.request_pipeline."""

from unittest.mock import patch

from engine.core import config
from engine.pipelines.request_pipeline import _apply_template_tag_enrichment


def test_template_enrichment_skips_when_flag_disabled(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_TEMPLATE_TAG_ENRICHMENT", False)
    results = [
        {
            "suggested_basic_type": "Old Basic Type",
            "suggested_generic_keywords": "Old Generic Keyword",
            "basic_type_status": "REVIEW",
        }
    ]

    with patch("engine.pipelines.request_pipeline.suggest_tags_from_template") as mock_suggest:
        _apply_template_tag_enrichment(
            [{"name": "Koththu Chicken"}], results, domain="food", mode="classifier"
        )

    mock_suggest.assert_not_called()
    assert results[0]["suggested_basic_type"] == "Old Basic Type"


def test_template_enrichment_skips_high_confidence_and_auto(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_TEMPLATE_TAG_ENRICHMENT", True)
    results = [
        {"status": "High Confidence", "suggested_basic_type": "Pizza"},
        {"basic_type_status": "AUTO", "suggested_basic_type": "Burger"},
    ]

    with patch("engine.pipelines.request_pipeline.suggest_tags_from_template") as mock_suggest:
        _apply_template_tag_enrichment(
            [{"name": "Chicken Pizza"}, {"name": "Beef Burger"}],
            results,
            domain="food",
            mode="classifier",
        )

    mock_suggest.assert_not_called()
    assert results[0]["suggested_basic_type"] == "Pizza"
    assert results[1]["suggested_basic_type"] == "Burger"


def test_template_enrichment_updates_classifier_and_merges_generic_keywords(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_TEMPLATE_TAG_ENRICHMENT", True)
    results = [
        {
            "basic_type_status": "LOW",
            "suggested_basic_type": "Rice",
            "basic_type_confidence": 0.40,
            "suggested_generic_keywords": "Rice",
            "generic_keywords_confidence": 0.40,
        }
    ]

    with patch(
        "engine.pipelines.request_pipeline.suggest_tags_from_template",
        return_value={
            "matched": True,
            "suggested_basic_type": "Kotthu",
            "suggested_generic_keywords": ["Kotthu", "Rice", "Street Food"],
        },
    ):
        _apply_template_tag_enrichment(
            [{"name": "Chicken Kotthu"}], results, domain="food", mode="classifier"
        )

    assert results[0]["suggested_basic_type"] == "Kotthu"
    assert results[0]["basic_type_status"] == "AUTO"
    assert results[0]["basic_type_confidence"] == 0.95
    assert results[0]["suggested_generic_keywords"] == "Rice, Kotthu, Street Food"
    assert results[0]["generic_keywords_status"] == "AUTO"
    assert results[0]["generic_keywords_confidence"] == 0.95


def test_template_enrichment_sets_high_confidence_in_pipeline_mode(monkeypatch):
    monkeypatch.setattr(config, "ENABLE_TEMPLATE_TAG_ENRICHMENT", True)
    results = [
        {
            "status": "Low Confidence",
            "basic_type_status": "LOW",
            "basic_type_confidence": 0.98,
        }
    ]

    with patch(
        "engine.pipelines.request_pipeline.suggest_tags_from_template",
        return_value={
            "matched": True,
            "suggested_basic_type": "Noodles",
            "suggested_generic_keywords": ["Noodles"],
        },
    ):
        _apply_template_tag_enrichment(
            [{"name": "Spicy Noodles"}], results, domain="food", mode="pipeline"
        )

    assert results[0]["suggested_basic_type"] == "Noodles"
    assert results[0]["basic_type_status"] == "High Confidence"
    # Existing higher confidence is preserved
    assert results[0]["basic_type_confidence"] == 0.98
    assert results[0]["generic_keywords_status"] == "High Confidence"
