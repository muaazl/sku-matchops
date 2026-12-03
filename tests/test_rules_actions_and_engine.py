import unittest
from unittest.mock import MagicMock, patch

from engine.pipelines.rules_evaluation_pipeline import apply_actions, run_rules_engine
from engine.pipelines.rules_loader_pipeline import Rule


class TestRulesActions(unittest.TestCase):
    def _create_rule(
        self,
        actions: list,
        rule_id: str = "r1",
        description: str = "desc",
        reasoning: str = "reason",
    ) -> Rule:
        rule = MagicMock(spec=Rule)
        rule.rule_id = rule_id
        rule.description = description
        rule.reasoning = reasoning
        rule.actions = actions
        return rule

    def test_set_basic_type(self):
        rule = self._create_rule([{"action_type": "set_basic_type", "value": "Ice Cream Tub"}])
        record = {"basic_type": "Ice Cream Cone"}
        changes = apply_actions(rule, record)
        self.assertEqual(record["basic_type"], "Ice Cream Tub")
        self.assertIn("Basic Type changed to 'Ice Cream Tub'", changes)

        # Same value should be a no-op and not log a change
        changes_noop = apply_actions(rule, record)
        self.assertEqual(changes_noop, "")

    def test_add_generic_keyword(self):
        rule = self._create_rule([{"action_type": "add_generic_keyword", "value": "Vanilla"}])

        # Normal list
        record = {"generic_keywords": ["Dairy"]}
        changes = apply_actions(rule, record)
        self.assertEqual(record["generic_keywords"], ["Dairy", "Vanilla"])
        self.assertIn("Added Generic Keyword 'Vanilla'", changes)

        # Duplicate should be a no-op
        changes_dup = apply_actions(rule, record)
        self.assertEqual(record["generic_keywords"], ["Dairy", "Vanilla"])
        self.assertEqual(changes_dup, "")

        # Missing 'generic_keywords' key
        record_missing = {}
        changes_missing = apply_actions(rule, record_missing)
        self.assertEqual(record_missing["generic_keywords"], ["Vanilla"])
        self.assertIn("Added Generic Keyword 'Vanilla'", changes_missing)

        # 'generic_keywords' is None
        record_none = {"generic_keywords": None}
        changes_none = apply_actions(rule, record_none)
        self.assertEqual(record_none["generic_keywords"], ["Vanilla"])
        self.assertIn("Added Generic Keyword 'Vanilla'", changes_none)

    def test_remove_generic_keyword(self):
        rule = self._create_rule([{"action_type": "remove_generic_keyword", "value": "Vanilla"}])

        # Normal list containing item
        record = {"generic_keywords": ["Dairy", "Vanilla", "Tub"]}
        changes = apply_actions(rule, record)
        self.assertEqual(record["generic_keywords"], ["Dairy", "Tub"])
        self.assertIn("Removed Generic Keyword 'Vanilla'", changes)

        # Item not in list is a no-op
        changes_noop = apply_actions(rule, record)
        self.assertEqual(record["generic_keywords"], ["Dairy", "Tub"])
        self.assertEqual(changes_noop, "")

        # 'generic_keywords' is None
        record_none = {"generic_keywords": None}
        changes_none = apply_actions(rule, record_none)
        self.assertEqual(changes_none, "")

    def test_set_region_and_category(self):
        rule_reg = self._create_rule([{"action_type": "set_region", "value": "Colombo"}])
        record = {"region": "Kandy"}
        changes_reg = apply_actions(rule_reg, record)
        self.assertEqual(record["region"], "Colombo")
        self.assertIn("Region changed to 'Colombo'", changes_reg)

        rule_cat = self._create_rule([{"action_type": "set_category", "value": "Frozen"}])
        changes_cat = apply_actions(rule_cat, record)
        self.assertEqual(record["category"], "Frozen")
        self.assertIn("Category changed to 'Frozen'", changes_cat)

    def test_compound_actions(self):
        rule = self._create_rule(
            [
                {"action_type": "set_basic_type", "value": "Ice Cream Tub"},
                {"action_type": "add_generic_keyword", "value": "Dessert"},
                {"action_type": "set_region", "value": "Colombo"},
            ]
        )
        record = {"basic_type": "Cone", "generic_keywords": ["Dairy"], "region": "Kandy"}
        changes = apply_actions(rule, record)

        self.assertEqual(record["basic_type"], "Ice Cream Tub")
        self.assertEqual(record["generic_keywords"], ["Dairy", "Dessert"])
        self.assertEqual(record["region"], "Colombo")
        self.assertEqual(
            changes,
            "Basic Type changed to 'Ice Cream Tub'; Added Generic Keyword 'Dessert'; Region changed to 'Colombo'",
        )


class TestRulesEngineOrchestrator(unittest.TestCase):
    def test_missing_domain_early_exit(self):
        record = {"sku_name": "Test SKU"}
        result = run_rules_engine(record)
        self.assertEqual(result, record)
        self.assertNotIn("rules_applied", result)

    @patch("engine.pipelines.rules_evaluation_pipeline.get_rules")
    @patch("engine.pipelines.rules_evaluation_pipeline.evaluate_conditions")
    def test_rules_run_in_priority_order(self, mock_eval, mock_get_rules):
        # Rules for a domain now run as a single flat list, ordered by priority
        # (the loader's get_rules() already sorts them, so the engine just iterates in order).
        rule_ids_in_order = ["rule_10", "rule_20", "rule_30"]

        def make_rule(rid):
            r = MagicMock(spec=Rule)
            r.rule_id = rid
            r.description = f"Desc for {rid}"
            r.reasoning = f"Reason for {rid}"
            r.actions = [{"action_type": "set_basic_type", "value": rid}]
            return r

        mock_get_rules.return_value = [make_rule(rid) for rid in rule_ids_in_order]
        mock_eval.return_value = True

        record = {"domain": "food", "sku_name": "Test SKU"}
        result = run_rules_engine(record)

        mock_get_rules.assert_called_once_with(domain="food")
        self.assertEqual(len(result["rules_applied"]), 3)
        self.assertEqual([r["rule_id"] for r in result["rules_applied"]], rule_ids_in_order)

    @patch("engine.pipelines.rules_evaluation_pipeline.get_rules")
    @patch("engine.pipelines.rules_evaluation_pipeline.evaluate_conditions")
    def test_rules_applied_provenance_and_preservation(self, mock_eval, mock_get_rules):
        r1 = MagicMock(spec=Rule)
        r1.rule_id = "R_BASIC_TYPE_01"
        r1.description = "Override Cone to Tub"
        r1.reasoning = "Catalog standard"
        r1.actions = [{"action_type": "set_basic_type", "value": "Tub"}]

        mock_get_rules.return_value = [r1]
        mock_eval.return_value = True

        existing_audit = [
            {"rule_id": "PREV_01", "description": "prior", "change": "none", "reasoning": "test"}
        ]
        record = {"domain": "market", "basic_type": "Cone", "rules_applied": existing_audit}

        result = run_rules_engine(record)
        self.assertEqual(result["basic_type"], "Tub")
        self.assertEqual(len(result["rules_applied"]), 2)
        self.assertEqual(result["rules_applied"][0]["rule_id"], "PREV_01")
        self.assertEqual(result["rules_applied"][1]["rule_id"], "R_BASIC_TYPE_01")
        self.assertEqual(result["rules_applied"][1]["change"], "Basic Type changed to 'Tub'")

    def test_rule_evaluation_service_generic_keywords_actions_and_rerun(self):
        from backend.services.rule_evaluation_service import (
            apply_rule_actions,
            evaluate_single_condition,
            rerun_rules_locally,
        )

        rec = {"sku_name": "Prawn Pizza", "generic_keywords": "Pizza, Snacks"}
        self.assertTrue(
            evaluate_single_condition(
                {"condition_type": "generic_keywords_contains", "value": "pizza", "negate": False},
                rec,
            )
        )
        add_changes = apply_rule_actions(
            {
                "actions": [
                    {"action_type": "add_generic_keyword", "value": "Seafood"},
                    {"action_type": "remove_generic_keyword", "value": "Snacks"},
                ]
            },
            rec,
        )
        self.assertEqual(rec["generic_keywords"], ["Pizza", "Seafood"])
        self.assertEqual(len(add_changes), 2)

        with patch("backend.repositories.rule_repository.fetch_active_rules", return_value=[]):
            rerun = rerun_rules_locally(
                sku_name="Prawn Pizza",
                domain="food",
                basic_type="Pizza",
                generic_keywords="Pizza, Seafood",
                region="Western",
                price=1500.0,
            )
        self.assertEqual(rerun["suggested_basic_type"], "Pizza")
        self.assertEqual(rerun["suggested_region"], "Western")


if __name__ == "__main__":
    unittest.main()
