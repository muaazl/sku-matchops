"""Taxonomy description builders and catalog metadata co-occurrence mining helpers."""

from __future__ import annotations

import logging
from collections import Counter

import pandas as pd

from engine.core.config import (
    PRIMARY_DISH_TYPES,
    UMBRELLA_MINING_THRESHOLD,
    get_third_tag_col,
)

logger = logging.getLogger("matchops.preprocessing.taxonomy")

_REGION_DESCRIPTIONS: dict[str, str] = {
    "Sri Lankan": (
        "Sri Lankan traditional food including short eats, fish patty, chicken roll, "
        "kottu roti, rice and curry, string hoppers, pol sambol, hoppers, lamprais, "
        "pittu, wade, seeni sambol bun"
    ),
    "North Indian": (
        "North Indian cuisine including naan, butter chicken, biryani, paneer tikka, "
        "dal makhani, roti, tandoori chicken, chole bhature, aloo paratha, lassi, "
        "samosa, kebab"
    ),
    "South Indian": (
        "South Indian cuisine including dosa, idli, sambar, rasam, uttapam, vada, "
        "coconut chutney, pongal, tamarind rice, fish curry, appam, prawn masala"
    ),
    "Sri Lankan Chinese": (
        "Sri Lankan-style Chinese food including fried rice, chow mein, noodles, "
        "devilled chicken, devilled pork, sweet and sour, kottu, egg fried rice, "
        "wonton soup, spring rolls, devilled prawns"
    ),
    "Italian": (
        "Italian cuisine including pasta, pizza, risotto, lasagna, carbonara, "
        "bruschetta, tiramisu, gnocchi, minestrone, fettuccine, pesto, calzone"
    ),
    "Mediterranean": (
        "Mediterranean food including hummus, falafel, grilled fish, tabbouleh, "
        "pita bread, shawarma, moussaka, baklava, olive oil dishes, mezze, "
        "stuffed grape leaves, tzatziki"
    ),
    "French": (
        "French cuisine including croissant, baguette, quiche, crepe, eclair, "
        "french onion soup, coq au vin, ratatouille, profiterole, brioche, "
        "boeuf bourguignon, souffle"
    ),
    "Western": (
        "Western food including burger, sandwich, steak, grilled chicken, pasta, "
        "fish and chips, club sandwich, hot dog, caesar salad, mac and cheese, "
        "bacon egg roll, mashed potato"
    ),
    "Mongolian": (
        "Mongolian cuisine including Mongolian beef, Mongolian lamb, stir-fried noodles, "
        "tsuivan, buuz dumplings, khuushuur, grilled meat, meat stew, mutton soup, "
        "Mongolian barbecue, steamed buns"
    ),
    "Thai": (
        "Thai cuisine including pad thai, green curry, tom yum soup, massaman curry, "
        "thai fried rice, papaya salad, spring rolls, satay, mango sticky rice, "
        "red curry, thai basil chicken, coconut soup"
    ),
    "Mexican": (
        "Mexican food including tacos, burrito, nachos, quesadilla, enchilada, "
        "guacamole, salsa, fajita, churros, tamale, chilli con carne, tortilla"
    ),
    "Japanese": (
        "Japanese cuisine including sushi, sashimi, ramen, udon, miso soup, "
        "tempura, gyoza, teriyaki chicken, onigiri, katsu curry, edamame, yakitori"
    ),
    "Vietnamese": (
        "Vietnamese food including pho, banh mi, spring rolls, bun bo hue, "
        "vietnamese iced coffee, goi cuon, bun cha, com tam, banh xeo, "
        "lemongrass chicken, vermicelli noodles"
    ),
    "German": (
        "German food including bratwurst, sauerkraut, schnitzel, pretzels, "
        "black forest cake, strudel, rye bread, beef rouladen, potato dumpling, "
        "currywurst, sausage platter, sauerbraten"
    ),
    "Middle Eastern": (
        "Middle Eastern cuisine including shawarma, kebab, hummus, falafel, "
        "pita bread, baklava, moutabal, fattoush, manakeesh, kibbeh, "
        "lentil soup, grilled halloumi"
    ),
    "Chinese": (
        "Chinese cuisine including fried rice, noodles, dim sum, spring rolls, "
        "wonton, chow mein, peking duck, steamed buns, kung pao chicken, "
        "mapo tofu, hot pot, dumplings"
    ),
}


def build_taxonomy_descriptions(
    domain: str,
    dicts: dict[str, list[str]],
    basic_type_generic_keywords_map: dict[str, list[str]] | None = None,
    basic_type_third_tag_map: dict[str, str] | None = None,
) -> dict[str, dict]:
    """Builds semantic descriptions and overrides for Basic Type and Third-Tag classes."""
    basic_type_descriptions: dict[str, str] = {}
    for basic_type in dicts.get("basic_type", []):
        if basic_type_generic_keywords_map:
            keywords = basic_type_generic_keywords_map.get(basic_type, [])[:8]
            basic_type_descriptions[basic_type] = (
                f"{basic_type}: {', '.join(keywords)}" if keywords else basic_type
            )
        else:
            basic_type_descriptions[basic_type] = basic_type

    third_tag_descriptions: dict[str, str] = {}
    third_tag_key = "region" if domain == "food" else "category"
    for label in dicts.get(third_tag_key, []):
        if label:
            third_tag_descriptions[label] = _REGION_DESCRIPTIONS.get(label, label)

    return {
        "basic_type_descriptions": basic_type_descriptions,
        "third_tag_descriptions": third_tag_descriptions,
        "third_tag_overrides": basic_type_third_tag_map or {},
        "basic_type_to_generic_keywords_umbrella": {},
        "basic_type_generic_keywords_map": basic_type_generic_keywords_map or {},
    }


def find_matching_column(df: pd.DataFrame, candidates: list[str]) -> str | None:
    """Finds the first matching column name from candidates, ignoring case and whitespace."""
    if df is None or df.empty:
        return None
    col_map = {str(c).strip().lower(): c for c in df.columns}
    for cand in candidates:
        cand_key = str(cand).strip().lower()
        if cand_key in col_map:
            return col_map[cand_key]
    return None


def _extract_clean_tag_columns(cat_df: pd.DataFrame, *cols: str) -> pd.DataFrame:
    """Extracts selected tag columns with nulls normalized to empty strings."""
    return cat_df[list(cols)].astype("string").fillna("").astype(str)


def build_basic_type_third_tag_map(cat_df: pd.DataFrame, domain: str) -> dict[str, str]:
    """Mines the catalog to discover the most frequent Region/Category for each Basic Type."""
    if cat_df.empty:
        return {}

    basic_type_col = "basic_type" if "basic_type" in cat_df.columns else None
    if not basic_type_col:
        return {}

    target_name = get_third_tag_col(domain)
    target_col = target_name if target_name in cat_df.columns else None
    if not target_col:
        return {}

    try:
        df = _extract_clean_tag_columns(cat_df, basic_type_col, target_col)
        df = df[(df[basic_type_col].str.strip() != "") & (df[target_col].str.strip() != "")].copy()

        basic_type_map: dict[str, str] = {}
        for basic_type, group in df.groupby(basic_type_col):
            basic_type_clean = str(basic_type).strip()
            if not basic_type_clean:
                continue
            most_common = str(group[target_col].value_counts().idxmax()).strip()
            if most_common:
                basic_type_map[basic_type_clean] = most_common

        logger.info(
            f"[TAXONOMY] Mined {len(basic_type_map)} basic_type->{target_col.capitalize()} overrides from catalog."
        )
        return basic_type_map
    except Exception as e:
        logger.error(f"build_basic_type_third_tag_map failed: {e}")
        return {}


def build_umbrella_generic_keywords_map(
    cat_df: pd.DataFrame, threshold: float = UMBRELLA_MINING_THRESHOLD
) -> dict[str, list[str]]:
    """Mines the catalog to discover generic_keywords tags that reliably co-occur with specific basic_types."""
    if cat_df.empty:
        return {}

    basic_type_col = "basic_type" if "basic_type" in cat_df.columns else None
    generic_keywords_col = "generic_keywords" if "generic_keywords" in cat_df.columns else None
    if not basic_type_col or not generic_keywords_col:
        return {}

    try:
        df = _extract_clean_tag_columns(cat_df, basic_type_col, generic_keywords_col)
        df = df[
            (df[basic_type_col].str.strip() != "") & (df[generic_keywords_col].str.strip() != "")
        ].copy()

        umbrella: dict[str, list[str]] = {}
        for basic_type, group in df.groupby(basic_type_col):
            basic_type_clean = str(basic_type).strip()
            n = len(group)
            if n < 5:
                continue

            tag_counts: Counter[str] = Counter()
            for tags_str in group[generic_keywords_col]:
                for tag in str(tags_str).split(","):
                    tag_clean = tag.strip()
                    if tag_clean:
                        tag_counts[tag_clean] += 1

            common = [tag for tag, cnt in tag_counts.items() if cnt / n >= threshold]
            common.sort(key=lambda t: -tag_counts[t])
            if common:
                umbrella[basic_type_clean] = common

        logger.info(f"[TAXONOMY] Mined {len(umbrella)} umbrella mappings from {len(df)} rows.")
        return umbrella
    except Exception as e:
        logger.error(f"build_umbrella_generic_keywords_map failed: {e}")
        return {}


def check_conflicting_dish_tag(tag: str, basic_type: str) -> bool:
    """Returns True if `tag` represents a conflicting primary dish type for `basic_type`."""
    tag_lower = str(tag or "").lower().strip()
    basic_type_lower = str(basic_type or "").lower().strip()
    if not basic_type_lower or not tag_lower:
        return False
    if tag_lower == basic_type_lower or tag_lower.endswith(basic_type_lower):
        return False

    curr_dish = None
    for dish in PRIMARY_DISH_TYPES:
        if basic_type_lower == dish or basic_type_lower.endswith(dish):
            curr_dish = dish
            break
    if not curr_dish:
        return False

    for other_dish in PRIMARY_DISH_TYPES:
        if other_dish != curr_dish and not basic_type_lower.endswith(other_dish):
            if tag_lower == other_dish or tag_lower.endswith(" " + other_dish):
                return True
    return False


def augment_basic_type_generic_keywords_map(
    cat_df: pd.DataFrame,
    basic_type_generic_keywords_map: dict[str, list[str]],
    generic_keywords_dict_list: list[str],
) -> dict[str, list[str]]:
    """Augments the basic_type->generic_keywords map using catalog co-occurrences, filtering conflicting dish types."""
    if cat_df.empty:
        return basic_type_generic_keywords_map

    basic_type_col = "basic_type" if "basic_type" in cat_df.columns else None
    generic_keywords_col = "generic_keywords" if "generic_keywords" in cat_df.columns else None
    if not basic_type_col or not generic_keywords_col:
        return basic_type_generic_keywords_map

    generic_keywords_set = {k.strip().lower(): k.strip() for k in generic_keywords_dict_list}
    augmented = {k: list(v) for k, v in basic_type_generic_keywords_map.items()}

    try:
        df = _extract_clean_tag_columns(cat_df, basic_type_col, generic_keywords_col)
        for basic_type, group in df.groupby(basic_type_col):
            basic_type_stripped = str(basic_type).strip()
            if not basic_type_stripped:
                continue

            basic_type_lower = basic_type_stripped.lower()
            current_kws_lower = {kw.lower() for kw in augmented.get(basic_type_stripped, [])}
            current_list = augmented.setdefault(basic_type_stripped, [])

            for tags_str in group[generic_keywords_col]:
                for tag in str(tags_str).split(","):
                    tag_stripped = tag.strip()
                    if not tag_stripped:
                        continue
                    tag_lower = tag_stripped.lower()
                    if check_conflicting_dish_tag(tag_lower, basic_type_lower):
                        continue
                    if tag_lower in generic_keywords_set and tag_lower not in current_kws_lower:
                        current_list.append(generic_keywords_set[tag_lower])
                        current_kws_lower.add(tag_lower)

        logger.info("[TAXONOMY] Augmented basic_type->generic_keywords map with catalog co-occurrences.")
    except Exception as e:
        logger.error(f"augment_basic_type_generic_keywords_map failed: {e}")

    return augmented
