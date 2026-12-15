"""Định nghĩa & bộ nạp dữ liệu cho 5 domain mở rộng (Y tế/BHYT, Dân cư, Thuế/HĐĐT, Ngân hàng, Giáo dục).

Mỗi domain gồm 3 bảng tạo thành lineage 3 tầng (src/raw -> stg/core -> rpt), ánh xạ tới 1 dialect CSDL
tương ứng trong `dq_ew/db_adapters.py`, và thu chỉ số qua SQL push-down trên kho SQLite cục bộ.
"""
import json
import random
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
ROOT = LAB_DIR.parent
for _p in (str(ROOT / "dq_ew"), str(LAB_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import asset_spec
import db_adapters
import engine
import scheduler

TZ = "+07:00"

DOMAINS = {
    "an_sinh": {
        "domain_id": "an_sinh",
        "label": "An sinh xã hội (Mặc định)",
        "db_type": "mysql_singlestore",
        "conn_id": "conn_singlestore_ansinh",
        "description": "Kho Trợ giúp xã hội 6 tầng lineage (12 bảng + _engine, 54 monitor nền).",
    },
    "y_te": {
        "domain_id": "y_te",
        "label": "Y tế / BHYT",
        "db_type": "postgresql",
        "conn_id": "conn_pg_yte",
        "description": "Khám chữa bệnh & thanh toán BHYT theo tuyến bệnh viện.",
        "segment_sets": {"tuyen_bv": ["Trung ương", "Tỉnh", "Huyện", "Xã", "Tư nhân"]},
        "tables": [
            {"table_name": "yte_kcb_raw", "tier_override": "", "c_downstream_user": 3, "c_data_type": 3, "c_deadline": 3, "c_downstream_count": 2, "c_usage": 2, "regulator": 1, "core": 1, "upstream": "", "owner": "owner_yte", "deadline": "04:15"},
            {"table_name": "yte_thanhtoan_bhyt", "tier_override": "", "c_downstream_user": 3, "c_data_type": 3, "c_deadline": 2, "c_downstream_count": 2, "c_usage": 2, "regulator": 0, "core": 1, "upstream": "yte_kcb_raw", "owner": "owner_yte", "deadline": "04:45"},
            {"table_name": "yte_rpt_tuyen_ngay", "tier_override": "", "c_downstream_user": 3, "c_data_type": 2, "c_deadline": 3, "c_downstream_count": 0, "c_usage": 3, "regulator": 1, "core": 0, "upstream": "yte_thanhtoan_bhyt", "owner": "owner_yte_bi", "deadline": "05:30"},
        ],
        "monitors": [
            {"monitor_id": "YTE.kcb.rows", "met_id": "MET-01", "alert_codes": "VO-01|LW-01", "table_name": "yte_kcb_raw", "column_name": "", "metric": "rows_inserted", "segment_key": "", "method": "HOLT_WINTERS", "seasonality": "dow", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {"season_len": 7, "alpha": 0.3, "beta": 0.1, "gamma": 0.2}},
            {"monitor_id": "YTE.kcb.tuyen_bv", "met_id": "MET-04", "alert_codes": "VO-03|LW-02", "table_name": "yte_kcb_raw", "column_name": "tuyen_bv", "metric": "segment_row_count", "segment_key": "*", "method": "MAD", "seasonality": "dow", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {"segment_set": "tuyen_bv", "k_fail": 4.2}},
            {"monitor_id": "YTE.kcb.ma_the_null", "met_id": "MET-10", "alert_codes": "DI-01|LW-06", "table_name": "yte_kcb_raw", "column_name": "ma_the_bhyt", "metric": "null_rate", "segment_key": "", "method": "MAD", "seasonality": "dow", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {}},
            {"monitor_id": "YTE.tt.dup_malk", "met_id": "MET-15", "alert_codes": "DQ-03", "table_name": "yte_thanhtoan_bhyt", "column_name": "ma_lk", "metric": "duplicate_count", "segment_key": "", "method": "RULE", "seasonality": "none", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {"op": "gt", "fail": 0}},
            {"monitor_id": "YTE.rpt.chiphi_mean", "met_id": "MET-12", "alert_codes": "DI-03", "table_name": "yte_rpt_tuyen_ngay", "column_name": "chi_phi_bhyt", "metric": "numeric_profile", "segment_key": "mean", "method": "MAD", "seasonality": "dow", "severity": "Trung bình", "tiers": "1|2", "consecutive_n": "", "params": {}},
        ],
        "specs": {
            "yte_kcb_raw": {"schema": "yte", "partition_column": "ngay_du_lieu", "key_column": "ma_lk", "segment_columns": {"tuyen_bv": "tuyen_bv"}, "null_columns": ["ma_the_bhyt"], "numeric_columns": ["chi_phi_bhyt"]},
            "yte_thanhtoan_bhyt": {"schema": "yte", "partition_column": "ngay_du_lieu", "key_column": "ma_lk", "null_columns": ["ma_the_bhyt"], "numeric_columns": ["chi_phi_bhyt"]},
            "yte_rpt_tuyen_ngay": {"schema": "yte", "partition_column": "ngay_du_lieu", "numeric_columns": ["chi_phi_bhyt"]},
        },
    },
    "dan_cu": {
        "domain_id": "dan_cu",
        "label": "Dân cư",
        "db_type": "oracle",
        "conn_id": "conn_oracle_dancu",
        "description": "Hộ khẩu, biến động nhân khẩu & trường đồng bộ CSDL Quốc gia.",
        "segment_sets": {"loai_biendong": ["Khai sinh", "Khai tử", "Chuyển đi", "Chuyển đến", "Tạm trú"]},
        "tables": [
            {"table_name": "dc_hokhau_src", "tier_override": "", "c_downstream_user": 3, "c_data_type": 3, "c_deadline": 3, "c_downstream_count": 2, "c_usage": 2, "regulator": 1, "core": 1, "upstream": "", "owner": "owner_dancu", "deadline": "04:00"},
            {"table_name": "dc_biendong_nhankhau", "tier_override": "", "c_downstream_user": 3, "c_data_type": 3, "c_deadline": 2, "c_downstream_count": 2, "c_usage": 2, "regulator": 0, "core": 1, "upstream": "dc_hokhau_src", "owner": "owner_dancu", "deadline": "04:40"},
            {"table_name": "dc_rpt_danso_tinh", "tier_override": "", "c_downstream_user": 3, "c_data_type": 2, "c_deadline": 3, "c_downstream_count": 0, "c_usage": 3, "regulator": 1, "core": 0, "upstream": "dc_biendong_nhankhau", "owner": "owner_dancu_bi", "deadline": "05:15"},
        ],
        "monitors": [
            {"monitor_id": "DC.hk.rows", "met_id": "MET-01", "alert_codes": "VO-01", "table_name": "dc_hokhau_src", "column_name": "", "metric": "rows_inserted", "segment_key": "", "method": "MAD", "seasonality": "dow", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {}},
            {"monitor_id": "DC.hk.biendong_seg", "met_id": "MET-04", "alert_codes": "VO-03|LW-02", "table_name": "dc_hokhau_src", "column_name": "loai_biendong", "metric": "segment_row_count", "segment_key": "*", "method": "MAD", "seasonality": "dow", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {"segment_set": "loai_biendong", "k_fail": 4.2}},
            {"monitor_id": "DC.hk.cccd_null", "met_id": "MET-10", "alert_codes": "DI-01", "table_name": "dc_hokhau_src", "column_name": "so_cccd", "metric": "null_rate", "segment_key": "", "method": "MAD", "seasonality": "dow", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {}},
            {"monitor_id": "DC.bd.dup_id", "met_id": "MET-15", "alert_codes": "DQ-03", "table_name": "dc_biendong_nhankhau", "column_name": "id_biendong", "metric": "duplicate_count", "segment_key": "", "method": "RULE", "seasonality": "none", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {"op": "gt", "fail": 0}},
            {"monitor_id": "DC.rpt.sync_event", "met_id": "MET-14", "alert_codes": "RULE-49|SYNC-EVENT", "table_name": "dc_rpt_danso_tinh", "column_name": "sukien", "metric": "rule_fail_rate", "segment_key": "SYNC-EVENT", "method": "RULE", "seasonality": "none", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {"op": "gt", "fail": 0}},
        ],
        "specs": {
            "dc_hokhau_src": {"schema": "DC_CORE", "partition_column": "ngay_du_lieu", "key_column": "id_biendong", "segment_columns": {"loai_biendong": "loai_biendong"}, "null_columns": ["so_cccd"]},
            "dc_biendong_nhankhau": {"schema": "DC_CORE", "partition_column": "ngay_du_lieu", "key_column": "id_biendong", "null_columns": ["so_cccd"]},
            "dc_rpt_danso_tinh": {"schema": "DC_CORE", "partition_column": "ngay_du_lieu", "sync_fields": {"id_col": "id_biendong", "event_col": "sukien", "version_col": "phienban", "ts_col": "thoigian_capnhat", "date_col": "ngay_du_lieu"}},
        },
    },
    "thue": {
        "domain_id": "thue",
        "label": "Thuế / HĐĐT",
        "db_type": "clickhouse",
        "conn_id": "conn_clickhouse_thue",
        "description": "Hóa đơn điện tử, tờ khai & tổng hợp thu ngân sách theo Cục Thuế.",
        "segment_sets": {"cuc_thue": ["CT Hà Nội", "CT TP HCM", "CT Đà Nẵng", "CT Hải Phòng", "CT Cần Thơ", "CT Bắc Ninh"]},
        "tables": [
            {"table_name": "thue_hddt_raw", "tier_override": "", "c_downstream_user": 3, "c_data_type": 3, "c_deadline": 3, "c_downstream_count": 2, "c_usage": 3, "regulator": 1, "core": 1, "upstream": "", "owner": "owner_thue", "deadline": "04:30"},
            {"table_name": "thue_tokhai_stg", "tier_override": "", "c_downstream_user": 3, "c_data_type": 3, "c_deadline": 2, "c_downstream_count": 2, "c_usage": 2, "regulator": 0, "core": 1, "upstream": "thue_hddt_raw", "owner": "owner_thue", "deadline": "05:00"},
            {"table_name": "thue_rpt_thu_ngay", "tier_override": "", "c_downstream_user": 3, "c_data_type": 2, "c_deadline": 3, "c_downstream_count": 0, "c_usage": 3, "regulator": 1, "core": 0, "upstream": "thue_tokhai_stg", "owner": "owner_thue_bi", "deadline": "05:45"},
        ],
        "monitors": [
            {"monitor_id": "THUE.hddt.rows", "met_id": "MET-01", "alert_codes": "VO-01|LW-01", "table_name": "thue_hddt_raw", "column_name": "", "metric": "rows_inserted", "segment_key": "", "method": "HOLT_WINTERS", "seasonality": "dow", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {"season_len": 7, "alpha": 0.3, "beta": 0.1, "gamma": 0.2}},
            {"monitor_id": "THUE.hddt.cuc_thue", "met_id": "MET-04", "alert_codes": "VO-03|LW-02", "table_name": "thue_hddt_raw", "column_name": "cuc_thue", "metric": "segment_row_count", "segment_key": "*", "method": "MAD", "seasonality": "dow", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {"segment_set": "cuc_thue", "k_fail": 4.2}},
            {"monitor_id": "THUE.hddt.mst_null", "met_id": "MET-10", "alert_codes": "DI-01", "table_name": "thue_hddt_raw", "column_name": "ma_so_thue", "metric": "null_rate", "segment_key": "", "method": "MAD", "seasonality": "dow", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {}},
            {"monitor_id": "THUE.tk.dup_hd", "met_id": "MET-15", "alert_codes": "DQ-03", "table_name": "thue_tokhai_stg", "column_name": "so_hoadon", "metric": "duplicate_count", "segment_key": "", "method": "RULE", "seasonality": "none", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {"op": "gt", "fail": 0}},
            {"monitor_id": "THUE.rpt.tienthue_mean", "met_id": "MET-12", "alert_codes": "DI-03", "table_name": "thue_rpt_thu_ngay", "column_name": "tien_thue", "metric": "numeric_profile", "segment_key": "mean", "method": "MAD", "seasonality": "dow", "severity": "Trung bình", "tiers": "1|2", "consecutive_n": "", "params": {}},
        ],
        "specs": {
            "thue_hddt_raw": {"schema": "thue", "partition_column": "ngay_du_lieu", "key_column": "so_hoadon", "segment_columns": {"cuc_thue": "cuc_thue"}, "null_columns": ["ma_so_thue"], "numeric_columns": ["tien_thue"]},
            "thue_tokhai_stg": {"schema": "thue", "partition_column": "ngay_du_lieu", "key_column": "so_hoadon", "numeric_columns": ["tien_thue"]},
            "thue_rpt_thu_ngay": {"schema": "thue", "partition_column": "ngay_du_lieu", "numeric_columns": ["tien_thue"]},
        },
    },
    "ngan_hang": {
        "domain_id": "ngan_hang",
        "label": "Ngân hàng / Thanh toán",
        "db_type": "sqlserver",
        "conn_id": "conn_sqlserver_nganhang",
        "description": "Giao dịch ví, chuyển mạch NAPAS247/QRPay & đối soát NHNN.",
        "segment_sets": {"kenh_tt": ["NAPAS247", "QRPay", "Ví điện tử", "Thẻ nội địa", "Chuyển khoản IB"]},
        "tables": [
            {"table_name": "nh_giaodich_vi", "tier_override": "", "c_downstream_user": 3, "c_data_type": 3, "c_deadline": 3, "c_downstream_count": 2, "c_usage": 3, "regulator": 1, "core": 1, "upstream": "", "owner": "owner_nh", "deadline": "03:30"},
            {"table_name": "nh_doisoat_nhnn", "tier_override": "", "c_downstream_user": 3, "c_data_type": 3, "c_deadline": 3, "c_downstream_count": 1, "c_usage": 2, "regulator": 1, "core": 1, "upstream": "nh_giaodich_vi", "owner": "owner_nh", "deadline": "04:15"},
            {"table_name": "nh_rpt_thanhtoan_ngay", "tier_override": "", "c_downstream_user": 3, "c_data_type": 2, "c_deadline": 3, "c_downstream_count": 0, "c_usage": 3, "regulator": 1, "core": 0, "upstream": "nh_doisoat_nhnn", "owner": "owner_nh_bi", "deadline": "05:00"},
        ],
        "monitors": [
            {"monitor_id": "NH.vi.rows", "met_id": "MET-01", "alert_codes": "VO-01|LW-01", "table_name": "nh_giaodich_vi", "column_name": "", "metric": "rows_inserted", "segment_key": "", "method": "HOLT_WINTERS", "seasonality": "dow", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {"season_len": 7, "alpha": 0.3, "beta": 0.1, "gamma": 0.2}},
            {"monitor_id": "NH.vi.kenh_tt", "met_id": "MET-04", "alert_codes": "VO-03|LW-02", "table_name": "nh_giaodich_vi", "column_name": "kenh_tt", "metric": "segment_row_count", "segment_key": "*", "method": "MAD", "seasonality": "dow", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {"segment_set": "kenh_tt", "k_fail": 4.2}},
            {"monitor_id": "NH.vi.magd_null", "met_id": "MET-10", "alert_codes": "DI-01", "table_name": "nh_giaodich_vi", "column_name": "ma_gd", "metric": "null_rate", "segment_key": "", "method": "MAD", "seasonality": "dow", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {}},
            {"monitor_id": "NH.ds.dup_magd", "met_id": "MET-15", "alert_codes": "DQ-03", "table_name": "nh_doisoat_nhnn", "column_name": "ma_gd", "metric": "duplicate_count", "segment_key": "", "method": "RULE", "seasonality": "none", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {"op": "gt", "fail": 0}},
            {"monitor_id": "NH.rpt.sotien_mean", "met_id": "MET-12", "alert_codes": "DI-03", "table_name": "nh_rpt_thanhtoan_ngay", "column_name": "so_tien_gd", "metric": "numeric_profile", "segment_key": "mean", "method": "MAD", "seasonality": "dow", "severity": "Trung bình", "tiers": "1|2", "consecutive_n": "", "params": {}},
        ],
        "specs": {
            "nh_giaodich_vi": {"schema": "dbo", "partition_column": "ngay_du_lieu", "key_column": "ma_gd", "segment_columns": {"kenh_tt": "kenh_tt"}, "null_columns": ["ma_gd"], "numeric_columns": ["so_tien_gd"]},
            "nh_doisoat_nhnn": {"schema": "dbo", "partition_column": "ngay_du_lieu", "key_column": "ma_gd", "numeric_columns": ["so_tien_gd"]},
            "nh_rpt_thanhtoan_ngay": {"schema": "dbo", "partition_column": "ngay_du_lieu", "numeric_columns": ["so_tien_gd"]},
        },
    },
    "giao_duc": {
        "domain_id": "giao_duc",
        "label": "Giáo dục",
        "db_type": "duckdb",
        "conn_id": "conn_duckdb_giaoduc",
        "description": "Học sinh, bảng điểm thi & kết quả tổng hợp theo cấp học.",
        "segment_sets": {"cap_hoc": ["Tiểu học", "THCS", "THPT", "GDTX"]},
        "tables": [
            {"table_name": "gd_hocsinh_src", "tier_override": "", "c_downstream_user": 2, "c_data_type": 2, "c_deadline": 2, "c_downstream_count": 2, "c_usage": 2, "regulator": 0, "core": 0, "upstream": "", "owner": "owner_gd", "deadline": "06:00"},
            {"table_name": "gd_diemthi_stg", "tier_override": "", "c_downstream_user": 2, "c_data_type": 2, "c_deadline": 1, "c_downstream_count": 2, "c_usage": 2, "regulator": 0, "core": 0, "upstream": "gd_hocsinh_src", "owner": "owner_gd", "deadline": "06:30"},
            {"table_name": "gd_rpt_ketqua_tinh", "tier_override": "", "c_downstream_user": 2, "c_data_type": 2, "c_deadline": 2, "c_downstream_count": 0, "c_usage": 2, "regulator": 0, "core": 0, "upstream": "gd_diemthi_stg", "owner": "owner_gd_bi", "deadline": "07:00"},
        ],
        "monitors": [
            {"monitor_id": "GD.hs.rows", "met_id": "MET-01", "alert_codes": "VO-01", "table_name": "gd_hocsinh_src", "column_name": "", "metric": "rows_inserted", "segment_key": "", "method": "MAD", "seasonality": "dow", "severity": "Trung bình", "tiers": "1|2", "consecutive_n": "", "params": {}},
            {"monitor_id": "GD.hs.cap_hoc", "met_id": "MET-04", "alert_codes": "VO-03|LW-02", "table_name": "gd_hocsinh_src", "column_name": "cap_hoc", "metric": "segment_row_count", "segment_key": "*", "method": "MAD", "seasonality": "dow", "severity": "Trung bình", "tiers": "1|2", "consecutive_n": "", "params": {"segment_set": "cap_hoc", "k_fail": 4.2}},
            {"monitor_id": "GD.dt.diem_null", "met_id": "MET-10", "alert_codes": "DI-01", "table_name": "gd_diemthi_stg", "column_name": "diem_tb", "metric": "null_rate", "segment_key": "", "method": "MAD", "seasonality": "dow", "severity": "Trung bình", "tiers": "1|2", "consecutive_n": "", "params": {}},
            {"monitor_id": "GD.rpt.dup_kq", "met_id": "MET-15", "alert_codes": "DQ-03", "table_name": "gd_rpt_ketqua_tinh", "column_name": "id_ketqua", "metric": "duplicate_count", "segment_key": "", "method": "RULE", "seasonality": "none", "severity": "Cao", "tiers": "1|2", "consecutive_n": "", "params": {"op": "gt", "fail": 0}},
        ],
        "specs": {
            "gd_hocsinh_src": {"schema": "main", "partition_column": "ngay_du_lieu", "key_column": "id_ketqua", "segment_columns": {"cap_hoc": "cap_hoc"}, "null_columns": ["diem_tb"]},
            "gd_diemthi_stg": {"schema": "main", "partition_column": "ngay_du_lieu", "key_column": "id_ketqua", "null_columns": ["diem_tb"]},
            "gd_rpt_ketqua_tinh": {"schema": "main", "partition_column": "ngay_du_lieu", "key_column": "id_ketqua"},
        },
    },
}

NEW_DOMAIN_IDS = ("y_te", "dan_cu", "thue", "ngan_hang", "giao_duc")

DOMAIN_DDL = """
CREATE TABLE IF NOT EXISTS yte_kcb_raw (ma_lk TEXT, ngay_du_lieu TEXT NOT NULL, tuyen_bv TEXT, ma_the_bhyt TEXT, chi_phi_bhyt REAL);
CREATE INDEX IF NOT EXISTS ix_yte_raw_d ON yte_kcb_raw(ngay_du_lieu);
CREATE TABLE IF NOT EXISTS yte_thanhtoan_bhyt (ma_lk TEXT, ngay_du_lieu TEXT NOT NULL, tuyen_bv TEXT, ma_the_bhyt TEXT, chi_phi_bhyt REAL);
CREATE INDEX IF NOT EXISTS ix_yte_tt_d ON yte_thanhtoan_bhyt(ngay_du_lieu);
CREATE TABLE IF NOT EXISTS yte_rpt_tuyen_ngay (ngay_du_lieu TEXT NOT NULL, tuyen_bv TEXT, chi_phi_bhyt REAL, so_luot INT);
CREATE INDEX IF NOT EXISTS ix_yte_rpt_d ON yte_rpt_tuyen_ngay(ngay_du_lieu);

CREATE TABLE IF NOT EXISTS dc_hokhau_src (id_biendong TEXT, ngay_du_lieu TEXT NOT NULL, loai_biendong TEXT, so_cccd TEXT);
CREATE INDEX IF NOT EXISTS ix_dc_src_d ON dc_hokhau_src(ngay_du_lieu);
CREATE TABLE IF NOT EXISTS dc_biendong_nhankhau (id_biendong TEXT, ngay_du_lieu TEXT NOT NULL, loai_biendong TEXT, so_cccd TEXT);
CREATE INDEX IF NOT EXISTS ix_dc_bd_d ON dc_biendong_nhankhau(ngay_du_lieu);
CREATE TABLE IF NOT EXISTS dc_rpt_danso_tinh (id_biendong TEXT, sukien TEXT, phienban INT, thoigian_capnhat TEXT, ngay_du_lieu TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_dc_rpt_d ON dc_rpt_danso_tinh(ngay_du_lieu);

CREATE TABLE IF NOT EXISTS thue_hddt_raw (so_hoadon TEXT, ngay_du_lieu TEXT NOT NULL, cuc_thue TEXT, ma_so_thue TEXT, tien_thue REAL);
CREATE INDEX IF NOT EXISTS ix_thue_raw_d ON thue_hddt_raw(ngay_du_lieu);
CREATE TABLE IF NOT EXISTS thue_tokhai_stg (so_hoadon TEXT, ngay_du_lieu TEXT NOT NULL, cuc_thue TEXT, tien_thue REAL);
CREATE INDEX IF NOT EXISTS ix_thue_tk_d ON thue_tokhai_stg(ngay_du_lieu);
CREATE TABLE IF NOT EXISTS thue_rpt_thu_ngay (ngay_du_lieu TEXT NOT NULL, cuc_thue TEXT, tien_thue REAL);
CREATE INDEX IF NOT EXISTS ix_thue_rpt_d ON thue_rpt_thu_ngay(ngay_du_lieu);

CREATE TABLE IF NOT EXISTS nh_giaodich_vi (ma_gd TEXT, ngay_du_lieu TEXT NOT NULL, kenh_tt TEXT, so_tien_gd REAL);
CREATE INDEX IF NOT EXISTS ix_nh_vi_d ON nh_giaodich_vi(ngay_du_lieu);
CREATE TABLE IF NOT EXISTS nh_doisoat_nhnn (ma_gd TEXT, ngay_du_lieu TEXT NOT NULL, kenh_tt TEXT, so_tien_gd REAL);
CREATE INDEX IF NOT EXISTS ix_nh_ds_d ON nh_doisoat_nhnn(ngay_du_lieu);
CREATE TABLE IF NOT EXISTS nh_rpt_thanhtoan_ngay (ngay_du_lieu TEXT NOT NULL, kenh_tt TEXT, so_tien_gd REAL);
CREATE INDEX IF NOT EXISTS ix_nh_rpt_d ON nh_rpt_thanhtoan_ngay(ngay_du_lieu);

CREATE TABLE IF NOT EXISTS gd_hocsinh_src (id_ketqua TEXT, ngay_du_lieu TEXT NOT NULL, cap_hoc TEXT, diem_tb TEXT);
CREATE INDEX IF NOT EXISTS ix_gd_hs_d ON gd_hocsinh_src(ngay_du_lieu);
CREATE TABLE IF NOT EXISTS gd_diemthi_stg (id_ketqua TEXT, ngay_du_lieu TEXT NOT NULL, cap_hoc TEXT, diem_tb TEXT);
CREATE INDEX IF NOT EXISTS ix_gd_dt_d ON gd_diemthi_stg(ngay_du_lieu);
CREATE TABLE IF NOT EXISTS gd_rpt_ketqua_tinh (id_ketqua TEXT, ngay_du_lieu TEXT NOT NULL, cap_hoc TEXT);
CREATE INDEX IF NOT EXISTS ix_gd_rpt_d ON gd_rpt_ketqua_tinh(ngay_du_lieu);
"""


def init_domain_tables(wh_con):
    wh_con.executescript(DOMAIN_DDL)
    wh_con.commit()


def seed_domains_to_store(store, domain_ids=None, actor="domain_loader"):
    """Đăng ký các bảng, monitor và segment_sets của domain vào ConfigStore (lưu vào extra_*)."""
    targets = list(domain_ids or NEW_DOMAIN_IDS)
    cur_segs = dict(store.get_defaults().get("extra_segment_sets") or {})
    added_tbls, added_mons = 0, 0
    for did in targets:
        if did not in DOMAINS or did == "an_sinh":
            continue
        dom = DOMAINS[did]
        for sname, svals in dom.get("segment_sets", {}).items():
            if cur_segs.get(sname) != svals:
                cur_segs[sname] = svals
        for tbl in dom["tables"]:
            store.upsert_table({**tbl, "domain": did, "connection_id": dom["conn_id"]}, actor=actor)
            added_tbls += 1
        for mon in dom["monitors"]:
            store.upsert_monitor(mon, actor=actor)
            added_mons += 1
    store.set_default("extra_segment_sets", cur_segs, actor=actor)
    return {"domains": [d for d in targets if d != "an_sinh"], "tables": added_tbls, "monitors": added_mons}


def _gen_domain_day(wh, did, day, days_before_end, rnd, rows_per_day):
    day_s = str(day)
    wk_factor = 0.85 if day.weekday() >= 5 else 1.0
    n = max(40, int(rows_per_day * wk_factor + rnd.randint(-12, 12)))

    if did == "y_te":
        segs = DOMAINS["y_te"]["segment_sets"]["tuyen_bv"]
        raw_rows, tt_rows, rpt_rows = [], [], []
        drop_tu_nhan = (days_before_end == 2)
        null_spike = (days_before_end == 4)
        dup_fault = (days_before_end == 1)
        vol_drop = (days_before_end == 3)
        eff_n = int(n * 0.25) if vol_drop else n
        for i in range(eff_n):
            seg = segs[i % len(segs)]
            if drop_tu_nhan and seg == "Tư nhân":
                seg = "Huyện"
            malk = f"LK{day_s.replace('-','')}_{i:05d}"
            bhyt = "" if (null_spike and i % 3 == 0) else f"DN401{100000+i}"
            cost = round(350000 + rnd.gauss(80000, 15000), 1)
            raw_rows.append((malk, day_s, seg, bhyt, cost))
            tt_rows.append((malk if not (dup_fault and i < 5) else f"LK{day_s.replace('-','')}_00000", day_s, seg, bhyt, cost))
        for seg in segs:
            if not (drop_tu_nhan and seg == "Tư nhân"):
                rpt_rows.append((day_s, seg, round(380000 + rnd.gauss(15000, 4000), 1), eff_n // len(segs)))
        for tbl in ("yte_kcb_raw", "yte_thanhtoan_bhyt", "yte_rpt_tuyen_ngay"):
            wh.execute(f"DELETE FROM {tbl} WHERE ngay_du_lieu=?", (day_s,))
        wh.executemany("INSERT INTO yte_kcb_raw VALUES(?,?,?,?,?)", raw_rows)
        wh.executemany("INSERT INTO yte_thanhtoan_bhyt VALUES(?,?,?,?,?)", tt_rows)
        wh.executemany("INSERT INTO yte_rpt_tuyen_ngay VALUES(?,?,?,?)", rpt_rows)

    elif did == "dan_cu":
        segs = DOMAINS["dan_cu"]["segment_sets"]["loai_biendong"]
        src_rows, bd_rows, rpt_rows = [], [], []
        dup_fault = (days_before_end == 2)
        bad_sync = (days_before_end == 1)
        for i in range(n):
            seg = segs[i % len(segs)]
            idb = f"DC{day_s.replace('-','')}_{i:05d}"
            cccd = f"00109{1000000 + i}"
            src_rows.append((idb, day_s, seg, cccd))
            bd_rows.append((idb if not (dup_fault and i < 4) else f"DC{day_s.replace('-','')}_00000", day_s, seg, cccd))
        for j in range(20):
            ev = "BAD_EV" if (bad_sync and j < 3) else "NEW"
            rpt_rows.append((f"R{j}", ev, 1, f"{day_s}T03:00:00", day_s))
        for tbl in ("dc_hokhau_src", "dc_biendong_nhankhau", "dc_rpt_danso_tinh"):
            wh.execute(f"DELETE FROM {tbl} WHERE ngay_du_lieu=?", (day_s,))
        wh.executemany("INSERT INTO dc_hokhau_src VALUES(?,?,?,?)", src_rows)
        wh.executemany("INSERT INTO dc_biendong_nhankhau VALUES(?,?,?,?)", bd_rows)
        wh.executemany("INSERT INTO dc_rpt_danso_tinh VALUES(?,?,?,?,?)", rpt_rows)

    elif did == "thue":
        segs = DOMAINS["thue"]["segment_sets"]["cuc_thue"]
        raw_rows, tk_rows, rpt_rows = [], [], []
        drop_dn = (days_before_end == 2)
        dup_hd = (days_before_end == 1)
        vol_drop = (days_before_end == 3)
        eff_n = int(n * 0.25) if vol_drop else n
        for i in range(eff_n):
            seg = segs[i % len(segs)]
            if drop_dn and seg == "CT Đà Nẵng":
                seg = "CT Hà Nội"
            shd = f"HD{day_s.replace('-','')}_{i:05d}"
            mst = f"010{1000000 + i}"
            vat = round(1250000 + rnd.gauss(220000, 35000), 1)
            raw_rows.append((shd, day_s, seg, mst, vat))
            tk_rows.append((shd if not (dup_hd and i < 4) else f"HD{day_s.replace('-','')}_00000", day_s, seg, vat))
        for seg in segs:
            if not (drop_dn and seg == "CT Đà Nẵng"):
                rpt_rows.append((day_s, seg, round(1250000 + rnd.gauss(50000, 10000), 1)))
        for tbl in ("thue_hddt_raw", "thue_tokhai_stg", "thue_rpt_thu_ngay"):
            wh.execute(f"DELETE FROM {tbl} WHERE ngay_du_lieu=?", (day_s,))
        wh.executemany("INSERT INTO thue_hddt_raw VALUES(?,?,?,?,?)", raw_rows)
        wh.executemany("INSERT INTO thue_tokhai_stg VALUES(?,?,?,?)", tk_rows)
        wh.executemany("INSERT INTO thue_rpt_thu_ngay VALUES(?,?,?)", rpt_rows)

    elif did == "ngan_hang":
        segs = DOMAINS["ngan_hang"]["segment_sets"]["kenh_tt"]
        vi_rows, ds_rows, rpt_rows = [], [], []
        drop_qr = (days_before_end == 2)
        dup_gd = (days_before_end == 1)
        vol_drop = (days_before_end == 3)
        eff_n = int(n * 0.25) if vol_drop else n
        for i in range(eff_n):
            seg = segs[i % len(segs)]
            if drop_qr and seg == "QRPay":
                seg = "NAPAS247"
            mgd = f"TX{day_s.replace('-','')}_{i:05d}"
            amt = round(2400000 + rnd.gauss(450000, 90000), 1)
            vi_rows.append((mgd, day_s, seg, amt))
            ds_rows.append((mgd if not (dup_gd and i < 5) else f"TX{day_s.replace('-','')}_00000", day_s, seg, amt))
        for seg in segs:
            if not (drop_qr and seg == "QRPay"):
                rpt_rows.append((day_s, seg, round(2400000 + rnd.gauss(80000, 15000), 1)))
        for tbl in ("nh_giaodich_vi", "nh_doisoat_nhnn", "nh_rpt_thanhtoan_ngay"):
            wh.execute(f"DELETE FROM {tbl} WHERE ngay_du_lieu=?", (day_s,))
        wh.executemany("INSERT INTO nh_giaodich_vi VALUES(?,?,?,?)", vi_rows)
        wh.executemany("INSERT INTO nh_doisoat_nhnn VALUES(?,?,?,?)", ds_rows)
        wh.executemany("INSERT INTO nh_rpt_thanhtoan_ngay VALUES(?,?,?)", rpt_rows)

    elif did == "giao_duc":
        segs = DOMAINS["giao_duc"]["segment_sets"]["cap_hoc"]
        hs_rows, dt_rows, rpt_rows = [], [], []
        dup_kq = (days_before_end == 1)
        null_sc = (days_before_end == 3)
        for i in range(n):
            seg = segs[i % len(segs)]
            idk = f"GD{day_s.replace('-','')}_{i:05d}"
            sc = "" if (null_sc and i % 3 == 0) else f"{round(min(10.0, max(2.0, rnd.gauss(7.4, 1.1))), 2)}"
            hs_rows.append((idk, day_s, seg, sc))
            dt_rows.append((idk, day_s, seg, sc))
            rpt_rows.append((idk if not (dup_kq and i < 4) else f"GD{day_s.replace('-','')}_00000", day_s, seg))
        for tbl in ("gd_hocsinh_src", "gd_diemthi_stg", "gd_rpt_ketqua_tinh"):
            wh.execute(f"DELETE FROM {tbl} WHERE ngay_du_lieu=?", (day_s,))
        wh.executemany("INSERT INTO gd_hocsinh_src VALUES(?,?,?,?)", hs_rows)
        wh.executemany("INSERT INTO gd_diemthi_stg VALUES(?,?,?,?)", dt_rows)
        wh.executemany("INSERT INTO gd_rpt_ketqua_tinh VALUES(?,?,?)", rpt_rows)


def load_domain_asset_specs(cfg_dir=None):
    """Đọc đặc tả tài sản từ thư mục assets/*.json qua FileAssetSpecSource."""
    cdir = Path(cfg_dir) / "assets" if cfg_dir else (LAB_DIR / "config" / "assets")
    if not cdir.is_dir():
        cdir = LAB_DIR / "config" / "assets"
    src = asset_spec.FileAssetSpecSource(cdir)
    by_tbl = {rec.table_name: rec for rec in src.list_specs()}
    return src, by_tbl


def backfill_domains(wh_db, met_db, cfg_dir, store, domain_ids=None, days=45, seed=101, rows_per_day=300, end_date=None):
    """Dựng bảng, sinh dữ liệu N ngày (kết thúc tại ngày hôm qua theo FIX-02), thu metric SQL push-down và đánh giá."""
    targets = [d for d in (domain_ids or NEW_DOMAIN_IDS) if d in DOMAINS and d != "an_sinh"]
    if not targets:
        return {"domains": [], "metric_points_added": 0}
    seed_domains_to_store(store, targets)
    spec_src, spec_records = load_domain_asset_specs(cfg_dir)
    if hasattr(store, "sync_assets_from_source"):
        store.sync_assets_from_source(spec_src, source_name="file", actor="domain_loader")

    wh = sqlite3.connect(str(wh_db))
    init_domain_tables(wh)
    eng = engine.Engine(str(met_db), cfg_dir=cfg_dir)
    rnd = random.Random(seed)
    end_d = date.fromisoformat(end_date) if end_date else (date.today() - timedelta(days=1))
    start_d = end_d - timedelta(days=int(days) - 1)

    pts = 0
    try:
        for i in range(int(days)):
            day = start_d + timedelta(days=i)
            days_before_end = (end_d - day).days
            col_at = f"{day + timedelta(days=1)}T05:10:00{TZ}"
            for did in targets:
                _gen_domain_day(wh, did, day, days_before_end, rnd, rows_per_day)
                for tbl, fallback_spec in DOMAINS[did]["specs"].items():
                    use_spec = spec_records[tbl].spec if tbl in spec_records else fallback_spec
                    pts += db_adapters.collect_day_sqlite(eng, wh, tbl, use_spec, str(day), col_at)
        wh.commit()
        eng.con.commit()
        eng.replay(auto_label=False)
        scheduler.dispatch_outbox(eng)
        inc_counts = {}
        for did in targets:
            tbls = [t["table_name"] for t in DOMAINS[did]["tables"]]
            ph = ",".join("?" * len(tbls))
            cnt = eng.con.execute(f"SELECT COUNT(*) FROM incident WHERE table_name IN ({ph})", tbls).fetchone()[0]
            inc_counts[did] = int(cnt)
    finally:
        wh.close()
        eng.con.close()

    sizes = {p.name: round(p.stat().st_size / (1024 * 1024), 2) for p in Path(wh_db).parent.glob("*.db")}
    return {
        "domains": targets,
        "range": f"{start_d}..{end_d}",
        "days": int(days),
        "metric_points_added": pts,
        "incidents_by_domain": inc_counts,
        "db_sizes_mb": sizes,
    }
