"""Shared single source of truth for the Multi-Storage DEV Demo Platform Pack.

Used by:
- seed_all_sources.py (PostgreSQL, MySQL, ClickHouse, MinIO S3, SQLite)
- ingest_and_enrich_om.py (OpenMetadata 2.1.2 metadata, tags, domains, owners, lineage)
- sync_to_ew.py (EW Model OM sync, read-only connections, SP-17 mappings, monitors)
- test_demo_multi_storage_pack.py (static & runtime verification)
"""
from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# Service Identifiers
# ---------------------------------------------------------------------------
PG_SERVICE = "demo_bank_pg"
PG_DB = "bank_dwh"

MYSQL_SERVICE = "demo_ecom_mysql"
MYSQL_DB = "default"  # OM MySQL service uses "default" database node with schema=ecom_oltp/ecom_mart

CH_SERVICE = "demo_telemetry_ch"
CH_DB = "default"  # OM ClickHouse service uses "default" database node with schema=analytics_olap

MINIO_SERVICE = "demo_datalake_minio"
SQLITE_CONN_ID = "demo_finance_sqlite"
SQLITE_FILENAME = "demo_finance_lake.db"

# ---------------------------------------------------------------------------
# Governance: Domains, Teams, Users
# ---------------------------------------------------------------------------
DOMAINS: list[dict[str, str]] = [
    {"name": "Banking", "displayName": "Ngân hàng lõi (Banking)", "domainType": "Source-aligned", "description": "Dữ liệu khách hàng, tài khoản, thanh toán và tín dụng lõi (PostgreSQL bank_dwh)."},
    {"name": "Ecommerce", "displayName": "Thương mại điện tử (Ecommerce)", "domainType": "Source-aligned", "description": "Dữ liệu đơn hàng, thanh toán và vận chuyển đa kênh (MySQL ecom_oltp/ecom_mart)."},
    {"name": "Digital", "displayName": "Kênh số & Telemetry (Digital)", "domainType": "Aggregate", "description": "Sự kiện ứng dụng, API Gateway và SLA OTP thời gian thực (ClickHouse analytics_olap)."},
    {"name": "Finance", "displayName": "Tài chính & Đối soát (Finance)", "domainType": "Consumer-aligned", "description": "Đối soát sổ cái GL, Nostro, doanh thu phí và báo cáo NHNN (MinIO + SQLite + Postgres mart)."},
]

# Đội Finance có cả người chỉ đọc (Manager) nên không đặt vai trò mặc định: EW cộng gộp vai trò của đội vào từng thành viên
TEAMS: list[dict[str, Any]] = [
    {"name": "team_banking_ops", "displayName": "Đội Dữ liệu Ngân hàng", "teamType": "Group", "domain": "Banking", "defaultRoles": ["DataEngineer"], "description": "Phụ trách raw/stg/core của kho bank_dwh."},
    {"name": "team_ecom_data", "displayName": "Đội Dữ liệu TMĐT", "teamType": "Group", "domain": "Ecommerce", "defaultRoles": ["DataEngineer"], "description": "Phụ trách hệ thống MySQL ecom_oltp và ecom_mart."},
    {"name": "team_digital_platform", "displayName": "Đội Nền tảng Kênh số", "teamType": "Group", "domain": "Digital", "defaultRoles": ["DataPlatformOps"], "description": "Phụ trách ClickHouse telemetry, API gateway và OTP SLA."},
    {"name": "team_finance_risk", "displayName": "Đội Tài chính & Rủi ro", "teamType": "Group", "domain": "Finance", "defaultRoles": [], "description": "Phụ trách đối soát sổ cái, báo cáo điều hành và kiểm soát chất lượng dữ liệu."},
]

USERS: list[dict[str, Any]] = [
    {"name": "demo_de_bank", "email": "demo.de.bank@demo.local", "displayName": "Minh (DE Banking)", "roles": ["DataEngineer"], "teams": ["team_banking_ops"], "domains": ["Banking"], "active": True},
    {"name": "demo_de_ecom", "email": "demo.de.ecom@demo.local", "displayName": "Hùng (DE Ecommerce)", "roles": ["DataEngineer"], "teams": ["team_ecom_data"], "domains": ["Ecommerce"], "active": True},
    {"name": "demo_ops_digital", "email": "demo.ops.digital@demo.local", "displayName": "Trang (Ops Digital)", "roles": ["DataPlatformOps"], "teams": ["team_digital_platform"], "domains": ["Digital"], "active": True},
    {"name": "demo_steward_fin", "email": "demo.steward.fin@demo.local", "displayName": "Lan (Data Steward Finance)", "roles": ["DataSteward"], "teams": ["team_finance_risk"], "domains": ["Finance", "Banking"], "active": True},
    {"name": "demo_owner_exec", "email": "demo.owner.exec@demo.local", "displayName": "Tuấn (Data Owner Exec)", "roles": ["DataOwner"], "teams": ["team_finance_risk"], "domains": ["Banking", "Ecommerce", "Digital", "Finance"], "active": True},
    {"name": "demo_inactive_legacy", "email": "demo.inactive@demo.local", "displayName": "Nam (Cựu nhân sự - Inactive)", "roles": ["DataEngineer"], "teams": ["team_digital_platform"], "domains": ["Digital"], "active": False},
]

# ---------------------------------------------------------------------------
# PostgreSQL: bank_dwh (4 schemas, 14 tables/views, 12-16 columns on core tables)
# ---------------------------------------------------------------------------
def _col(name: str, om_type: str, desc: str, *, pii: bool = False) -> dict[str, Any]:
    col: dict[str, Any] = {
        "name": name,
        "dataType": om_type,
        "description": desc,
        "tags": [{"tagFQN": "PII.Sensitive", "labelType": "Manual", "state": "Confirmed"}] if pii else [],
    }
    if om_type.upper() in ("CHAR", "VARCHAR", "BINARY", "VARBINARY"):
        col["dataLength"] = 255
    return col


POSTGRES_TABLES: list[dict[str, Any]] = [
    # --- RAW (5 tables) ---
    {
        "schema": "raw", "name": "raw_dim_province", "tableType": "Regular",
        "domain": "Banking", "tier": "Tier.Tier2", "owners": ["demo_de_bank"],
        "description": "Danh mục tỉnh/thành phố dùng kiểm tra toàn vẹn tham chiếu (FK).",
        "columns": [
            _col("province_code", "VARCHAR", "Mã tỉnh/thành (HN, HCM, DN, CT, HP, ...)."),
            _col("province_name", "VARCHAR", "Tên tỉnh/thành phố."),
            _col("region_code", "VARCHAR", "Mã vùng miền (NORTH, CENTRAL, SOUTH)."),
            _col("economic_zone", "VARCHAR", "Khu vực kinh tế trọng điểm."),
            _col("is_active", "BOOLEAN", "Cờ hiệu lực."),
            _col("observed_for", "DATE", "Ngày hiệu lực dữ liệu."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật bản ghi."),
        ],
    },
    {
        "schema": "raw", "name": "raw_customer_kyc", "tableType": "Regular",
        "domain": "Banking", "tier": "Tier.Tier1", "owners": ["demo_de_bank", "demo_steward_fin"],
        "description": "Hồ sơ định danh khách hàng KYC gốc (cấy NULL spike CCCD/SĐT & CUSUM drift email).",
        "columns": [
            _col("cust_id", "VARCHAR", "Mã định danh khách hàng."),
            _col("observed_for", "DATE", "Ngày phân vùng dữ liệu."),
            _col("national_id", "VARCHAR", "Số CCCD 12 chữ số.", pii=True),
            _col("full_name", "VARCHAR", "Họ và tên khách hàng.", pii=True),
            _col("phone", "VARCHAR", "Số điện thoại liên hệ.", pii=True),
            _col("email", "VARCHAR", "Email khách hàng.", pii=True),
            _col("dob", "DATE", "Ngày sinh.", pii=True),
            _col("province_code", "VARCHAR", "Mã tỉnh/thành cư trú."),
            _col("branch_code", "VARCHAR", "Mã chi nhánh quản lý."),
            _col("segment", "VARCHAR", "Phân khúc khách hàng (RETAIL, AFFLUENT, SME)."),
            _col("kyc_status", "VARCHAR", "Trạng thái xác minh KYC."),
            _col("risk_rating", "VARCHAR", "Xếp hạng rủi ro (LOW, MEDIUM, HIGH)."),
            _col("version_no", "INT", "Phiên bản bản ghi đồng bộ."),
            _col("sync_action", "VARCHAR", "Hành động CDC (I/U/D)."),
            _col("updated_at", "TIMESTAMP", "Mốc cập nhật watermark."),
        ],
    },
    {
        "schema": "raw", "name": "raw_account_master", "tableType": "Regular",
        "domain": "Banking", "tier": "Tier.Tier1", "owners": ["demo_de_bank"],
        "description": "Bảng danh mục tài khoản thanh toán và tiền gửi.",
        "columns": [
            _col("account_id", "VARCHAR", "Mã tài khoản."),
            _col("cust_id", "VARCHAR", "Mã khách hàng sở hữu."),
            _col("observed_for", "DATE", "Ngày phân vùng dữ liệu."),
            _col("account_type", "VARCHAR", "Loại tài khoản (CASA, SAVING, CORP)."),
            _col("currency", "VARCHAR", "Loại tiền tệ (VND, USD, EUR)."),
            _col("balance_amt", "DECIMAL", "Số dư cuối ngày."),
            _col("available_amt", "DECIMAL", "Số dư khả dụng."),
            _col("interest_rate", "DECIMAL", "Lãi suất áp dụng (%/năm)."),
            _col("branch_code", "VARCHAR", "Mã chi nhánh mở tài khoản."),
            _col("province_code", "VARCHAR", "Mã tỉnh/thành chi nhánh."),
            _col("status", "VARCHAR", "Trạng thái tài khoản."),
            _col("opened_date", "DATE", "Ngày mở tài khoản."),
            _col("version_no", "INT", "Phiên bản bản ghi đồng bộ."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    {
        "schema": "raw", "name": "raw_payment_txn", "tableType": "Regular",
        "domain": "Banking", "tier": "Tier.Tier1", "owners": ["demo_de_bank"],
        "description": "Giao dịch thanh toán thô (cấy sụt 45% volume, trùng 12%, mất tỉnh HN, âm tiền, fee>amount, orphan FK '99', PSI drift).",
        "columns": [
            _col("txn_id", "VARCHAR", "Mã giao dịch thanh toán."),
            _col("account_id", "VARCHAR", "Mã tài khoản nguồn."),
            _col("cust_id", "VARCHAR", "Mã khách hàng."),
            _col("observed_for", "DATE", "Ngày hạch toán phân vùng."),
            _col("event_ts", "TIMESTAMP", "Thời điểm phát sinh giao dịch."),
            _col("amount", "DECIMAL", "Giá trị giao dịch gốc."),
            _col("fee_amt", "DECIMAL", "Phí giao dịch."),
            _col("currency", "VARCHAR", "Đơn vị tiền tệ (VND, USD)."),
            _col("channel", "VARCHAR", "Kênh giao dịch (MOBILE, WEB, ATM, POS, BRANCH)."),
            _col("txn_type", "VARCHAR", "Loại giao dịch (TRANSFER, BILL, QR, CARD)."),
            _col("province_code", "VARCHAR", "Mã tỉnh/thành phát sinh."),
            _col("branch_code", "VARCHAR", "Mã chi nhánh hạch toán."),
            _col("status", "VARCHAR", "Trạng thái giao dịch (SUCCESS, FAILED, PENDING)."),
            _col("version_no", "INT", "Số phiên bản đồng bộ."),
            _col("sync_action", "VARCHAR", "Hành động CDC (I/U/D)."),
            _col("updated_at", "TIMESTAMP", "Thời điểm nạp dữ liệu."),
        ],
    },
    {
        "schema": "raw", "name": "raw_loan_repayment", "tableType": "Regular",
        "domain": "Banking", "tier": "Tier.Tier2", "owners": [],  # Intentionally OWNERLESS for governance test
        "description": "Lịch thu nợ vay (CỐ TÌNH THIẾU OWNER để test governance + cấy trễ freshness 6 giờ).",
        "columns": [
            _col("repayment_id", "VARCHAR", "Mã phiếu thu nợ."),
            _col("loan_id", "VARCHAR", "Mã hợp đồng vay."),
            _col("cust_id", "VARCHAR", "Mã khách hàng vay."),
            _col("observed_for", "DATE", "Ngày phân vùng dữ liệu."),
            _col("due_date", "DATE", "Ngày đến hạn trả nợ."),
            _col("paid_date", "DATE", "Ngày thực trả."),
            _col("principal_amt", "DECIMAL", "Tiền gốc phải trả."),
            _col("interest_amt", "DECIMAL", "Tiền lãi phải trả."),
            _col("penalty_amt", "DECIMAL", "Tiền phạt quá hạn."),
            _col("dpd_days", "INT", "Số ngày quá hạn (DPD)."),
            _col("province_code", "VARCHAR", "Mã tỉnh/thành."),
            _col("status", "VARCHAR", "Trạng thái thu nợ."),
            _col("updated_at", "TIMESTAMP", "Mốc nạp dữ liệu (watermark)."),
        ],
    },
    # --- STG (3 SQL views) ---
    {
        "schema": "stg", "name": "stg_customer_clean", "tableType": "View",
        "domain": "Banking", "tier": "Tier.Tier2", "owners": ["demo_de_bank"],
        "description": "View làm sạch hồ sơ khách hàng KYC liên kết danh mục tỉnh/thành.",
        "viewDefinition": (
            "SELECT c.cust_id, c.observed_for, c.national_id, c.full_name, c.phone, c.email, "
            "c.dob, c.province_code, p.province_name, p.region_code, c.branch_code, c.segment, "
            "c.kyc_status, c.risk_rating, c.updated_at "
            "FROM raw.raw_customer_kyc c "
            "LEFT JOIN raw.raw_dim_province p ON p.province_code = c.province_code"
        ),
        "columns": [
            _col("cust_id", "VARCHAR", "Mã khách hàng."),
            _col("observed_for", "DATE", "Ngày dữ liệu."),
            _col("national_id", "VARCHAR", "Số CCCD.", pii=True),
            _col("full_name", "VARCHAR", "Họ tên.", pii=True),
            _col("phone", "VARCHAR", "Số điện thoại.", pii=True),
            _col("email", "VARCHAR", "Email.", pii=True),
            _col("dob", "DATE", "Ngày sinh.", pii=True),
            _col("province_code", "VARCHAR", "Mã tỉnh/thành."),
            _col("province_name", "VARCHAR", "Tên tỉnh/thành."),
            _col("region_code", "VARCHAR", "Mã vùng miền."),
            _col("branch_code", "VARCHAR", "Mã chi nhánh."),
            _col("segment", "VARCHAR", "Phân khúc."),
            _col("kyc_status", "VARCHAR", "Trạng thái KYC."),
            _col("risk_rating", "VARCHAR", "Xếp hạng rủi ro."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    {
        "schema": "stg", "name": "stg_payment_enriched", "tableType": "View",
        "domain": "Banking", "tier": "Tier.Tier1", "owners": ["demo_de_bank"],
        "description": "View giao dịch làm giàu thông tin tài khoản, khách hàng và vùng miền.",
        "viewDefinition": (
            "SELECT t.txn_id, t.account_id, t.cust_id, t.observed_for, t.event_ts, "
            "t.amount, t.fee_amt, (t.amount - t.fee_amt) AS net_amount, t.currency, "
            "t.channel, t.txn_type, t.province_code, p.region_code, a.account_type, "
            "t.status, t.updated_at "
            "FROM raw.raw_payment_txn t "
            "LEFT JOIN raw.raw_account_master a ON a.account_id = t.account_id AND a.observed_for = t.observed_for "
            "LEFT JOIN raw.raw_dim_province p ON p.province_code = t.province_code"
        ),
        "columns": [
            _col("txn_id", "VARCHAR", "Mã giao dịch."),
            _col("account_id", "VARCHAR", "Mã tài khoản."),
            _col("cust_id", "VARCHAR", "Mã khách hàng."),
            _col("observed_for", "DATE", "Ngày hạch toán."),
            _col("event_ts", "TIMESTAMP", "Thời điểm giao dịch."),
            _col("amount", "DECIMAL", "Giá trị giao dịch gốc."),
            _col("fee_amt", "DECIMAL", "Phí giao dịch."),
            _col("net_amount", "DECIMAL", "Giá trị ròng sau phí."),
            _col("currency", "VARCHAR", "Loại tiền tệ."),
            _col("channel", "VARCHAR", "Kênh giao dịch."),
            _col("txn_type", "VARCHAR", "Loại giao dịch."),
            _col("province_code", "VARCHAR", "Mã tỉnh."),
            _col("region_code", "VARCHAR", "Vùng miền."),
            _col("account_type", "VARCHAR", "Loại tài khoản."),
            _col("status", "VARCHAR", "Trạng thái."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    {
        "schema": "stg", "name": "stg_loan_enriched", "tableType": "View",
        "domain": "Banking", "tier": "Tier.Tier2", "owners": ["demo_de_bank"],
        "description": "View theo dõi thu nợ vay làm giàu thông tin khách hàng và tỉnh/thành.",
        "viewDefinition": (
            "SELECT l.repayment_id, l.loan_id, l.cust_id, l.observed_for, l.due_date, "
            "l.paid_date, l.principal_amt, l.interest_amt, l.penalty_amt, "
            "(l.principal_amt + l.interest_amt + l.penalty_amt) AS total_paid_amt, "
            "l.dpd_days, l.province_code, l.status, l.updated_at "
            "FROM raw.raw_loan_repayment l "
            "LEFT JOIN raw.raw_customer_kyc c ON c.cust_id = l.cust_id AND c.observed_for = l.observed_for"
        ),
        "columns": [
            _col("repayment_id", "VARCHAR", "Mã phiếu thu nợ."),
            _col("loan_id", "VARCHAR", "Mã hợp đồng vay."),
            _col("cust_id", "VARCHAR", "Mã khách hàng."),
            _col("observed_for", "DATE", "Ngày phân vùng."),
            _col("due_date", "DATE", "Ngày đến hạn."),
            _col("paid_date", "DATE", "Ngày thanh toán."),
            _col("principal_amt", "DECIMAL", "Tiền gốc."),
            _col("interest_amt", "DECIMAL", "Tiền lãi."),
            _col("penalty_amt", "DECIMAL", "Tiền phạt."),
            _col("total_paid_amt", "DECIMAL", "Tổng số tiền thu."),
            _col("dpd_days", "INT", "Số ngày quá hạn."),
            _col("province_code", "VARCHAR", "Mã tỉnh."),
            _col("status", "VARCHAR", "Trạng thái."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    # --- CORE (3 physical tables for fast EW queries) ---
    {
        "schema": "core", "name": "dim_customer_360", "tableType": "Regular",
        "domain": "Banking", "tier": "Tier.Tier1", "owners": ["demo_de_bank", "demo_owner_exec"],
        "description": "Chiều khách hàng 360 độ tổng hợp từ stg_customer_clean.",
        "columns": [
            _col("cust_id", "VARCHAR", "Mã khách hàng."),
            _col("observed_for", "DATE", "Ngày snapshot."),
            _col("national_id", "VARCHAR", "Số CCCD.", pii=True),
            _col("full_name", "VARCHAR", "Họ tên.", pii=True),
            _col("province_code", "VARCHAR", "Mã tỉnh."),
            _col("region_code", "VARCHAR", "Mã vùng miền."),
            _col("segment", "VARCHAR", "Phân khúc."),
            _col("risk_rating", "VARCHAR", "Xếp hạng rủi ro."),
            _col("active_accounts", "INT", "Số tài khoản đang hoạt động."),
            _col("total_balance", "DECIMAL", "Tổng số dư."),
            _col("kyc_complete_flag", "BOOLEAN", "Đủ thông tin KYC."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    {
        "schema": "core", "name": "fct_daily_payment", "tableType": "Regular",
        "domain": "Banking", "tier": "Tier.Tier1", "owners": ["demo_de_bank"],
        "description": "Bảng Fact tổng hợp thanh toán theo ngày, kênh và tỉnh/thành.",
        "columns": [
            _col("observed_for", "DATE", "Ngày hạch toán."),
            _col("province_code", "VARCHAR", "Mã tỉnh/thành."),
            _col("channel", "VARCHAR", "Kênh giao dịch."),
            _col("txn_count", "INT", "Số lượng giao dịch."),
            _col("unique_cust_count", "INT", "Số khách hàng duy nhất."),
            _col("gross_amount", "DECIMAL", "Tổng giá trị giao dịch."),
            _col("total_fee", "DECIMAL", "Tổng phí thu được."),
            _col("net_amount", "DECIMAL", "Tổng giá trị ròng."),
            _col("failed_count", "INT", "Số giao dịch thất bại."),
            _col("source_row_count", "INT", "Số dòng nguồn kiểm soát."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    {
        "schema": "core", "name": "fct_credit_risk_daily", "tableType": "Regular",
        "domain": "Finance", "tier": "Tier.Tier2", "owners": ["demo_steward_fin"],
        "description": "Bảng Fact rủi ro tín dụng & nhóm nợ theo ngày và tỉnh/thành.",
        "columns": [
            _col("observed_for", "DATE", "Ngày báo cáo."),
            _col("province_code", "VARCHAR", "Mã tỉnh/thành."),
            _col("loan_count", "INT", "Số khoản vay thu nợ."),
            _col("total_principal", "DECIMAL", "Tổng tiền gốc."),
            _col("total_interest", "DECIMAL", "Tổng tiền lãi."),
            _col("total_penalty", "DECIMAL", "Tổng tiền phạt."),
            _col("avg_dpd", "DECIMAL", "DPD trung bình."),
            _col("npl_count", "INT", "Số khoản nợ xấu (DPD > 90)."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    # --- MART (1 physical recon table + 2 SQL views) ---
    {
        "schema": "mart", "name": "rpt_finance_gl_reconciliation", "tableType": "Regular",
        "domain": "Finance", "tier": "Tier.Tier1", "owners": ["demo_steward_fin", "demo_owner_exec"],
        "description": "Bảng đối soát sổ cái GL vs giao dịch nguồn (cấy Silent Failure: khớp dòng nhưng lệch tiền ở D0).",
        "columns": [
            _col("recon_id", "VARCHAR", "Mã đợt đối soát."),
            _col("observed_for", "DATE", "Ngày đối soát."),
            _col("ledger_code", "VARCHAR", "Mã tài khoản kế toán GL."),
            _col("province_code", "VARCHAR", "Mã tỉnh/thành."),
            _col("source_row_count", "INT", "Số dòng phía nguồn."),
            _col("target_row_count", "INT", "Số dòng phía đích GL."),
            _col("source_amount", "DECIMAL", "Tổng tiền phía nguồn."),
            _col("target_amount", "DECIMAL", "Tổng tiền phía đích GL."),
            _col("diff_amount", "DECIMAL", "Chênh lệch nguồn - đích."),
            _col("recon_status", "VARCHAR", "Trạng thái đối soát (MATCHED, MISMATCH)."),
            _col("updated_at", "TIMESTAMP", "Thời điểm đối soát."),
        ],
    },
    {
        "schema": "mart", "name": "rpt_executive_revenue_daily", "tableType": "View",
        "domain": "Finance", "tier": "Tier.Tier1", "owners": ["demo_owner_exec"],
        "description": "Báo cáo doanh thu điều hành hàng ngày tổng hợp từ core.fct_daily_payment & đối soát GL.",
        "viewDefinition": (
            "SELECT p.observed_for, p.province_code, p.channel, p.txn_count, "
            "p.gross_amount AS total_revenue, p.total_fee, p.net_amount, "
            "COALESCE(r.diff_amount, 0) AS gl_diff_amount, p.updated_at "
            "FROM core.fct_daily_payment p "
            "LEFT JOIN mart.rpt_finance_gl_reconciliation r "
            "ON r.observed_for = p.observed_for AND r.province_code = p.province_code"
        ),
        "columns": [
            _col("observed_for", "DATE", "Ngày báo cáo."),
            _col("province_code", "VARCHAR", "Mã tỉnh/thành."),
            _col("channel", "VARCHAR", "Kênh."),
            _col("txn_count", "INT", "Tổng giao dịch."),
            _col("total_revenue", "DECIMAL", "Tổng doanh thu."),
            _col("total_fee", "DECIMAL", "Tổng phí."),
            _col("net_amount", "DECIMAL", "Doanh thu ròng."),
            _col("gl_diff_amount", "DECIMAL", "Lệch đối soát GL."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    {
        "schema": "mart", "name": "rpt_sbv_regulatory_summary", "tableType": "View",
        "domain": "Finance", "tier": "Tier.Tier1", "owners": ["demo_owner_exec", "demo_steward_fin"],
        "description": "Báo cáo tổng hợp tuân thủ NHNN (SBV) nối từ doanh thu điều hành và rủi ro tín dụng.",
        "viewDefinition": (
            "SELECT e.observed_for, e.province_code, SUM(e.txn_count) AS total_txns, "
            "SUM(e.total_revenue) AS total_revenue, SUM(e.gl_diff_amount) AS total_gl_diff, "
            "COALESCE(MAX(c.npl_count), 0) AS npl_count, MAX(e.updated_at) AS updated_at "
            "FROM mart.rpt_executive_revenue_daily e "
            "LEFT JOIN core.fct_credit_risk_daily c "
            "ON c.observed_for = e.observed_for AND c.province_code = e.province_code "
            "GROUP BY e.observed_for, e.province_code"
        ),
        "columns": [
            _col("observed_for", "DATE", "Ngày báo cáo."),
            _col("province_code", "VARCHAR", "Mã tỉnh/thành."),
            _col("total_txns", "INT", "Tổng số giao dịch."),
            _col("total_revenue", "DECIMAL", "Tổng doanh thu."),
            _col("total_gl_diff", "DECIMAL", "Tổng chênh lệch GL."),
            _col("npl_count", "INT", "Số khoản nợ xấu."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
]

# ---------------------------------------------------------------------------
# MySQL 8.4: ecom_oltp + ecom_mart (8 tables/views)
# ---------------------------------------------------------------------------
MYSQL_TABLES: list[dict[str, Any]] = [
    {
        "schema": "ecom_oltp", "name": "customers", "tableType": "Regular",
        "domain": "Ecommerce", "tier": "Tier.Tier2", "owners": ["demo_de_ecom"],
        "description": "Khách hàng TMĐT (cấy NULL spike customer_email ở D0).",
        "columns": [
            _col("customer_id", "VARCHAR", "Mã khách hàng TMĐT."),
            _col("observed_for", "DATE", "Ngày đăng ký/cập nhật."),
            _col("customer_name", "VARCHAR", "Tên khách hàng.", pii=True),
            _col("customer_email", "VARCHAR", "Email khách hàng.", pii=True),
            _col("customer_phone", "VARCHAR", "Số điện thoại.", pii=True),
            _col("province_code", "VARCHAR", "Mã tỉnh/thành."),
            _col("tier_code", "VARCHAR", "Hạng thành viên (SILVER, GOLD, PLATINUM)."),
            _col("channel", "VARCHAR", "Kênh đăng ký."),
            _col("is_verified", "BOOLEAN", "Đã xác thực email."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    {
        "schema": "ecom_oltp", "name": "orders", "tableType": "Regular",
        "domain": "Ecommerce", "tier": "Tier.Tier1", "owners": ["demo_de_ecom"],
        "description": "Đơn hàng TMĐT (cấy trùng 10% order_id, phí ship âm, thiếu kênh APP_IOS ở D0).",
        "columns": [
            _col("order_id", "VARCHAR", "Mã đơn hàng."),
            _col("customer_id", "VARCHAR", "Mã khách hàng."),
            _col("observed_for", "DATE", "Ngày đặt hàng."),
            _col("channel", "VARCHAR", "Kênh bán (APP_IOS, APP_ANDROID, WEB, MARKETPLACE)."),
            _col("province_code", "VARCHAR", "Mã tỉnh giao hàng."),
            _col("subtotal_amt", "DECIMAL", "Tổng tiền hàng."),
            _col("discount_amt", "DECIMAL", "Chiết khấu."),
            _col("shipping_fee", "DECIMAL", "Phí vận chuyển."),
            _col("total_amt", "DECIMAL", "Tổng thanh toán đơn hàng."),
            _col("currency", "VARCHAR", "Đơn vị tiền tệ."),
            _col("order_status", "VARCHAR", "Trạng thái đơn."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    {
        "schema": "ecom_oltp", "name": "order_items", "tableType": "Regular",
        "domain": "Ecommerce", "tier": "Tier.Tier2", "owners": ["demo_de_ecom"],
        "description": "Chi tiết sản phẩm trong đơn hàng TMĐT.",
        "columns": [
            _col("item_id", "VARCHAR", "Mã dòng hàng."),
            _col("order_id", "VARCHAR", "Mã đơn hàng."),
            _col("observed_for", "DATE", "Ngày đơn hàng."),
            _col("sku", "VARCHAR", "Mã SKU sản phẩm."),
            _col("category", "VARCHAR", "Ngành hàng."),
            _col("qty", "INT", "Số lượng."),
            _col("unit_price", "DECIMAL", "Đơn giá."),
            _col("line_total", "DECIMAL", "Thành tiền."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    {
        "schema": "ecom_oltp", "name": "payments", "tableType": "Regular",
        "domain": "Ecommerce", "tier": "Tier.Tier1", "owners": ["demo_de_ecom"],
        "description": "Thanh toán đơn hàng TMĐT.",
        "columns": [
            _col("payment_id", "VARCHAR", "Mã thanh toán."),
            _col("order_id", "VARCHAR", "Mã đơn hàng."),
            _col("observed_for", "DATE", "Ngày thanh toán."),
            _col("payment_method", "VARCHAR", "Phương thức (CARD, EWALLET, COD, BANK_QR)."),
            _col("paid_amt", "DECIMAL", "Số tiền thực trả."),
            _col("payment_status", "VARCHAR", "Trạng thái (PAID, FAILED, REFUNDED)."),
            _col("gateway_ref", "VARCHAR", "Mã tham chiếu cổng thanh toán."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    {
        "schema": "ecom_oltp", "name": "shipments", "tableType": "Regular",
        "domain": "Ecommerce", "tier": "Tier.Tier2", "owners": ["demo_de_ecom"],
        "description": "Vận chuyển đơn hàng (cấy lỗi logic delivered_at < shipped_at).",
        "columns": [
            _col("shipment_id", "VARCHAR", "Mã vận đơn."),
            _col("order_id", "VARCHAR", "Mã đơn hàng."),
            _col("observed_for", "DATE", "Ngày xuất kho."),
            _col("carrier", "VARCHAR", "Đơn vị vận chuyển."),
            _col("recipient_phone", "VARCHAR", "SĐT người nhận.", pii=True),
            _col("shipped_at", "TIMESTAMP", "Thời điểm giao cho vận chuyển."),
            _col("delivered_at", "TIMESTAMP", "Thời điểm giao thành công."),
            _col("delivery_status", "VARCHAR", "Trạng thái giao hàng."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    {
        "schema": "ecom_mart", "name": "v_order_fulfillment", "tableType": "View",
        "domain": "Ecommerce", "tier": "Tier.Tier2", "owners": ["demo_de_ecom"],
        "description": "View theo dõi hoàn tất đơn hàng và giao vận.",
        "viewDefinition": (
            "SELECT o.order_id, o.customer_id, o.observed_for, o.channel, o.total_amt, "
            "p.payment_method, p.paid_amt, s.carrier, s.shipped_at, s.delivered_at, s.delivery_status "
            "FROM ecom_oltp.orders o "
            "LEFT JOIN ecom_oltp.payments p ON p.order_id = o.order_id "
            "LEFT JOIN ecom_oltp.shipments s ON s.order_id = o.order_id"
        ),
        "columns": [
            _col("order_id", "VARCHAR", "Mã đơn."),
            _col("customer_id", "VARCHAR", "Mã khách hàng."),
            _col("observed_for", "DATE", "Ngày đơn."),
            _col("channel", "VARCHAR", "Kênh bán."),
            _col("total_amt", "DECIMAL", "Tổng tiền đơn."),
            _col("payment_method", "VARCHAR", "Phương thức thanh toán."),
            _col("paid_amt", "DECIMAL", "Số tiền thực trả."),
            _col("carrier", "VARCHAR", "Đơn vị vận chuyển."),
            _col("shipped_at", "TIMESTAMP", "Thời điểm gửi."),
            _col("delivered_at", "TIMESTAMP", "Thời điểm giao."),
            _col("delivery_status", "VARCHAR", "Trạng thái giao."),
        ],
    },
    {
        "schema": "ecom_mart", "name": "v_customer_ltv", "tableType": "View",
        "domain": "Ecommerce", "tier": "Tier.Tier3", "owners": ["demo_de_ecom"],
        "description": "View giá trị vòng đời khách hàng (LTV) theo hạng thành viên.",
        "viewDefinition": (
            "SELECT c.customer_id, c.tier_code, c.province_code, COUNT(o.order_id) AS order_count, "
            "COALESCE(SUM(o.total_amt), 0) AS lifetime_value "
            "FROM ecom_oltp.customers c "
            "LEFT JOIN ecom_oltp.orders o ON o.customer_id = c.customer_id "
            "GROUP BY c.customer_id, c.tier_code, c.province_code"
        ),
        "columns": [
            _col("customer_id", "VARCHAR", "Mã khách hàng."),
            _col("tier_code", "VARCHAR", "Hạng thành viên."),
            _col("province_code", "VARCHAR", "Mã tỉnh."),
            _col("order_count", "INT", "Tổng số đơn."),
            _col("lifetime_value", "DECIMAL", "Tổng giá trị mua hàng."),
        ],
    },
    {
        "schema": "ecom_mart", "name": "rpt_daily_gmv", "tableType": "Regular",
        "domain": "Ecommerce", "tier": "Tier.Tier1", "owners": ["demo_owner_exec", "demo_de_ecom"],
        "description": "Báo cáo GMV ngày & đối soát đơn hàng vs thanh toán (cấy lệch GMV vs paid_amt ở D0).",
        "columns": [
            _col("observed_for", "DATE", "Ngày báo cáo."),
            _col("channel", "VARCHAR", "Kênh bán."),
            _col("order_count", "INT", "Số đơn hàng."),
            _col("gmv_amount", "DECIMAL", "Tổng GMV từ orders."),
            _col("paid_amount", "DECIMAL", "Tổng tiền từ payments."),
            _col("diff_amount", "DECIMAL", "Chênh lệch GMV - Paid."),
            _col("shipping_fee_total", "DECIMAL", "Tổng phí vận chuyển."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
]

# ---------------------------------------------------------------------------
# ClickHouse: analytics_olap (6 tables/views)
# ---------------------------------------------------------------------------
CLICKHOUSE_TABLES: list[dict[str, Any]] = [
    {
        "schema": "analytics_olap", "name": "raw_app_events", "tableType": "Regular",
        "domain": "Digital", "tier": "Tier.Tier1", "owners": ["demo_ops_digital"],
        "description": "Sự kiện hành vi trên ứng dụng (cấy sụt 60% iOS ở D0 & CUSUM NULL user_id).",
        "columns": [
            _col("event_id", "VARCHAR", "Mã sự kiện."),
            _col("observed_for", "DATE", "Ngày phân vùng."),
            _col("event_ts", "TIMESTAMP", "Thời điểm sự kiện."),
            _col("user_id", "VARCHAR", "Mã người dùng (cấy drift NULL 7 ngày)."),
            _col("platform", "VARCHAR", "Nền tảng (IOS, ANDROID, WEB)."),
            _col("event_name", "VARCHAR", "Tên sự kiện (VIEW, CLICK, TRANSFER, CHECKOUT)."),
            _col("session_id", "VARCHAR", "Mã phiên."),
            _col("province_code", "VARCHAR", "Mã tỉnh."),
            _col("latency_ms", "INT", "Độ trễ phản hồi (ms)."),
            _col("updated_at", "TIMESTAMP", "Mốc nạp dữ liệu."),
        ],
    },
    {
        "schema": "analytics_olap", "name": "raw_api_gateway_logs", "tableType": "Regular",
        "domain": "Digital", "tier": "Tier.Tier2", "owners": ["demo_inactive_legacy"],  # Inactive owner test!
        "description": "Log API Gateway (CHỦ SỞ HỮU INACTIVE để test governance + cấy spike lỗi 5xx & latency PSI drift).",
        "columns": [
            _col("request_id", "VARCHAR", "Mã request."),
            _col("observed_for", "DATE", "Ngày phân vùng."),
            _col("event_ts", "TIMESTAMP", "Thời điểm gọi API."),
            _col("service_name", "VARCHAR", "Dịch vụ đích."),
            _col("endpoint", "VARCHAR", "Đường dẫn API."),
            _col("http_status", "INT", "Mã HTTP."),
            _col("latency_ms", "INT", "Độ trễ (ms)."),
            _col("client_platform", "VARCHAR", "Nền tảng client."),
            _col("error_code", "VARCHAR", "Mã lỗi nội bộ."),
            _col("updated_at", "TIMESTAMP", "Mốc nạp dữ liệu."),
        ],
    },
    {
        "schema": "analytics_olap", "name": "raw_sms_otp_delivery", "tableType": "Regular",
        "domain": "Digital", "tier": "Tier.Tier1", "owners": ["demo_ops_digital"],
        "description": "Log gửi OTP SMS (cấy giá trị âm otp_delivery_ms & trễ freshness 4h ở D0).",
        "columns": [
            _col("otp_id", "VARCHAR", "Mã OTP."),
            _col("observed_for", "DATE", "Ngày phân vùng."),
            _col("sent_ts", "TIMESTAMP", "Thời điểm gửi."),
            _col("recipient_phone", "VARCHAR", "SĐT nhận OTP.", pii=True),
            _col("telco", "VARCHAR", "Nhà mạng (VIETTEL, VINAPHONE, MOBIFONE)."),
            _col("delivery_status", "VARCHAR", "Trạng thái (DELIVERED, FAILED, TIMEOUT)."),
            _col("otp_delivery_ms", "INT", "Thời gian tới máy (ms)."),
            _col("channel", "VARCHAR", "Kênh OTP (SMS, ZNS, SMART_OTP)."),
            _col("updated_at", "TIMESTAMP", "Mốc nạp dữ liệu."),
        ],
    },
    {
        "schema": "analytics_olap", "name": "agg_channel_funnel_daily", "tableType": "Regular",
        "domain": "Digital", "tier": "Tier.Tier2", "owners": ["demo_ops_digital"],
        "description": "Phễu chuyển đổi theo ngày & nền tảng tổng hợp từ raw_app_events.",
        "columns": [
            _col("observed_for", "DATE", "Ngày báo cáo."),
            _col("platform", "VARCHAR", "Nền tảng."),
            _col("views", "INT", "Lượt xem."),
            _col("clicks", "INT", "Lượt nhấn."),
            _col("checkouts", "INT", "Lượt chuyển đổi."),
            _col("avg_latency_ms", "DECIMAL", "Độ trễ trung bình (ms)."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
    {
        "schema": "analytics_olap", "name": "v_otp_sla_daily", "tableType": "View",
        "domain": "Digital", "tier": "Tier.Tier1", "owners": ["demo_ops_digital"],
        "description": "View SLA gửi OTP theo ngày và nhà mạng.",
        "viewDefinition": (
            "SELECT observed_for, telco, count() AS total_otp, "
            "countIf(delivery_status = 'DELIVERED') AS delivered_otp, "
            "avg(otp_delivery_ms) AS avg_delivery_ms "
            "FROM analytics_olap.raw_sms_otp_delivery "
            "GROUP BY observed_for, telco"
        ),
        "columns": [
            _col("observed_for", "DATE", "Ngày báo cáo."),
            _col("telco", "VARCHAR", "Nhà mạng."),
            _col("total_otp", "INT", "Tổng OTP gửi."),
            _col("delivered_otp", "INT", "Số OTP thành công."),
            _col("avg_delivery_ms", "DECIMAL", "Độ trễ trung bình (ms)."),
        ],
    },
    {
        "schema": "analytics_olap", "name": "rpt_digital_conversion", "tableType": "Regular",
        "domain": "Digital", "tier": "Tier.Tier1", "owners": ["demo_owner_exec", "demo_ops_digital"],
        "description": "Báo cáo tỷ lệ chuyển đổi kênh số cấp điều hành.",
        "columns": [
            _col("observed_for", "DATE", "Ngày báo cáo."),
            _col("platform", "VARCHAR", "Nền tảng."),
            _col("funnel_checkouts", "INT", "Tổng chuyển đổi."),
            _col("otp_success_rate", "DECIMAL", "Tỷ lệ OTP thành công."),
            _col("api_error_rate", "DECIMAL", "Tỷ lệ lỗi API 5xx."),
            _col("updated_at", "TIMESTAMP", "Thời điểm cập nhật."),
        ],
    },
]

# ---------------------------------------------------------------------------
# MinIO S3 Data Lake Containers (3 buckets, 90 daily partitions)
# ---------------------------------------------------------------------------
MINIO_CONTAINERS: list[dict[str, Any]] = [
    {
        "name": "datalake-raw", "domain": "Finance", "tier": "Tier.Tier1", "owners": ["demo_de_bank"],
        "description": "Vùng Raw S3/MinIO lưu CSV phân vùng ngày (banking, ecommerce, digital). Cấy thiếu phân vùng D0 của banking & dòng lỗi ở D-1.",
        "prefixes": ["banking", "ecommerce", "digital"],
        "columns": [
            _col("record_id", "VARCHAR", "Mã bản ghi gốc."),
            _col("observed_for", "DATE", "Ngày phân vùng dt=YYYY-MM-DD."),
            _col("domain_source", "VARCHAR", "Miền nguồn (banking/ecommerce/digital)."),
            _col("amount", "DECIMAL", "Giá trị giao dịch."),
            _col("province_code", "VARCHAR", "Mã tỉnh."),
            _col("status", "VARCHAR", "Trạng thái."),
        ],
    },
    {
        "name": "datalake-curated", "domain": "Finance", "tier": "Tier.Tier2", "owners": ["demo_steward_fin"],
        "description": "Vùng Curated S3/MinIO lưu dữ liệu đã chuẩn hóa trước khi nạp kho báo cáo.",
        "prefixes": ["banking", "finance"],
        "columns": [
            _col("observed_for", "DATE", "Ngày phân vùng."),
            _col("domain_source", "VARCHAR", "Miền nguồn."),
            _col("record_count", "INT", "Số bản ghi sạch."),
            _col("total_amount", "DECIMAL", "Tổng giá trị."),
        ],
    },
    {
        "name": "datalake-reports", "domain": "Finance", "tier": "Tier.Tier1", "owners": ["demo_owner_exec"],
        "description": "Vùng Reports S3/MinIO lưu manifest đối soát & gói nộp báo cáo cuối ngày.",
        "prefixes": ["gl_daily", "sbv_summary"],
        "columns": [
            _col("observed_for", "DATE", "Ngày báo cáo."),
            _col("report_code", "VARCHAR", "Mã báo cáo."),
            _col("row_count", "INT", "Số dòng báo cáo."),
            _col("checksum_sha256", "VARCHAR", "Mã băm kiểm soát."),
        ],
    },
]

# ---------------------------------------------------------------------------
# SQLite: demo_finance_lake.db (4 tables, 90 days)
# ---------------------------------------------------------------------------
SQLITE_TABLES: list[dict[str, Any]] = [
    {"name": "gl_daily_settlement", "domain": "finance", "description": "Quyết toán sổ cái GL theo ngày (nguồn đối soát SQLite)."},
    {"name": "nostro_recon_daily", "domain": "finance", "description": "Đối soát tài khoản Nostro nguồn vs đích (cấy lệch tiền ở D0)."},
    {"name": "fee_revenue_audit", "domain": "finance", "description": "Kiểm toán doanh thu phí dịch vụ theo ngày và loại phí."},
    {"name": "treasury_fx_rates", "domain": "finance", "description": "Tỷ giá giao dịch Treasury (cấy outlier tỷ giá USD/VND ở D0)."},
]

# ---------------------------------------------------------------------------
# Cross-Storage Lineage Edges (5 hops deep across MinIO, Postgres, MySQL, ClickHouse)
# ---------------------------------------------------------------------------
def _pg_fqn(schema: str, table: str) -> str:
    return f"{PG_SERVICE}.{PG_DB}.{schema}.{table}"


def _mysql_fqn(schema: str, table: str) -> str:
    return f"{MYSQL_SERVICE}.{MYSQL_DB}.{schema}.{table}"


def _ch_fqn(schema: str, table: str) -> str:
    return f"{CH_SERVICE}.{CH_DB}.{schema}.{table}"


def _minio_fqn(bucket: str) -> str:
    return f"{MINIO_SERVICE}.{bucket}"


LINEAGE_EDGES: list[dict[str, Any]] = [
    # Chain 1 (5 hops): MinIO datalake-raw -> PG raw_payment_txn -> stg_payment_enriched -> fct_daily_payment -> rpt_executive_revenue_daily -> rpt_sbv_regulatory_summary
    {"from_type": "container", "from": _minio_fqn("datalake-raw"), "to_type": "table", "to": _pg_fqn("raw", "raw_payment_txn"),
     "columns": [{"from": "amount", "to": "amount"}, {"from": "province_code", "to": "province_code"}]},
    {"from_type": "table", "from": _pg_fqn("raw", "raw_payment_txn"), "to_type": "table", "to": _pg_fqn("stg", "stg_payment_enriched"),
     "columns": [{"from": "amount", "to": "amount"}, {"from": "fee_amt", "to": "fee_amt"}, {"from": "province_code", "to": "province_code"}]},
    {"from_type": "table", "from": _pg_fqn("raw", "raw_account_master"), "to_type": "table", "to": _pg_fqn("stg", "stg_payment_enriched"),
     "columns": [{"from": "account_type", "to": "account_type"}]},
    {"from_type": "table", "from": _pg_fqn("raw", "raw_dim_province"), "to_type": "table", "to": _pg_fqn("stg", "stg_payment_enriched"),
     "columns": [{"from": "region_code", "to": "region_code"}]},
    {"from_type": "table", "from": _pg_fqn("stg", "stg_payment_enriched"), "to_type": "table", "to": _pg_fqn("core", "fct_daily_payment"),
     "columns": [{"from": "amount", "to": "gross_amount"}, {"from": "fee_amt", "to": "total_fee"}, {"from": "net_amount", "to": "net_amount"}]},
    {"from_type": "table", "from": _pg_fqn("core", "fct_daily_payment"), "to_type": "table", "to": _pg_fqn("mart", "rpt_executive_revenue_daily"),
     "columns": [{"from": "gross_amount", "to": "total_revenue"}, {"from": "total_fee", "to": "total_fee"}]},
    {"from_type": "table", "from": _pg_fqn("mart", "rpt_executive_revenue_daily"), "to_type": "table", "to": _pg_fqn("mart", "rpt_sbv_regulatory_summary"),
     "columns": [{"from": "total_revenue", "to": "total_revenue"}, {"from": "gl_diff_amount", "to": "total_gl_diff"}]},

    # Chain 2: PG KYC & Loan chains
    {"from_type": "table", "from": _pg_fqn("raw", "raw_customer_kyc"), "to_type": "table", "to": _pg_fqn("stg", "stg_customer_clean"),
     "columns": [{"from": "national_id", "to": "national_id"}, {"from": "phone", "to": "phone"}]},
    {"from_type": "table", "from": _pg_fqn("raw", "raw_dim_province"), "to_type": "table", "to": _pg_fqn("stg", "stg_customer_clean"),
     "columns": [{"from": "province_name", "to": "province_name"}]},
    {"from_type": "table", "from": _pg_fqn("stg", "stg_customer_clean"), "to_type": "table", "to": _pg_fqn("core", "dim_customer_360"),
     "columns": [{"from": "national_id", "to": "national_id"}]},
    {"from_type": "table", "from": _pg_fqn("raw", "raw_loan_repayment"), "to_type": "table", "to": _pg_fqn("stg", "stg_loan_enriched"),
     "columns": [{"from": "principal_amt", "to": "principal_amt"}, {"from": "interest_amt", "to": "interest_amt"}]},
    {"from_type": "table", "from": _pg_fqn("stg", "stg_loan_enriched"), "to_type": "table", "to": _pg_fqn("core", "fct_credit_risk_daily"),
     "columns": [{"from": "principal_amt", "to": "total_principal"}]},
    {"from_type": "table", "from": _pg_fqn("core", "fct_credit_risk_daily"), "to_type": "table", "to": _pg_fqn("mart", "rpt_sbv_regulatory_summary"),
     "columns": [{"from": "npl_count", "to": "npl_count"}]},

    # Chain 3: MySQL ecom_oltp -> ecom_mart -> Postgres GL/Exec
    {"from_type": "table", "from": _mysql_fqn("ecom_oltp", "customers"), "to_type": "table", "to": _mysql_fqn("ecom_mart", "v_customer_ltv"), "columns": []},
    {"from_type": "table", "from": _mysql_fqn("ecom_oltp", "orders"), "to_type": "table", "to": _mysql_fqn("ecom_mart", "v_order_fulfillment"), "columns": []},
    {"from_type": "table", "from": _mysql_fqn("ecom_oltp", "payments"), "to_type": "table", "to": _mysql_fqn("ecom_mart", "v_order_fulfillment"), "columns": []},
    {"from_type": "table", "from": _mysql_fqn("ecom_oltp", "shipments"), "to_type": "table", "to": _mysql_fqn("ecom_mart", "v_order_fulfillment"), "columns": []},
    {"from_type": "table", "from": _mysql_fqn("ecom_oltp", "orders"), "to_type": "table", "to": _mysql_fqn("ecom_mart", "rpt_daily_gmv"),
     "columns": [{"from": "total_amt", "to": "gmv_amount"}]},
    {"from_type": "table", "from": _mysql_fqn("ecom_oltp", "payments"), "to_type": "table", "to": _mysql_fqn("ecom_mart", "rpt_daily_gmv"),
     "columns": [{"from": "paid_amt", "to": "paid_amount"}]},
    {"from_type": "table", "from": _mysql_fqn("ecom_mart", "rpt_daily_gmv"), "to_type": "table", "to": _pg_fqn("mart", "rpt_finance_gl_reconciliation"), "columns": []},
    {"from_type": "table", "from": _pg_fqn("mart", "rpt_finance_gl_reconciliation"), "to_type": "table", "to": _pg_fqn("mart", "rpt_executive_revenue_daily"),
     "columns": [{"from": "diff_amount", "to": "gl_diff_amount"}]},

    # Chain 4: ClickHouse telemetry -> Digital conversion -> Postgres Exec + MinIO reports
    {"from_type": "table", "from": _ch_fqn("analytics_olap", "raw_app_events"), "to_type": "table", "to": _ch_fqn("analytics_olap", "agg_channel_funnel_daily"), "columns": []},
    {"from_type": "table", "from": _ch_fqn("analytics_olap", "raw_sms_otp_delivery"), "to_type": "table", "to": _ch_fqn("analytics_olap", "v_otp_sla_daily"), "columns": []},
    {"from_type": "table", "from": _ch_fqn("analytics_olap", "agg_channel_funnel_daily"), "to_type": "table", "to": _ch_fqn("analytics_olap", "rpt_digital_conversion"), "columns": []},
    {"from_type": "table", "from": _ch_fqn("analytics_olap", "v_otp_sla_daily"), "to_type": "table", "to": _ch_fqn("analytics_olap", "rpt_digital_conversion"), "columns": []},
    {"from_type": "table", "from": _ch_fqn("analytics_olap", "raw_api_gateway_logs"), "to_type": "table", "to": _ch_fqn("analytics_olap", "rpt_digital_conversion"), "columns": []},
    {"from_type": "table", "from": _ch_fqn("analytics_olap", "rpt_digital_conversion"), "to_type": "table", "to": _pg_fqn("mart", "rpt_executive_revenue_daily"), "columns": []},
    {"from_type": "table", "from": _pg_fqn("mart", "rpt_sbv_regulatory_summary"), "to_type": "container", "to": _minio_fqn("datalake-reports"), "columns": []},
    {"from_type": "container", "from": _minio_fqn("datalake-raw"), "to_type": "container", "to": _minio_fqn("datalake-curated"), "columns": []},
]

# ---------------------------------------------------------------------------
# Catalog of Injected Real DQ Anomalies (90 days, anomalies in last 7 days)
# ---------------------------------------------------------------------------
DQ_ANOMALY_CATALOG: list[dict[str, str]] = [
    {"engine": "postgresql", "dq_code": "DQ-01", "table": "raw.raw_loan_repayment", "detail": "Trễ freshness 6 giờ so với SLA 05:00 ở D0 (đồng thời thiếu owner)."},
    {"engine": "postgresql", "dq_code": "DQ-02", "table": "raw.raw_payment_txn", "detail": "Sụt 45% số dòng ngày D0, lan truyền xuống stg/core/mart."},
    {"engine": "postgresql", "dq_code": "DQ-03", "table": "raw.raw_customer_kyc", "detail": "Tỷ lệ NULL national_id & phone tăng từ ~0.3% lên ~18.5% ở D0."},
    {"engine": "postgresql", "dq_code": "DQ-04", "table": "raw.raw_payment_txn", "detail": "Trùng lặp ~12% txn_id do retry ETL ở D0."},
    {"engine": "postgresql", "dq_code": "DQ-05", "table": "raw.raw_payment_txn", "detail": "Giá trị amount < 0 và currency='XXX'; raw_customer_kyc có national_id sai 12 số."},
    {"engine": "postgresql", "dq_code": "DQ-06", "table": "raw.raw_payment_txn", "detail": "Lỗi nhất quán fee_amt > amount ở D0."},
    {"engine": "postgresql", "dq_code": "DQ-07", "table": "raw.raw_payment_txn", "detail": "Mã tỉnh orphan province_code='99' không có trong raw_dim_province."},
    {"engine": "postgresql", "dq_code": "DQ-08", "table": "raw.raw_payment_txn", "detail": "PSI drift phân phối amount & channel trong 3 ngày gần nhất."},
    {"engine": "postgresql", "dq_code": "DQ-11", "table": "mart.rpt_finance_gl_reconciliation", "detail": "Silent Failure: khớp số dòng nhưng lệch tổng tiền nguồn vs GL."},
    {"engine": "postgresql", "dq_code": "DQ-14", "table": "raw.raw_payment_txn", "detail": "Mất trắng phân đoạn province_code='HN' ngày D0."},
    {"engine": "postgresql", "dq_code": "DQ-15", "table": "raw.raw_customer_kyc", "detail": "Gradual drift NULL email: 0.5% -> 5.0% liên tục 7 ngày (bắt bởi CUSUM)."},
    {"engine": "mysql", "dq_code": "DQ-04", "table": "ecom_oltp.orders", "detail": "Trùng ~10% order_id, shipping_fee < 0, thiếu kênh APP_IOS ngày D0."},
    {"engine": "mysql", "dq_code": "DQ-03", "table": "ecom_oltp.customers", "detail": "Tỷ lệ NULL customer_email tăng lên ~16% ở D0."},
    {"engine": "mysql", "dq_code": "DQ-06", "table": "ecom_oltp.shipments", "detail": "Lỗi logic delivered_at < shipped_at ở D-1 và D0."},
    {"engine": "mysql", "dq_code": "DQ-11", "table": "ecom_mart.rpt_daily_gmv", "detail": "Lệch tổng GMV vs paid_amount ngày D0."},
    {"engine": "clickhouse", "dq_code": "DQ-02", "table": "analytics_olap.raw_app_events", "detail": "Sụt ~60% sự kiện iOS ở D0 & drift NULL user_id trong 7 ngày."},
    {"engine": "clickhouse", "dq_code": "DQ-08", "table": "analytics_olap.raw_api_gateway_logs", "detail": "Spike lỗi 5xx & dịch chuyển phân phối latency_ms (owner inactive)."},
    {"engine": "clickhouse", "dq_code": "DQ-05", "table": "analytics_olap.raw_sms_otp_delivery", "detail": "Giá trị âm otp_delivery_ms & trễ freshness 4h ở D0."},
    {"engine": "minio", "dq_code": "DQ-03", "table": "datalake-raw/banking", "detail": "Thiếu phân vùng dt=D0 và chứa dòng CSV lỗi định dạng ở D-1."},
    {"engine": "sqlite", "dq_code": "DQ-11", "table": "nostro_recon_daily", "detail": "Lệch đối soát Nostro & outlier tỷ giá USD/VND (treasury_fx_rates) ở D0."},
]

# ---------------------------------------------------------------------------
# Starter EW Monitors (spanning all 4 queryable DB engines)
# ---------------------------------------------------------------------------
STARTER_MONITORS: list[dict[str, Any]] = [
    {
        "monitor_id": "MON-DEMO-PG-VOL",
        "alert_code": "DQ02-T01",
        "name_vi": "[PG] Sụt volume giao dịch raw_payment_txn",
        "asset_fqn": _pg_fqn("raw", "raw_payment_txn"),
        "conn_id": PG_SERVICE,
        "schema_name": "raw",
        "table_name": "raw_payment_txn",
        "column_name": "txn_id",
        "metric": "rows_inserted",
        "available_metrics": ["rows_inserted"],
        "mode": "ACTIVE",
        "tier": 1,
    },
    {
        "monitor_id": "MON-DEMO-PG-NULL",
        "alert_code": "DQ03-T01",
        "name_vi": "[PG] Tỷ lệ NULL CCCD raw_customer_kyc",
        "asset_fqn": _pg_fqn("raw", "raw_customer_kyc"),
        "conn_id": PG_SERVICE,
        "schema_name": "raw",
        "table_name": "raw_customer_kyc",
        "column_name": "national_id",
        "metric": "null_rate",
        "available_metrics": ["null_rate"],
        "max_allowed": 0.05,
        "mode": "ACTIVE",
        "tier": 1,
    },
    {
        "monitor_id": "MON-DEMO-PG-DUP",
        "alert_code": "DQ04-T01",
        "name_vi": "[PG] Trùng lặp txn_id raw_payment_txn",
        "asset_fqn": _pg_fqn("raw", "raw_payment_txn"),
        "conn_id": PG_SERVICE,
        "schema_name": "raw",
        "table_name": "raw_payment_txn",
        "column_name": "txn_id",
        "metric": "duplicate_count",
        "available_metrics": ["duplicate_count"],
        "max_allowed": 0.01,
        "mode": "ACTIVE",
        "tier": 1,
    },
    {
        "monitor_id": "MON-DEMO-PG-SEG",
        "alert_code": "DQ14-T01",
        "name_vi": "[PG] Phủ phân đoạn tỉnh raw_payment_txn",
        "asset_fqn": _pg_fqn("raw", "raw_payment_txn"),
        "conn_id": PG_SERVICE,
        "schema_name": "raw",
        "table_name": "raw_payment_txn",
        "column_name": "province_code",
        "metric": "segment_row_count",
        "available_metrics": ["segment_row_count"],
        "rule_spec": {"segment_col": "province_code"},
        "mode": "ACTIVE",
        "tier": 1,
    },
    {
        "monitor_id": "MON-DEMO-PG-VAL",
        "alert_code": "DQ05-T01",
        "name_vi": "[PG] Giá trị amount âm raw_payment_txn",
        "asset_fqn": _pg_fqn("raw", "raw_payment_txn"),
        "conn_id": PG_SERVICE,
        "schema_name": "raw",
        "table_name": "raw_payment_txn",
        "column_name": "amount",
        "metric": "rule_fail_rate",
        "available_metrics": ["rule_fail_rate"],
        "rule_spec": {"rule_type": "range", "min_val": 0},
        "max_allowed": 0.001,
        "mode": "ACTIVE",
        "tier": 1,
    },
    {
        "monitor_id": "MON-DEMO-MY-DUP",
        "alert_code": "DQ04-T01",
        "name_vi": "[MySQL] Trùng lặp order_id ecom_oltp.orders",
        "asset_fqn": _mysql_fqn("ecom_oltp", "orders"),
        "conn_id": MYSQL_SERVICE,
        "schema_name": "ecom_oltp",
        "table_name": "orders",
        "column_name": "order_id",
        "metric": "duplicate_count",
        "available_metrics": ["duplicate_count"],
        "max_allowed": 0.01,
        "mode": "ACTIVE",
        "tier": 1,
    },
    {
        "monitor_id": "MON-DEMO-MY-NULL",
        "alert_code": "DQ03-T01",
        "name_vi": "[MySQL] Tỷ lệ NULL email ecom_oltp.customers",
        "asset_fqn": _mysql_fqn("ecom_oltp", "customers"),
        "conn_id": MYSQL_SERVICE,
        "schema_name": "ecom_oltp",
        "table_name": "customers",
        "column_name": "customer_email",
        "metric": "null_rate",
        "available_metrics": ["null_rate"],
        "max_allowed": 0.05,
        "mode": "ACTIVE",
        "tier": 2,
    },
    {
        "monitor_id": "MON-DEMO-CH-NULL",
        "alert_code": "DQ03-T01",
        "name_vi": "[ClickHouse] Drift NULL user_id raw_app_events",
        "asset_fqn": _ch_fqn("analytics_olap", "raw_app_events"),
        "conn_id": CH_SERVICE,
        "schema_name": "analytics_olap",
        "table_name": "raw_app_events",
        "column_name": "user_id",
        "metric": "null_rate",
        "available_metrics": ["null_rate"],
        "max_allowed": 0.02,
        "mode": "ACTIVE",
        "tier": 1,
    },
    {
        "monitor_id": "MON-DEMO-CH-VAL",
        "alert_code": "DQ05-T01",
        "name_vi": "[ClickHouse] OTP latency âm raw_sms_otp_delivery",
        "asset_fqn": _ch_fqn("analytics_olap", "raw_sms_otp_delivery"),
        "conn_id": CH_SERVICE,
        "schema_name": "analytics_olap",
        "table_name": "raw_sms_otp_delivery",
        "column_name": "otp_delivery_ms",
        "metric": "rule_fail_rate",
        "available_metrics": ["rule_fail_rate"],
        "rule_spec": {"rule_type": "range", "min_val": 0},
        "max_allowed": 0.0,
        "mode": "ACTIVE",
        "tier": 1,
    },
    {
        "monitor_id": "MON-DEMO-SQ-RECON",
        "alert_code": "DQ11-T01",
        "name_vi": "[SQLite] Đối soát Nostro nguồn vs đích",
        "asset_fqn": _pg_fqn("mart", "rpt_finance_gl_reconciliation"),
        "conn_id": SQLITE_CONN_ID,
        "schema_name": "main",
        "table_name": "nostro_recon_daily",
        "column_name": "source_amount",
        "metric": "source_total",
        "available_metrics": ["source_total", "target_total"],
        "rule_spec": {"target_table": "gl_daily_settlement", "source_amount_col": "source_amount", "target_amount_col": "settled_amount"},
        "mode": "ACTIVE",
        "tier": 1,
    },
]
