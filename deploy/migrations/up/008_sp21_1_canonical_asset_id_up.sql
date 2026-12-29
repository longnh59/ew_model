-- SP-21.1 UP Migration (PostgreSQL 16): Canonical asset_id (om_instance:entity_type:om_entity_id).
-- initdb-safe: chỉ thao tác trên bảng sp21_*, không tham chiếu spm05_*.

CREATE TABLE IF NOT EXISTS sp21_asset_id_migration_map (
    new_asset_id TEXT PRIMARY KEY,
    old_asset_id TEXT NOT NULL,
    om_instance TEXT NOT NULL,
    om_entity_type TEXT NOT NULL,
    om_entity_id TEXT NOT NULL,
    migrated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sp21_aid_map_old ON sp21_asset_id_migration_map(old_asset_id, om_instance);

INSERT INTO sp21_asset_id_migration_map (
    new_asset_id, old_asset_id, om_instance, om_entity_type, om_entity_id, migrated_at
)
SELECT
    c.om_instance || ':' || c.om_entity_type || ':' || c.om_entity_id,
    c.asset_id,
    c.om_instance,
    c.om_entity_type,
    c.om_entity_id,
    CAST(CURRENT_TIMESTAMP AS TEXT)
FROM sp21_om_asset_catalog c
WHERE c.asset_id = c.om_entity_type || ':' || c.om_entity_id
  AND NOT EXISTS (
      SELECT 1 FROM sp21_om_asset_catalog c2
      WHERE c2.asset_id = c.om_instance || ':' || c.om_entity_type || ':' || c.om_entity_id
  )
ON CONFLICT (new_asset_id) DO NOTHING;

UPDATE sp21_om_asset_catalog
SET asset_id = sp21_om_asset_catalog.om_instance || ':' || sp21_om_asset_catalog.om_entity_type || ':' || sp21_om_asset_catalog.om_entity_id
WHERE sp21_om_asset_catalog.asset_id = sp21_om_asset_catalog.om_entity_type || ':' || sp21_om_asset_catalog.om_entity_id
  AND NOT EXISTS (
      SELECT 1 FROM sp21_om_asset_catalog c2
      WHERE c2.asset_id = sp21_om_asset_catalog.om_instance || ':' || sp21_om_asset_catalog.om_entity_type || ':' || sp21_om_asset_catalog.om_entity_id
  );
