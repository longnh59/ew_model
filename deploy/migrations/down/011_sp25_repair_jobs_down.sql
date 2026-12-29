-- SP-25 DOWN Migration (PostgreSQL 16). Mất lịch sử sửa dữ liệu nên không còn hoàn tác được từ giao diện; bảng sao lưu ewbk_* ở nguồn vẫn còn.
DELETE FROM sp22_db_connection_secret WHERE conn_id LIKE 'REPAIR:%';
DROP TABLE IF EXISTS sp25_repair_run;
DROP TABLE IF EXISTS sp25_repair_job;
