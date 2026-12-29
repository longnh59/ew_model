-- SP-21.1 / SP-21.2 UP Migration (PostgreSQL 16): Canonical asset_id (om_instance:entity_type:om_entity_id).
-- initdb-safe: spm05_* chỉ được cập nhật bên trong DO $$ khi bảng đã tồn tại.
-- ANSI SQL tương thích cả SQLite shim (test_f81) lẫn PostgreSQL 16 thật.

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

UPDATE sp21_om_policy_rule
SET resource_scope_id = (
    SELECT m.new_asset_id FROM sp21_asset_id_migration_map m
    WHERE m.old_asset_id = sp21_om_policy_rule.resource_scope_id
    LIMIT 1
)
WHERE resource_scope_type = 'asset_id'
  AND (
      SELECT COUNT(*) FROM sp21_asset_id_migration_map m2
      WHERE m2.old_asset_id = sp21_om_policy_rule.resource_scope_id
  ) = 1;

DO $$
BEGIN
    IF to_regclass('spm05_monitor') IS NOT NULL THEN
        UPDATE spm05_monitor t
        SET asset_id = m.new_asset_id
        FROM sp21_asset_id_migration_map m
        WHERE t.asset_id = m.old_asset_id
          AND (SELECT COUNT(*) FROM sp21_asset_id_migration_map m2 WHERE m2.old_asset_id = m.old_asset_id) = 1;
    END IF;
    IF to_regclass('spm05_incident') IS NOT NULL THEN
        UPDATE spm05_incident t
        SET asset_id = m.new_asset_id
        FROM sp21_asset_id_migration_map m
        WHERE t.asset_id = m.old_asset_id
          AND (SELECT COUNT(*) FROM sp21_asset_id_migration_map m2 WHERE m2.old_asset_id = m.old_asset_id) = 1;
    END IF;
    IF to_regclass('spm05_plan') IS NOT NULL THEN
        UPDATE spm05_plan t
        SET asset_id = m.new_asset_id
        FROM sp21_asset_id_migration_map m
        WHERE t.asset_id = m.old_asset_id
          AND (SELECT COUNT(*) FROM sp21_asset_id_migration_map m2 WHERE m2.old_asset_id = m.old_asset_id) = 1;
    END IF;
END $$;
