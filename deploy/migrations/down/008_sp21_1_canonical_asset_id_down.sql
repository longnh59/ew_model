-- SP-21.1 DOWN Migration (PostgreSQL 16): Restore unambiguous legacy 2-part asset_id rows and drop migration map.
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
