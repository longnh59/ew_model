-- SP-21.1 / SP-21.2 DOWN Migration (PostgreSQL 16): Restore unambiguous legacy 2-part asset_id rows across ALL tables and drop migration map.
DO $$
BEGIN
    IF to_regclass('spm05_monitor') IS NOT NULL THEN
        UPDATE spm05_monitor t
        SET asset_id = m.old_asset_id
        FROM sp21_asset_id_migration_map m
        WHERE t.asset_id = m.new_asset_id
          AND NOT EXISTS (SELECT 1 FROM sp21_om_asset_catalog c2 WHERE c2.asset_id = m.old_asset_id)
          AND (SELECT COUNT(*) FROM sp21_asset_id_migration_map m2 WHERE m2.old_asset_id = m.old_asset_id) = 1;
    END IF;
    IF to_regclass('spm05_incident') IS NOT NULL THEN
        UPDATE spm05_incident t
        SET asset_id = m.old_asset_id
        FROM sp21_asset_id_migration_map m
        WHERE t.asset_id = m.new_asset_id
          AND NOT EXISTS (SELECT 1 FROM sp21_om_asset_catalog c2 WHERE c2.asset_id = m.old_asset_id)
          AND (SELECT COUNT(*) FROM sp21_asset_id_migration_map m2 WHERE m2.old_asset_id = m.old_asset_id) = 1;
    END IF;
    IF to_regclass('spm05_plan') IS NOT NULL THEN
        UPDATE spm05_plan t
        SET asset_id = m.old_asset_id
        FROM sp21_asset_id_migration_map m
        WHERE t.asset_id = m.new_asset_id
          AND NOT EXISTS (SELECT 1 FROM sp21_om_asset_catalog c2 WHERE c2.asset_id = m.old_asset_id)
          AND (SELECT COUNT(*) FROM sp21_asset_id_migration_map m2 WHERE m2.old_asset_id = m.old_asset_id) = 1;
    END IF;
END $$;

UPDATE sp21_om_policy_rule
SET resource_scope_id = (
    SELECT m.old_asset_id FROM sp21_asset_id_migration_map m
    WHERE m.new_asset_id = sp21_om_policy_rule.resource_scope_id
    LIMIT 1
)
WHERE resource_scope_type = 'asset_id'
  AND EXISTS (
      SELECT 1 FROM sp21_asset_id_migration_map m
      WHERE m.new_asset_id = sp21_om_policy_rule.resource_scope_id
        AND NOT EXISTS (SELECT 1 FROM sp21_om_asset_catalog c2 WHERE c2.asset_id = m.old_asset_id)
        AND (SELECT COUNT(*) FROM sp21_asset_id_migration_map m2 WHERE m2.old_asset_id = m.old_asset_id) = 1
  );

UPDATE sp21_om_asset_catalog c
SET asset_id = m.old_asset_id
FROM sp21_asset_id_migration_map m
WHERE c.asset_id = m.new_asset_id
  AND NOT EXISTS (
      SELECT 1 FROM sp21_om_asset_catalog c2
      WHERE c2.asset_id = m.old_asset_id
  )
  AND (
      SELECT COUNT(*) FROM sp21_asset_id_migration_map m2
      WHERE m2.old_asset_id = m.old_asset_id
  ) = 1;

DROP INDEX IF EXISTS ix_sp21_aid_map_old;
DROP TABLE IF EXISTS sp21_asset_id_migration_map;
