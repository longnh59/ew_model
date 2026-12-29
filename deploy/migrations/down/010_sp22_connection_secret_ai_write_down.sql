-- SP-22 DOWN Migration (PostgreSQL 16). Xóa mật khẩu kết nối đã mã hóa: sau khi quay lui phải nhập lại mật khẩu hoặc dùng biến môi trường.
DROP TABLE IF EXISTS sp22_ai_write_request;
DROP TABLE IF EXISTS sp22_db_connection_secret;
