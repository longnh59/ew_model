-- SP-06 Migration 001 (DOWN / ROLLBACK): Gỡ sạch các bảng ops SP-06 theo đúng thứ tự khóa ngoại.
-- Giữ nguyên schema nền `config` và `metrics`.

DROP TABLE IF EXISTS ops.om_governance_audit;
DROP TABLE IF EXISTS ops.om_dead_letter_queue;
DROP TABLE IF EXISTS ops.notification_delivery;
DROP TABLE IF EXISTS ops.spm05_plan;
DROP TABLE IF EXISTS ops.spm05_incident;
DROP TABLE IF EXISTS ops.om_id_map;
DELETE FROM ops.schema_migrations WHERE version = '001_sp06';
