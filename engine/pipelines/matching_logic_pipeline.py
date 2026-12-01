import re

from rapidfuzz import fuzz

from engine.core import config
from engine.preprocessing.flavor_preprocessor import (
    build_food_flavors_info,
    compile_flavor_pattern,
    resolve_flavor_set,
)
from engine.preprocessing.text_normalizer import (
    classify_ice_cream_packaging,
    extract_weight_feature,
    normalize_sku_text,
    parse_tag_set,
    standardize_sku_units,
    strip_weight_tokens,
)
from engine.preprocessing.weight_preprocessor import clean_price_value


def _resolve_clean_text(match_row: dict) -> str:
    """Returns clean_text from a catalog row, normalizing `name` if absent."""
    clean = str(match_row.get("clean_text") or "").strip()
    if clean and clean.lower() not in ("nan", "none"):
        return clean
    raw_name = str(match_row.get("name") or "").strip()
    return normalize_sku_text(standardize_sku_units(raw_name)) if raw_name else ""


class LogicGates:
    """Engine for domain-specific matching logic and validation gates."""

    def __init__(self, embed_engine, brands_df=None):
        self.embedder = embed_engine
        self.brands_df = brands_df
        self.food_flavors_dict, _, _, _, _ = build_food_flavors_info(brands_df)
        self._flavor_pattern = compile_flavor_pattern(self.food_flavors_dict)

    def _try_template_swap(
        self,
        input_clean: str,
        cat_clean: str,
        input_brands: set[str],
        input_flavors: set[str],
        cat_brands: set[str],
        cat_flavors: set[str],
        domain: str,
    ) -> tuple[bool, list[str], list[tuple[str, str]], float]:
        """
        Attempts to swap brand and/or flavor tokens from the input SKU into the catalog SKU
        to see if they become a template match (fuzzy ratio >= 90%).
        Returns: (success, swaps_performed, replacements, ratio)
        """
        swap_pairs = (
            [("flavor", input_flavors, cat_flavors)]
            if domain == config.DOMAIN_FOOD
            else [("brand", input_brands, cat_brands), ("flavor", input_flavors, cat_flavors)]
        )
        substituted = cat_clean.lower()
        swaps_performed = []
        replacements = []

        for stype, raw_in, raw_cat in swap_pairs:
            in_set = {x.lower() for x in raw_in if x}
            cat_set = {x.lower() for x in raw_cat if x}

            if in_set and cat_set and in_set.isdisjoint(cat_set):
                for c_ent in cat_set:
                    pattern = r"\b" + re.escape(c_ent) + r"\b"
                    if re.search(pattern, substituted):
                        for i_ent in in_set:
                            substituted = re.sub(pattern, i_ent, substituted)
                            swaps_performed.append(f"{c_ent}->{i_ent} ({stype})")
                            replacements.append((c_ent, i_ent))
                            break

        if swaps_performed:
            ratio = fuzz.partial_ratio(substituted, input_clean.lower())
            if ratio >= config.FUZZY_BYPASS_RATIO:
                return True, swaps_performed, replacements, ratio

        return False, [], [], 0.0

    def _apply_swaps_to_row(self, match_row: dict, replacements: list[tuple[str, str]]) -> None:
        """Swaps the resolved brand/flavor values in-place in the catalog match row payload."""
        for old_val, new_val in replacements:
            pattern = re.compile(r"\b" + re.escape(old_val) + r"\b", re.IGNORECASE)

            def swap_str(text: str, p=pattern, nv=new_val) -> str:
                if not text or not isinstance(text, str):
                    return text

                def replace_match(match, target_val=nv):
                    matched_text = match.group(0)
                    if matched_text.istitle():
                        return target_val.capitalize()
                    if matched_text.isupper():
                        return target_val.upper()
                    return target_val

                return p.sub(replace_match, text)

            if "name" in match_row:
                match_row["name"] = swap_str(match_row["name"])
            if "clean_text" in match_row:
                match_row["clean_text"] = swap_str(match_row["clean_text"])
            if "basic_type" in match_row:
                match_row["basic_type"] = swap_str(match_row["basic_type"])
            if "generic_keywords" in match_row:
                match_row["generic_keywords"] = swap_str(match_row["generic_keywords"])

    def compare_entity_sets(
        self, set1: set[str], set2: set[str], raw_text1: str, raw_text2: str, entity_type: str = ""
    ) -> str:
        """
        3-Tiered entity comparison:
        1. Cross-Pollination (Checks if entity exists in opposing raw text).
        2. Subset/Exact match.
        3. Fuzzy typo check for longer words.
        Returns: "Match", "Neutral", or "Conflict".
        """
        if not set1 and not set2:
            return "Neutral"

        rt1, rt2 = raw_text1.lower(), raw_text2.lower()

        if not set1 or not set2:
            if set1:
                for v1 in set1:
                    if v1 in rt2:
                        return "Match"
                    if (
                        len(v1) >= 5
                        and fuzz.partial_ratio(v1, rt2) >= config.FUZZY_BYPASS_TYPO_RATIO
                    ):
                        return "Match"

            if set2:
                for v2 in set2:
                    if v2 in rt1:
                        return "Match"
                    if (
                        len(v2) >= 5
                        and fuzz.partial_ratio(v2, rt1) >= config.FUZZY_BYPASS_TYPO_RATIO
                    ):
                        return "Match"

        for v1 in set1:
            for v2 in set2:
                if v1 in v2 or v2 in v1:
                    return "Match"
                if len(v1) >= 5 and len(v2) >= 5:
                    if fuzz.ratio(v1, v2) >= config.FUZZY_BYPASS_TYPO_RATIO:
                        return "Match"

        return "Conflict"

    def _resolve_flavors(self, flavor_set: set[str]) -> set[str]:
        """Returns the canonical flavor names for any flavors in the set."""
        return resolve_flavor_set(flavor_set, self.food_flavors_dict, pattern=self._flavor_pattern)

    def apply_food_logic_gates(
        self,
        input_clean: str,
        input_brands: set[str] | list[str] | None,
        input_flavors: set[str] | list[str] | None,
        match_row: dict,
        raw_ai_score: float,
        input_price: float,
        input_description: str = "",
        predicted_basic_type: str = "",
    ) -> tuple[float, str, str]:
        """Logic gates specific to the food domain."""
        _ = input_brands
        score = float(raw_ai_score)
        reasons = []
        cat_clean = _resolve_clean_text(match_row)

        input_no_weights = strip_weight_tokens(input_clean)
        cat_no_weights = strip_weight_tokens(cat_clean)
        token_ratio = fuzz.token_sort_ratio(input_no_weights, cat_no_weights)
        is_fuzzy_bypass = token_ratio >= config.FUZZY_BYPASS_RATIO

        if is_fuzzy_bypass:
            score = max(score, 100.0)
            reasons.append(f"Whole-SKU Fuzzy Match ({round(token_ratio)}%)")

        in_flavors = parse_tag_set(input_flavors)
        catalog_flavors = parse_tag_set(match_row.get("flavor"))

        input_flavors_resolved = self._resolve_flavors(in_flavors)
        catalog_flavors_resolved = self._resolve_flavors(catalog_flavors)

        if not input_flavors_resolved and input_clean:
            input_flavors_resolved = self._resolve_flavors({input_clean})
        if not catalog_flavors_resolved and match_row.get("clean_text"):
            catalog_flavors_resolved = self._resolve_flavors({match_row["clean_text"]})

        unspecified_input_flavor = False
        if input_flavors_resolved and catalog_flavors_resolved:
            if input_flavors_resolved.isdisjoint(catalog_flavors_resolved):
                return (
                    -10.0,
                    "Rejected",
                    (
                        f"Flavor Conflict: {sorted(input_flavors_resolved)} vs {sorted(catalog_flavors_resolved)}"
                    ),
                )
        elif catalog_flavors_resolved and not input_flavors_resolved:
            is_fuzzy_bypass = False
            unspecified_input_flavor = True
            reasons.append(
                f"Flavor Mismatch: catalog has {sorted(catalog_flavors_resolved)}, input unspecified"
            )
        elif input_flavors_resolved and not catalog_flavors_resolved:
            score -= 0.10
            reasons.append(
                f"Flavor Mismatch: input has {sorted(input_flavors_resolved)}, catalog unspecified"
            )

        if predicted_basic_type:
            cand_basic_type = str(match_row.get("basic_type") or "").strip().lower()
            if cand_basic_type:
                if cand_basic_type == predicted_basic_type.strip().lower():
                    score += 0.10
                    reasons.append(f"Basic Type Match ({predicted_basic_type})")
                else:
                    is_fuzzy_bypass = False
                    pred_basic_type_lower = predicted_basic_type.strip().lower()
                    strong_lexical_match = (
                        pred_basic_type_lower not in input_no_weights
                        and len(cat_no_weights.split()) >= 2
                        and fuzz.token_set_ratio(input_no_weights, cat_no_weights) >= 85.0
                    )
                    if not strong_lexical_match:
                        score -= 0.15
                        reasons.append(
                            f"Basic Type Mismatch: catalog has '{cand_basic_type}' vs predicted '{predicted_basic_type}'"
                        )

        if unspecified_input_flavor:
            score = min(score, max(0.0, config.CONFIDENCE_THRESHOLD_HIGH - 0.05))

        status = (
            "High Confidence"
            if score >= config.CONFIDENCE_THRESHOLD_HIGH
            else (
                "Medium Confidence"
                if score > config.CONFIDENCE_THRESHOLD_MEDIUM
                else "Low / Rejected"
            )
        )

        if score == -10.0:
            prob_score = 0.0
        elif is_fuzzy_bypass or score >= 90.0:
            prob_score = min(1.0, score / 100.0)
        else:
            prob_score = float(round(min(1.0, max(0.0, score)), 4))

        return prob_score, status, "; ".join(reasons)

    def apply_logic_gates(
        self,
        input_clean: str,
        input_brands: set[str] | list[str] | None,
        input_flavors: set[str] | list[str] | None,
        match_row: dict,
        raw_ai_score: float,
        input_price: float,
        input_w_data: tuple,
        input_no_weights: str,
        domain: str = config.DOMAIN_MARKET,
        input_description: str = "",
        input_category: str = "",
        predicted_basic_type: str = "",
    ) -> tuple[float, str, str]:
        """Main entry point to apply logic gates based on domain."""
        if domain == config.DOMAIN_FOOD:
            return self.apply_food_logic_gates(
                input_clean,
                input_brands,
                input_flavors,
                match_row,
                raw_ai_score,
                input_price,
                input_description,
                predicted_basic_type=predicted_basic_type,
            )

        score = float(raw_ai_score)
        reasons = []
        in_brands = parse_tag_set(input_brands)
        in_flavors = parse_tag_set(input_flavors)
        cat_brands = parse_tag_set(match_row.get("brand"))
        cat_flavors = parse_tag_set(match_row.get("flavor"))
        cat_clean = _resolve_clean_text(match_row)
        raw_cat_w = match_row.get("weight_val")
        if isinstance(raw_cat_w, (tuple, list)) and len(raw_cat_w) >= 3:
            catalog_w_data = raw_cat_w
        elif cat_clean:
            catalog_w_data = extract_weight_feature(cat_clean)
        else:
            catalog_w_data = (None, None, None)
        input_w_data = (
            input_w_data
            if isinstance(input_w_data, (tuple, list)) and len(input_w_data) >= 3
            else (None, None, None)
        )
        cat_no_weights = match_row.get("clean_no_weights") or strip_weight_tokens(cat_clean)

        token_ratio = fuzz.token_sort_ratio(input_no_weights, cat_no_weights)
        is_fuzzy_bypass = token_ratio >= config.FUZZY_BYPASS_RATIO

        if not is_fuzzy_bypass:
            in_words = input_no_weights.split()
            cat_words = cat_no_weights.split()
            aligned_in = []
            for iw in in_words:
                matched_cw = iw
                for cw in cat_words:
                    if (
                        len(iw) >= 5
                        and len(cw) >= 5
                        and fuzz.ratio(iw, cw) >= config.FUZZY_BYPASS_TYPO_RATIO
                    ):
                        matched_cw = cw
                        break
                aligned_in.append(matched_cw)
            aligned_input_str = " ".join(aligned_in)
            typo_ratio = fuzz.token_sort_ratio(aligned_input_str, cat_no_weights)
            if typo_ratio >= config.FUZZY_BYPASS_RATIO:
                is_fuzzy_bypass = True
                token_ratio = typo_ratio

        if is_fuzzy_bypass:
            score = max(score, 100.0)
            reasons.append(f"Whole-SKU Fuzzy Match ({round(token_ratio)}%)")

        if (
            input_w_data
            and input_w_data[0] is not None
            and catalog_w_data
            and catalog_w_data[0] is not None
        ):
            _, _, in_type = input_w_data
            _, _, cat_type = catalog_w_data
            if in_type != cat_type:
                return -10.0, "Rejected", f"Physical Form Conflict: {in_type} vs {cat_type}"

        is_ic_input = config.IC_TRIGGER_KEYWORD in input_clean
        cat_g_keywords = str(match_row.get("generic_keywords") or "").lower()
        cat_categories = str(match_row.get("category") or "").lower()
        is_ic_catalog = any(
            config.IC_TRIGGER_KEYWORD in s for s in [cat_clean, cat_g_keywords, cat_categories]
        )

        if (
            (is_ic_input or is_ic_catalog)
            and input_w_data[0] is not None
            and catalog_w_data[0] is not None
        ):
            ic_type_input = classify_ice_cream_packaging(str(input_w_data[0]))
            ic_type_catalog = classify_ice_cream_packaging(str(catalog_w_data[0]))
            if ic_type_input and ic_type_catalog and ic_type_input != ic_type_catalog:
                return (
                    -10.0,
                    "Rejected",
                    f"Ice Cream Packaging Mismatch ({ic_type_input} vs {ic_type_catalog})",
                )

        if not is_fuzzy_bypass:
            brand_check = self.compare_entity_sets(
                in_brands, cat_brands, input_clean, cat_clean, "brand"
            )
            flavor_check = self.compare_entity_sets(
                in_flavors,
                cat_flavors,
                input_clean,
                cat_clean,
                "flavor",
            )

            if brand_check == "Conflict":
                return (
                    -10.0,
                    "Rejected",
                    f"Brand Conflict: {sorted(in_brands)} vs {sorted(cat_brands)}",
                )

            if flavor_check == "Conflict":
                return (
                    -10.0,
                    "Rejected",
                    f"Flavor Conflict: {sorted(in_flavors)} vs {sorted(cat_flavors)}",
                )

        weight_matched = False
        if input_w_data[0] is not None and catalog_w_data[0] is not None:
            in_val, cat_val = input_w_data[0], catalog_w_data[0]
            max_val = max(in_val, cat_val)
            if max_val == 0:
                score += 0.10
                reasons.append("Weight Match (0)")
                weight_matched = True
            else:
                diff_pct = abs(in_val - cat_val) / max_val * 100
                if diff_pct < 1.0:
                    text_ratio = fuzz.token_sort_ratio(input_no_weights, cat_no_weights)
                    if is_fuzzy_bypass or text_ratio >= config.FUZZY_BYPASS_TYPO_RATIO:
                        score += 0.10
                        reasons.append(f"Weight Match ({int(in_val)})")
                        weight_matched = True
                    else:
                        reasons.append(f"Weight Match ({int(in_val)}) [Low Text Sim]")
                elif diff_pct > 10.0:
                    reasons.append(f"Weight Mismatch ({int(in_val)} vs {int(cat_val)})")

        if score < 0.85 and weight_matched:
            try:
                p_input = float(input_price)
                p_catalog = clean_price_value(match_row.get("price"))
                p_catalog = float(p_catalog or 0.0)
                if p_input > 0 and p_catalog > 0:
                    if abs(p_input - p_catalog) <= 75:
                        score += 0.15
                        reasons.append(f"Price Match: {p_input} vs {p_catalog}")
                    else:
                        score -= 0.10
                        reasons.append(f"Price Mismatch: {p_input} vs {p_catalog}")
            except Exception:
                pass

        in_cat = str(input_category).strip().lower() if input_category else ""
        if in_cat and in_cat not in ("", "nan"):
            catalog_cat = str(match_row.get("category") or "").strip().lower()
            if catalog_cat and in_cat in catalog_cat:
                score += 0.05
                reasons.append("Category Match Bonus")

        if predicted_basic_type and not is_fuzzy_bypass:
            cand_basic_type = str(match_row.get("basic_type") or "").strip().lower()
            if cand_basic_type and predicted_basic_type.strip().lower() == cand_basic_type:
                b_check = self.compare_entity_sets(
                    in_brands, cat_brands, input_clean, cat_clean, "brand"
                )
                f_check = self.compare_entity_sets(
                    in_flavors, cat_flavors, input_clean, cat_clean, "flavor"
                )
                if b_check != "Conflict" and f_check != "Conflict":
                    score += 0.18
                    reasons.append(
                        f"Predicted Basic Type Alignment Boost (+0.18: {predicted_basic_type})"
                    )

        status = (
            "High Confidence"
            if score >= config.CONFIDENCE_THRESHOLD_HIGH
            else (
                "Medium Confidence"
                if score > config.CONFIDENCE_THRESHOLD_MEDIUM
                else "Low / Rejected"
            )
        )

        if score == -10.0:
            prob_score = 0.0
        elif is_fuzzy_bypass or score >= 90.0:
            prob_score = min(1.0, score / 100.0)
        else:
            prob_score = float(round(min(1.0, max(0.0, score)), 4))

        return prob_score, status, "; ".join(reasons)
