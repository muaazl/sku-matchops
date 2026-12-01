"""Database schema initialization, table verification, and health check queries."""

import logging

from sqlalchemy import inspect, text

from backend.core.database import get_engine
from backend.models import metadata

logger = logging.getLogger("matchops.repositories.db_init")


def _migrate_legacy_columns(engine) -> None:
    """Idempotently upgrades pre-standardization tables to canonical lowercase `snake_case` columns."""
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    with engine.begin() as conn:
        if "catalog_items" in existing_tables:
            cols = {c["name"] for c in inspector.get_columns("catalog_items")}
            if "basictype" in cols and "basic_type" not in cols:
                conn.execute(
                    text("ALTER TABLE catalog_items RENAME COLUMN basictype TO basic_type")
                )
            if "db_uid" not in cols:
                conn.execute(text("ALTER TABLE catalog_items ADD COLUMN db_uid TEXT"))
            if "seller_category" not in cols:
                conn.execute(text("ALTER TABLE catalog_items ADD COLUMN seller_category TEXT"))
            if "entities_json" in cols:
                conn.execute(text("ALTER TABLE catalog_items DROP COLUMN entities_json"))

        if (
            "bt_gk_map" in existing_tables
            and "basic_type_generic_keywords_map" not in existing_tables
        ):
            cols = {c["name"] for c in inspector.get_columns("bt_gk_map")}
            conn.execute(text("DROP INDEX IF EXISTS idx_bt_gk_map_domain"))
            conn.execute(text("DROP INDEX IF EXISTS idx_bt_gk_map_count"))
            if "basictype" in cols and "basic_type" not in cols:
                conn.execute(text("ALTER TABLE bt_gk_map RENAME COLUMN basictype TO basic_type"))
            if "gk_count" in cols and "generic_keywords_count" not in cols:
                conn.execute(
                    text("ALTER TABLE bt_gk_map RENAME COLUMN gk_count TO generic_keywords_count")
                )
            conn.execute(text("ALTER TABLE bt_gk_map RENAME TO basic_type_generic_keywords_map"))
            conn.execute(
                text(
                    "ALTER SEQUENCE IF EXISTS bt_gk_map_id_seq "
                    "RENAME TO basic_type_generic_keywords_map_id_seq"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_basic_type_generic_keywords_map_domain "
                    "ON basic_type_generic_keywords_map (domain, basic_type)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS idx_basic_type_generic_keywords_map_count "
                    "ON basic_type_generic_keywords_map (domain, catalog_count)"
                )
            )
        elif "basic_type_generic_keywords_map" in existing_tables:
            cols = {c["name"] for c in inspector.get_columns("basic_type_generic_keywords_map")}
            if "basictype" in cols and "basic_type" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE basic_type_generic_keywords_map RENAME COLUMN basictype TO basic_type"
                    )
                )
            if "gk_count" in cols and "generic_keywords_count" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE basic_type_generic_keywords_map "
                        "RENAME COLUMN gk_count TO generic_keywords_count"
                    )
                )

        if "classifier_dictionaries" in existing_tables:
            conn.execute(
                text("UPDATE classifier_dictionaries SET tag_type = 'basic_type' WHERE tag_type = 'bt'")
            )
            conn.execute(
                text(
                    "UPDATE classifier_dictionaries SET tag_type = 'generic_keywords' WHERE tag_type = 'gk'"
                )
            )

        if "conditions" in existing_tables:
            conn.execute(
                text("UPDATE conditions SET condition_type = 'basic_type_is' WHERE condition_type = 'bt_is'")
            )
            conn.execute(
                text(
                    "UPDATE conditions SET condition_type = 'generic_keywords_contains' "
                    "WHERE condition_type = 'gk_contains'"
                )
            )

        if "actions" in existing_tables:
            conn.execute(
                text("UPDATE actions SET action_type = 'set_basic_type' WHERE action_type = 'set_bt'")
            )
            conn.execute(
                text(
                    "UPDATE actions SET action_type = 'add_generic_keyword' WHERE action_type = 'add_gk'"
                )
            )
            conn.execute(
                text(
                    "UPDATE actions SET action_type = 'remove_generic_keyword' WHERE action_type = 'remove_gk'"
                )
            )

        if "processed_skus" in existing_tables:
            cols = {c["name"] for c in inspector.get_columns("processed_skus")}
            renames = (
                ("bt", "basic_type"),
                ("gk_json", "generic_keywords"),
                ("flavor_extraction", "extracted_flavors"),
                ("brand_extraction", "extracted_brands"),
                ("rules_applied_json", "rules_applied"),
                ("bt_confidence", "basic_type_confidence"),
                ("gk_confidence", "generic_keywords_confidence"),
            )
            renamed_any = False
            for old_col, new_col in renames:
                if old_col in cols and new_col not in cols:
                    if not renamed_any:
                        conn.execute(text("DROP INDEX IF EXISTS idx_processed_skus_stats"))
                        conn.execute(text("DROP INDEX IF EXISTS idx_processed_skus_search_trgm"))
                        renamed_any = True
                    conn.execute(
                        text(f"ALTER TABLE processed_skus RENAME COLUMN {old_col} TO {new_col}")
                    )


def initialize_database_schema() -> None:
    """Initializes PostgreSQL extensions, ORM tables, schema migrations, and sequential ID sequences."""
    engine = get_engine()
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm;"))

        _migrate_legacy_columns(engine)
        # Idempotently create any missing tables and indexes
        metadata.create_all(engine)

        with engine.begin() as conn:
            for seq, table, col in (
                ("jobs_id_seq", "jobs", "id"),
                ("rules_id_seq", "rules", "rule_id"),
            ):
                conn.execute(text(f"CREATE SEQUENCE IF NOT EXISTS {seq}"))
                conn.execute(
                    text(
                        f"SELECT setval('{seq}', "
                        f"GREATEST(COALESCE((SELECT MAX(CAST({col} AS BIGINT)) FROM {table} WHERE {col} ~ '^[0-9]+$'), 0), 1), "
                        f"EXISTS(SELECT 1 FROM {table} WHERE {col} ~ '^[0-9]+$'))"
                    )
                )
        logger.info("Database schema, tables, and sequences are fully initialized.")
    except Exception as e:
        logger.error(f"Failed to initialize database schema: {e}")
        raise


def verify_required_tables() -> None:
    """Verifies that all declared model tables exist in PostgreSQL."""
    existing_tables = set(inspect(get_engine()).get_table_names())
    missing_tables = sorted(set(metadata.tables.keys()) - existing_tables)
    if missing_tables:
        raise RuntimeError(f"Missing required PostgreSQL tables: {', '.join(missing_tables)}")


def check_database_health() -> bool:
    """Executes a lightweight connectivity probe against PostgreSQL."""
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
