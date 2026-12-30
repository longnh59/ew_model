"""SP-26: bộ dữ liệu đủ tầng, có lineage và lỗi mẫu cho cả 32 mẫu cảnh báo. Chạy qua: bash sp24.sh <pha>.

Pha:
  full-load   tạo schema ew_qa_full (26 bảng, 35 kỳ), khai báo bảng, pipeline, dashboard, lineage lên OpenMetadata, gắn bảng trong EW;
              khai báo lại các cạnh lineage còn thiếu của bộ demo nhiều kho
  full-check  tạo 32 giám sát, đo trên dữ liệu sạch, rồi lần lượt gây từng lỗi, đo, trả lại dữ liệu. Cuối pha gây lại toàn bộ lỗi để xem trên giao diện,
              thêm một tỷ lệ trống tăng dần để thấy dự báo
  full-fix    nạp lại dữ liệu đúng cho kỳ lỗi, để bấm Đo lại và đóng sự cố
  full-clean  tắt giám sát, đóng sự cố; thêm --drop-schema để xóa schema và các khai báo trong OpenMetadata

Chỉ ghi vào schema ew_qa_full và các khai báo của bộ demo. Mọi dòng dữ liệu là tổng hợp.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
import sys
from typing import Any
import urllib.parse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog_spec as spec
import sp24_acceptance as a

SCHEMA, MARK, DAYS = "ew_qa_full", "SP-26 QA: dữ liệu tổng hợp, được phép xóa", 35
a.STATE, a.RESULT = a.OUT / "sp26_state.json", a.OUT / "sp26_result.json"
FQN = f"{a.DB_FQN}.{SCHEMA}"
PIPE_SVC, DASH_SVC = "ew_qa_full_pipeline", "ew_qa_full_bi"


def r(key: str, mod: int) -> str:
    """Số giả ngẫu nhiên cố định theo khóa, dòng i và kỳ d: nạp lại cho đúng giá trị cũ."""
    return f"((hashtext('{key}'||i||%(d)s)::bigint & 2147483647) %% {mod})"


pick = lambda key, *v: f"(ARRAY[{','.join(repr(x) for x in v)}])[1+{r(key, len(v))}]"
gen = lambda n: f"FROM generate_series(1,{n}) i"
DAY = "to_char(%(d)s::date,'YYMMDD')"
PROVINCE = pick("prov", "HN", "HCM", "DN", "HP", "CT")
CHANNEL = pick("chan", "APP", "APP", "APP", "APP", "APP", "WEB", "WEB", "WEB", "POS", "ATM")
U = "%(u)s::timestamp"

# tên: (cột, câu sinh một kỳ, bảng nguồn). Bảng sau đọc bảng trước nên lỗi ở nguồn lan xuống khi nạp lại
TABLES: dict[str, tuple[str, str, list[str]]] = {
    "src_customer": ("customer_id varchar(20), observed_for date, email varchar(80), phone varchar(20), segment varchar(20), province varchar(10), updated_at timestamp",
                     f"SELECT 'C'||lpad(i::text,5,'0'), %(d)s::date, 'kh'||i||'@example.test', '09'||lpad({r('ph', 99999999)}::text,8,'0'), {pick('seg', 'RETAIL', 'SME', 'CORP')}, {PROVINCE}, {U} {gen(400)}", []),
    "src_account": ("account_id varchar(20), observed_for date, customer_id varchar(20), branch_code varchar(10), currency varchar(3), opened_on date, closed_on date, status varchar(20), updated_at timestamp",
                    f"SELECT 'A'||lpad(i::text,5,'0'), %(d)s::date, 'C'||lpad(i::text,5,'0'), 'B'||lpad((1+{r('br', 12)})::text,2,'0'), {pick('cur', 'VND', 'VND', 'USD')}, date '2024-01-01'+{r('op', 300)}::int, date '2025-01-01'+{r('cl', 300)}::int, 'OPEN', {U} {gen(400)}", ["dim_branch"]),
    "src_payment": ("txn_id varchar(30), observed_for date, account_id varchar(20), customer_id varchar(20), channel varchar(10), amount numeric(18,2), status varchar(20), event_time timestamp, ingestion_time timestamp, updated_at timestamp",
                    f"SELECT 'T'||{DAY}||lpad(i::text,5,'0'), %(d)s::date, 'A'||lpad((1+{r('acc', 400)})::text,5,'0'), 'C'||lpad((1+{r('cus', 400)})::text,5,'0'), {CHANNEL}, 10+{r('amt', 90000)}/100.0, CASE WHEN {r('st', 100)}<3 THEN 'FAILED' ELSE 'SUCCESS' END, e, e+interval '5 minutes', {U} FROM (SELECT i, %(d)s::timestamp + ({r('ev', 72000)}||' seconds')::interval AS e {gen(600)}) q", []),
    "src_order": ("order_id varchar(30), observed_for date, customer_id varchar(20), province varchar(10), status varchar(20), total_amount numeric(18,2), updated_at timestamp",
                  f"SELECT 'O'||{DAY}||lpad(i::text,5,'0'), %(d)s::date, 'C'||lpad((1+{r('oc', 400)})::text,5,'0'), {PROVINCE}, {pick('os', 'PAID', 'PAID', 'PAID', 'SHIPPED', 'CANCELLED')}, 2*(50+{r('ot', 5000)}/100.0), {U} {gen(500)}", []),
    "src_order_item": ("item_id varchar(30), observed_for date, order_id varchar(30), quantity integer, line_amount numeric(18,2), updated_at timestamp",
                       "SELECT order_id||'-'||k, observed_for, order_id, 1, total_amount/2, updated_at FROM {s}.src_order CROSS JOIN generate_series(1,2) k WHERE observed_for=%(d)s", ["src_order"]),
    "src_loan": ("loan_id varchar(20), observed_for date, customer_id varchar(20), principal numeric(18,2), outstanding numeric(18,2), status varchar(20), approved_by varchar(30), updated_at timestamp",
                 f"SELECT 'L'||lpad(i::text,5,'0'), %(d)s::date, 'C'||lpad(i::text,5,'0'), 1000+{r('pr', 9000)}, 100+{r('ou', 900)}, {pick('ls', 'APPROVED', 'APPROVED', 'PENDING')}, 'officer_'||(i%%7), {U} {gen(300)}", []),
    "src_fx_rate": ("rate_id varchar(20), observed_for date, currency varchar(3), rate numeric(18,4), updated_at timestamp",
                    f"SELECT 'R'||i, %(d)s::date, {pick('fc', 'USD', 'EUR', 'JPY')}, 20000+{r('fx', 500)}, {U} {gen(60)}", []),
    "stg_customer": ("customer_id varchar(20), observed_for date, email varchar(80), segment varchar(20), province varchar(10), updated_at timestamp",
                     "SELECT customer_id, observed_for, lower(email), segment, province, updated_at FROM {s}.src_customer WHERE observed_for=%(d)s", ["src_customer"]),
    "stg_account": ("account_id varchar(20), observed_for date, customer_id varchar(20), branch_code varchar(10), opened_on date, closed_on date, status varchar(20), updated_at timestamp",
                    "SELECT account_id, observed_for, customer_id, branch_code, opened_on, closed_on, status, updated_at FROM {s}.src_account WHERE observed_for=%(d)s", ["src_account"]),
    "stg_payment": ("txn_id varchar(30), observed_for date, customer_id varchar(20), channel varchar(10), amount numeric(18,2), status varchar(20), event_time timestamp, ingestion_time timestamp, updated_at timestamp",
                    "SELECT txn_id, observed_for, customer_id, channel, amount, status, event_time, ingestion_time, updated_at FROM {s}.src_payment WHERE observed_for=%(d)s", ["src_payment"]),
    "stg_order": ("order_id varchar(30), observed_for date, customer_id varchar(20), province varchar(10), status varchar(20), total_amount numeric(18,2), updated_at timestamp",
                  "SELECT * FROM {s}.src_order WHERE observed_for=%(d)s", ["src_order"]),
    "stg_loan": ("loan_id varchar(20), observed_for date, customer_id varchar(20), outstanding numeric(18,2), status varchar(20), updated_at timestamp",
                 "SELECT loan_id, observed_for, customer_id, outstanding, status, updated_at FROM {s}.src_loan WHERE observed_for=%(d)s", ["src_loan"]),
    "core_customer": ("customer_id varchar(20), observed_for date, email varchar(80), segment varchar(20), province varchar(10), updated_at timestamp",
                      "SELECT customer_id, observed_for, email, segment, province, updated_at FROM {s}.stg_customer WHERE observed_for=%(d)s", ["stg_customer", "stg_account"]),
    "core_payment": ("txn_id varchar(30), observed_for date, customer_id varchar(20), channel varchar(10), amount numeric(18,2), currency varchar(3), rate numeric(18,4), amount_vnd numeric(20,2), expected_vnd numeric(20,2), updated_at timestamp",
                     "SELECT txn_id, observed_for, customer_id, channel, amount, 'USD', 25000, amount*25000, amount*25000, updated_at FROM {s}.stg_payment WHERE observed_for=%(d)s", ["stg_payment", "src_fx_rate"]),
    "core_order": ("order_id varchar(30), observed_for date, customer_id varchar(20), province varchar(10), status varchar(20), total_amount numeric(18,2), updated_at timestamp",
                   "SELECT order_id, observed_for, customer_id, province, status, total_amount, updated_at FROM {s}.stg_order WHERE observed_for=%(d)s", ["stg_order", "src_order_item", "core_customer"]),
    "core_balance": ("account_id varchar(20), observed_for date, opening_amt numeric(18,2), movement_amt numeric(18,2), closing_amt numeric(18,2), expected_closing_amt numeric(18,2), updated_at timestamp",
                     f"SELECT 'A'||lpad(i::text,5,'0'), %(d)s::date, o, m, o+m, o+m, {U} FROM (SELECT i, 1000+{r('ob', 9000)} AS o, {r('mv', 500)} AS m {gen(400)}) q", ["stg_account", "stg_payment"]),
    "core_loan": ("loan_id varchar(20), observed_for date, customer_id varchar(20), outstanding numeric(18,2), status varchar(20), updated_at timestamp",
                  "SELECT * FROM {s}.stg_loan WHERE observed_for=%(d)s", ["stg_loan", "core_customer"]),
    "mart_finance_ledger": ("entry_id varchar(30), observed_for date, amount numeric(18,2), updated_at timestamp",
                            "SELECT txn_id, observed_for, amount, updated_at FROM {s}.core_payment WHERE observed_for=%(d)s", ["core_payment", "core_balance"]),
    "mart_daily_revenue": ("observed_for date, txn_count integer, revenue numeric(20,2), updated_at timestamp",
                           "SELECT observed_for, count(*), sum(amount), max(updated_at) FROM {s}.core_payment WHERE observed_for=%(d)s GROUP BY 1", ["core_payment", "core_order"]),
    "mart_channel_kpi": ("observed_for date, channel varchar(10), txn_count integer, revenue numeric(20,2), updated_at timestamp",
                         "SELECT observed_for, channel, count(*), sum(amount), max(updated_at) FROM {s}.core_payment WHERE observed_for=%(d)s GROUP BY 1,2", ["core_payment"]),
    "mart_province_kpi": ("observed_for date, province varchar(10), order_count integer, gmv numeric(20,2), updated_at timestamp",
                          "SELECT observed_for, province, count(*), sum(total_amount), max(updated_at) FROM {s}.core_order WHERE observed_for=%(d)s GROUP BY 1,2", ["core_order"]),
    "mart_loan_risk": ("observed_for date, status varchar(20), loan_count integer, outstanding numeric(20,2), updated_at timestamp",
                       "SELECT observed_for, status, count(*), sum(outstanding), max(updated_at) FROM {s}.core_loan WHERE observed_for=%(d)s GROUP BY 1,2", ["core_loan"]),
}
BATCH_COLS = "collected_at timestamp, observed_for date, loaded_rows bigint, rate_per_second numeric(18,2), expected_total bigint, batch_started_at timestamp, completed boolean, job_status varchar(20), watermark_ts timestamp, updated_at timestamp"
for _t in ("etl_batch_core", "etl_batch_mart"):
    TABLES[_t] = (BATCH_COLS, f"SELECT %(d)s::timestamp+interval '1 hour'*i, %(d)s::date, 1000000*i, 300, 3000000, %(d)s::timestamp, i=3, CASE WHEN i=3 THEN 'SUCCESS' ELSE 'RUNNING' END, {U}, {U} {gen(3)}", [])
DIMS = {
    "dim_branch": ("branch_code varchar(10), branch_name varchar(60), region_code varchar(10), updated_at timestamp",
                   f"SELECT 'B'||lpad(i::text,2,'0'), 'Chi nhánh '||i, 'R'||(i%%3), {U} {gen(12)}"),
    "dim_channel": ("channel varchar(10), channel_name varchar(60), updated_at timestamp",
                    f"SELECT c, c, {U} FROM unnest(ARRAY['APP','WEB','POS','ATM']) c"),
}
DASHBOARDS = {"bi_revenue_overview": ["mart_daily_revenue", "mart_channel_kpi"], "bi_finance_control": ["mart_finance_ledger", "mart_loan_risk", "mart_province_kpi"]}
PIPELINES = {"job_load_core": "etl_batch_core", "job_build_mart": "etl_batch_mart"}
OWNERLESS = "mart_loan_risk"
IN_D = "WHERE observed_for=%(d)s"
tail = lambda col, *n: f"right({col},1) IN ({','.join(repr(str(x)) for x in n)})"


def case(code: str, table: str, col: str, rule: dict[str, Any], brk: str, note: str = "", history: bool = False) -> dict[str, Any]:
    return {"id": code, "code": code, "table": table, "col": col, "spec": rule, "break": brk, "note": note, "history": history}


CASES = [
    case("DQ01-T01", "src_loan", "", {"warn_lag_min": 1440, "fail_lag_min": 2880}, f"UPDATE {{s}}.src_loan SET updated_at=updated_at-interval '4 days' {IN_D}", "Dữ liệu trễ 4 ngày"),
    case("DQ01-T02", "stg_loan", "", {"warn_lag_min": 1440, "fail_lag_min": 2880}, f"UPDATE {{s}}.stg_loan SET updated_at=updated_at-interval '4 days' {IN_D}", "Watermark đứng yên 4 ngày"),
    case("DQ02-T01", "src_order", "order_id", {"min_rows": 200}, f"DELETE FROM {{s}}.src_order {IN_D} AND NOT {tail('order_id', 1, 2)}", "Mất 80% số dòng"),
    case("DQ02-T02", "stg_order", "order_id", {}, f"INSERT INTO {{s}}.stg_order SELECT * FROM {{s}}.stg_order {IN_D}", "Nạp lặp cả kỳ hai lần", history=True),
    case("DQ03-T01", "src_customer", "email", {"fail_threshold": 0.05}, f"UPDATE {{s}}.src_customer SET email=NULL {IN_D} AND {tail('customer_id', 1, 2, 3)}", "30% email trống"),
    case("DQ03-T02", "mart_province_kpi", "province", {}, f"DELETE FROM {{s}}.mart_province_kpi {IN_D}", "Thiếu cả kỳ"),
    case("DQ04-T01", "src_payment", "txn_id", {}, f"INSERT INTO {{s}}.src_payment SELECT * FROM {{s}}.src_payment {IN_D} AND {tail('txn_id', 7)}", "10% giao dịch bị lặp"),
    case("DQ04-T02", "stg_payment", "txn_id", {}, f"INSERT INTO {{s}}.stg_payment SELECT txn_id,%(d)s::date,customer_id,channel,amount,status,event_time,ingestion_time,updated_at FROM {{s}}.stg_payment WHERE observed_for=%(d)s::date-1 AND {tail('txn_id', 4)}", "Giao dịch kỳ trước nạp lại vào kỳ này"),
    case("DQ05-T01", "src_payment", "amount", {"rule_type": "range", "min_val": 0}, f"UPDATE {{s}}.src_payment SET amount=-amount {IN_D} AND {tail('txn_id', 2)}", "10% số tiền âm"),
    case("DQ05-T02", "src_loan", "", {"rule_type": "conditional_required", "when_col": "status", "when_value": "APPROVED", "require_col": "approved_by"}, f"UPDATE {{s}}.src_loan SET approved_by=NULL {IN_D} AND {tail('loan_id', 1, 2)}", "Khoản đã duyệt thiếu người duyệt"),
    case("DQ06-T01", "core_payment", "", {"consistency_type": "cross_table_compare", "left_col": "amount", "right_col": "amount", "target_table": "stg_payment", "join_key": "txn_id"}, f"UPDATE {{s}}.core_payment SET amount=amount+5 {IN_D} AND {tail('txn_id', 1)}", "10% số tiền khác bảng nguồn"),
    case("DQ06-T02", "core_payment", "", {"consistency_type": "column_compare", "left_col": "amount_vnd", "op": "=", "right_col": "expected_vnd"}, f"UPDATE {{s}}.core_payment SET amount_vnd=amount_vnd/1000 {IN_D} AND {tail('txn_id', 3)}", "10% dòng sai đơn vị tiền"),
    case("DQ07-T01", "src_account", "", {"fk_col": "branch_code", "dim_table": "dim_branch", "dim_pk_col": "branch_code"}, f"UPDATE {{s}}.src_account SET branch_code='B99' {IN_D} AND {tail('account_id', 5)}", "10% mã chi nhánh không tồn tại"),
    case("DQ07-T02", "src_order_item", "", {"fk_col": "order_id", "dim_table": "src_order", "dim_pk_col": "order_id", "max_children_per_parent": 10}, f"INSERT INTO {{s}}.src_order_item SELECT item_id||'x'||k,observed_for,order_id,quantity,line_amount,updated_at FROM {{s}}.src_order_item CROSS JOIN generate_series(1,20) k {IN_D} AND {tail('order_id', 1)}", "Đơn hàng có số dòng chi tiết gấp 20 lần"),
    case("DQ08-T01", "core_payment", "channel", {}, f"UPDATE {{s}}.core_payment SET channel='ATM' {IN_D} AND channel='APP'", "Kênh APP chuyển hết sang ATM"),
    case("DQ08-T02", "core_order", "status", {}, f"UPDATE {{s}}.core_order SET status='UNKNOWN_'||right(order_id,1) {IN_D} AND {tail('order_id', 1, 2, 3)}", "Xuất hiện ba trạng thái lạ"),
    case("DQ09-T01", "stg_customer", "", {}, "ALTER TABLE {s}.stg_customer DROP COLUMN segment", "Mất một cột"),
    case("DQ09-T02", "stg_account", "", {}, "ALTER TABLE {s}.stg_account ALTER COLUMN status SET NOT NULL", "Cột đổi sang bắt buộc nhập"),
    case("DQ10-T01", "etl_batch_core", "", {}, f"UPDATE {{s}}.etl_batch_core SET job_status='FAILED',completed=false,rate_per_second=0,loaded_rows=1200000 {IN_D} AND loaded_rows=3000000", "Job lỗi giữa chừng"),
    case("DQ10-T02", "etl_batch_mart", "", {}, f"UPDATE {{s}}.etl_batch_mart SET job_status='RUNNING',completed=false,rate_per_second=20,loaded_rows=2000000 {IN_D} AND loaded_rows=3000000", "Tốc độ nạp giảm, dự kiến trễ hạn"),
    case("DQ11-T01", "core_payment", "amount", {"target_table": "mart_finance_ledger", "source_amount_col": "amount", "target_amount_col": "amount"}, f"UPDATE {{s}}.mart_finance_ledger SET amount=amount*0.9 {IN_D}", "Sổ cái lệch 10%"),
    case("DQ11-T02", "core_balance", "closing_amt", {"target_table": "core_balance", "source_amount_col": "closing_amt", "target_amount_col": "expected_closing_amt"}, f"UPDATE {{s}}.core_balance SET closing_amt=closing_amt*1.1 {IN_D}", "Đầu kỳ + phát sinh khác cuối kỳ"),
    case("DQ13-T01", "src_payment", "", {"event_time_col": "event_time", "ingestion_time_col": "ingestion_time", "sla_delay_minutes": 60}, f"UPDATE {{s}}.src_payment SET ingestion_time=event_time+interval '5 hours' {IN_D} AND {tail('txn_id', 1, 3, 5)}", "30% dòng về trễ 5 giờ"),
    case("DQ13-T02", "stg_payment", "", {"event_time_col": "event_time", "ingestion_time_col": "ingestion_time", "sla_delay_minutes": 60}, f"UPDATE {{s}}.stg_payment SET event_time=event_time+interval '2 days' {IN_D} AND {tail('txn_id', 1, 2)}", "20% dòng có thời điểm ở tương lai"),
    case("DQ14-T01", "core_order", "", {"segment_col": "province", "expected_segments": ["HN", "HCM", "DN", "HP", "CT"]}, f"DELETE FROM {{s}}.core_order {IN_D} AND province='HN'", "Mất toàn bộ tỉnh HN"),
    case("DQ14-T02", "core_customer", "", {"segment_col": "province", "expected_segments": ["HN", "HCM", "DN", "HP", "CT"], "null_check_col": "email"}, f"UPDATE {{s}}.core_customer SET email=NULL {IN_D} AND province='DN'", "Email trống toàn bộ ở một tỉnh"),
    case("DQ15-T01", "core_order", "", {"amount_col": "total_amount", "null_check_col": "customer_id", "status_col": "status", "fail_status_value": "CANCELLED"}, f"UPDATE {{s}}.core_order SET total_amount=total_amount*0.3 {IN_D}", "Số đơn giữ nguyên, doanh thu giảm 70%"),
    case("DQ15-T02", "stg_payment", "", {"amount_col": "amount", "null_check_col": "customer_id", "status_col": "status", "fail_status_value": "FAILED"}, f"UPDATE {{s}}.stg_payment SET status='FAILED' {IN_D} AND {tail('txn_id', 5, 6, 7, 8)}", "40% giao dịch thất bại"),
    case("DQ16-T01", "core_customer", "", {"required_columns": ["customer_id", "email", "province"], "unique_key_col": "customer_id"}, f"INSERT INTO {{s}}.core_customer SELECT * FROM {{s}}.core_customer {IN_D} AND {tail('customer_id', 9)}", "Khóa bị trùng, trái cam kết"),
    case("DQ16-T02", "src_account", "", {"required_columns": ["account_id", "currency"], "allowed_values": {"currency": ["VND", "USD"]}}, f"UPDATE {{s}}.src_account SET currency='XXX' {IN_D} AND {tail('account_id', 8)}", "Mã tiền tệ ngoài danh mục"),
    # hai mẫu lineage đo sau cùng: chúng cần sự cố đang mở ở bảng nguồn
    case("DQ12-T01", "mart_daily_revenue", "", {}, "", "Bảng nguồn đang có sự cố"),
    case("DQ12-T02", "mart_loan_risk", "", {}, "", "Bảng không có người phụ trách, nguồn đang có sự cố"),
]


def sql(cur, q: str, **kw: Any) -> None:
    cur.execute(q.replace("{s}", SCHEMA), kw or None)


def seed(cur, d: date, now: datetime | None = None) -> None:
    """Nạp lại trọn một kỳ theo đúng thứ tự phụ thuộc."""
    u = now or datetime.combine(d, datetime.min.time()) + timedelta(hours=22)
    for t, (cols, q, _) in TABLES.items():
        names = ",".join(c.split()[0] for c in cols.split(", "))
        sql(cur, f"DELETE FROM {{s}}.{t} WHERE observed_for=%(d)s", d=d)
        sql(cur, f"INSERT INTO {{s}}.{t}({names}) {q}", d=d, u=u)


def vn_now() -> datetime:
    return datetime.now(a.TZ_VN).replace(tzinfo=None, microsecond=0)


def marker(cur) -> str | None:
    cur.execute("SELECT COALESCE(obj_description(oid,'pg_namespace'),'') FROM pg_namespace WHERE nspname=%s", (SCHEMA,))
    row = cur.fetchone()
    return row and row[0]


def need_schema(cur) -> None:
    if marker(cur) != MARK:
        raise SystemExit("Chưa chạy pha full-load.")


def restore_structure(cur) -> None:
    sql(cur, "ALTER TABLE {s}.stg_customer ADD COLUMN IF NOT EXISTS segment varchar(20)")
    sql(cur, "ALTER TABLE {s}.stg_account ALTER COLUMN status DROP NOT NULL")


def om_columns(cols: str) -> list[dict[str, Any]]:
    out = []
    for c in cols.split(", "):
        n, ty = c.split(" ", 1)
        base = ty.split("(")[0]
        kind = {"varchar": "VARCHAR", "numeric": "DECIMAL", "integer": "INT"}.get(base, base.upper())
        out.append({"name": n, "dataType": kind, **({"dataLength": int(ty.split("(")[1][:-1])} if base == "varchar" else {})})
    return out


def om_id(om, kind: str, fqn: str) -> str:
    return str((om.safe_get(f"/{kind}/name/{urllib.parse.quote(fqn, safe='')}") or {}).get("id") or "")


def put_edge(om, src: tuple[str, str], dst: tuple[str, str], columns: list[dict[str, Any]] | None = None) -> str:
    edge: dict[str, Any] = {"fromEntity": {"type": src[0], "id": src[1]}, "toEntity": {"type": dst[0], "id": dst[1]}}
    if columns:
        edge["lineageDetails"] = {"columnsLineage": columns, "source": "Manual"}
    return om.safe_put("/lineage", {"edge": edge})[2]


def demo_lineage(rep, om) -> None:
    """Khai báo lại lineage của bộ demo nhiều kho: cạnh chạm vào view bị mất trên DEV (chưa rõ nguyên nhân)."""
    ok, bad, ids = 0, [], {}
    for e in spec.LINEAGE_EDGES:
        ends = []
        for side in ("from", "to"):
            kind, fqn = e[f"{side}_type"], e[side]
            ids[fqn] = ids.get(fqn) or om_id(om, f"{kind}s", fqn)
            ends.append((kind, ids[fqn]))
        if not all(x[1] for x in ends):
            bad.append("không có trong OpenMetadata: " + ", ".join(e[s] for s, x in zip(("from", "to"), ends) if not x[1]))
            continue
        err = put_edge(om, ends[0], ends[1], [{"fromColumns": [f"{e['from']}.{c['from']}"], "toColumn": f"{e['to']}.{c['to']}"} for c in e.get("columns") or []])
        ok += not err
        bad += [f"{e['from']} -> {e['to']}: {err}"] if err else []
    rep.add("FULL-LIN-DEMO", "Administrator", f"{len(spec.LINEAGE_EDGES)} cạnh của bộ demo", "Khai báo lại lineage", {"ok": ok, "bad": sorted(set(bad))}, "PASS" if not bad else "PARTIAL")


def ph_load(rep, st: dict[str, Any], conn_id: str) -> None:
    with a.pg() as con, con.cursor() as cur:
        if marker(cur) not in (None, MARK):
            raise SystemExit(f"Schema {SCHEMA} đã có và không do chương trình này tạo. Dừng, không ghi gì.")
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
        cur.execute(f"COMMENT ON SCHEMA {SCHEMA} IS '{MARK}'")
        for t, cols in {**{k: v[0] for k, v in DIMS.items()}, **{k: v[0] for k, v in TABLES.items()}}.items():
            cur.execute(f"CREATE TABLE IF NOT EXISTS {SCHEMA}.{t}({cols})")
        restore_structure(cur)
        for t, (_, q) in DIMS.items():
            sql(cur, f"DELETE FROM {{s}}.{t}")
            sql(cur, f"INSERT INTO {{s}}.{t} {q}", u=vn_now(), d=a.day0())
        for i in reversed(range(DAYS)):
            seed(cur, a.day0() - timedelta(days=i), vn_now() if i == 0 else None)
        ro = a.os.environ.get("DEMO_PG_RO_USER", "dwh_ro")
        if not ro.replace("_", "").isalnum():
            raise SystemExit("Tên người dùng chỉ đọc không hợp lệ")
        cur.execute(f'GRANT USAGE ON SCHEMA {SCHEMA} TO "{ro}"')
        cur.execute(f'GRANT SELECT ON ALL TABLES IN SCHEMA {SCHEMA} TO "{ro}"')
        cur.execute(f"SELECT count(*), count(DISTINCT observed_for) FROM {SCHEMA}.core_payment")
        n, days = cur.fetchone()
    names = {**{k: v[0] for k, v in DIMS.items()}, **{k: v[0] for k, v in TABLES.items()}}
    rep.check("FULL-DATA", "QA", f"schema {SCHEMA}", f"{len(names)} bảng, {DAYS} kỳ", days == DAYS and n > 0, {"core_payment": n, "days": days})

    om = a.om_admin()
    team = {"id": om.req("GET", f"/teams/name/{a.TEAM}")["id"], "type": "team"}
    errs, ids = [], {}
    ok, _, err = om.safe_put("/databaseSchemas", {"name": SCHEMA, "database": a.DB_FQN, "description": MARK})
    errs += [] if ok else [err]
    for t, cols in names.items():
        ok, obj, err = om.safe_put("/tables", {"name": t, "databaseSchema": FQN, "tableType": "Regular", "description": MARK, "domains": ["Banking"],
                                               "columns": om_columns(cols), **({} if t == OWNERLESS else {"owners": [team]})})
        ids[t] = obj.get("id")
        errs += [] if ok else [f"{t}: {err}"]
    extra = {"pipelines": {}, "dashboards": {}}
    for kind, svc_path, svc, svc_type, items in (("pipelines", "pipelineServices", PIPE_SVC, "CustomPipeline", PIPELINES), ("dashboards", "dashboardServices", DASH_SVC, "CustomDashboard", DASHBOARDS)):
        ok, _, err = om.safe_put(f"/services/{svc_path}", {"name": svc, "serviceType": svc_type, "description": MARK})
        errs += [] if ok else [f"{svc}: {err}"]
        for name in items if ok else ():
            ok2, obj, err = om.safe_put(f"/{kind}", {"name": name, "service": svc, "description": MARK, "domains": ["Banking"], "owners": [team]})
            extra[kind][name] = obj.get("id")
            errs += [] if ok2 else [f"{name}: {err}"]
    st["om_tables"], st["om_extra"] = {k: v for k, v in ids.items() if v}, extra
    a.save_state(st)
    rep.check("FULL-OM", "Administrator", f"{len(names)} bảng, 2 pipeline, 2 dashboard", "Khai báo lên OpenMetadata", not errs, errs or "đủ")

    edges = [(("table", ids[s]), ("table", ids[t])) for t, (_, _, src) in TABLES.items() for s in src if ids.get(s) and ids.get(t)]
    edges += [(("table", ids["dim_channel"]), ("table", ids["mart_channel_kpi"]))]
    edges += [(("table", ids[s]), ("dashboard", extra["dashboards"][d])) for d, src in DASHBOARDS.items() for s in src if extra["dashboards"].get(d)]
    edges += [(("pipeline", extra["pipelines"][p]), ("table", ids[t])) for p, t in PIPELINES.items() if extra["pipelines"].get(p)]
    bad = [e for e in (put_edge(om, *x) for x in edges) if e]
    rep.check("FULL-LIN", "Administrator", f"{len(edges)} cạnh lineage", "Khai báo đủ lineage", not bad, bad or len(edges))
    demo_lineage(rep, om)

    ew = a.sessions()["admin"]
    code, r1 = ew.call("POST", "/api/v2/openmetadata/sync", {"force": True})
    rep.check("FULL-SYNC", "Administrator", "đồng bộ OpenMetadata", "HTTP 200", code == 200, r1.get("sync") or r1)
    detail = ew.call("GET", "/api/v2/assets/" + urllib.parse.quote(f"{FQN}.src_payment", safe=""))[1]
    rep.check("FULL-LIN-EW", "Administrator", "src_payment", "EW thấy bảng downstream tới tận mart", f"{FQN}.mart_daily_revenue" in (detail.get("downstreams") or []), detail.get("downstreams"))
    conns = ew.call("GET", "/api/v2/config/center")[1].get("db_connections") or []
    cand = [c for c in conns if (c["conn_id"] == conn_id if conn_id else (c.get("config") or c).get("database") == spec.PG_DB and c.get("status") != "DISABLED")]
    cand.sort(key=lambda c: c.get("status") != "CONNECTED")
    if not cand:
        rep.add("FULL-MAP", "Administrator", "gắn bảng", "Có kết nối bank_dwh", [c.get("conn_id") for c in conns], "BLOCKED")
        return
    st["conn_id"] = cand[0]["conn_id"]
    ew.call("POST", f"/api/v2/config/databases/{st['conn_id']}/test", {"live_access": True})
    items = [{"om_entity_id": i, "om_entity_type": "table", "fqn": f"{FQN}.{t}", "service_name": spec.PG_SERVICE, "database_name": spec.PG_DB, "schema_name": SCHEMA,
              "table_name": t, "physical_schema": SCHEMA, "physical_table": t, "domain": "banking", "owners": [] if t == OWNERLESS else [a.TEAM]} for t, i in st["om_tables"].items()]
    code, r2 = ew.call("POST", "/api/v2/sources/om-import/commit", {"conn_id": st["conn_id"], "entities": items, "confirmed": True})
    st["mappings"] = [m["mapping_id"] for m in r2.get("imported") or []] or st["mappings"]
    a.save_state(st)
    rep.check("FULL-MAP", "Administrator", f"gắn {len(items)} bảng với {st['conn_id']}", "Gắn đủ bảng", code in (200, 201) and len(st["mappings"]) == len(items), {"http": code, "n": len(st["mappings"]), "error": r2.get("error") or r2.get("errors")})


def ph_check(rep, st: dict[str, Any]) -> None:
    ew, d = a.sessions()["admin"], a.day0()
    close_incidents(ew, st)  # chạy lại: sự cố của lần trước làm hai mẫu lineage báo sai trên dữ liệu sạch
    tpls = {t["alert_code"]: t for t in ew.call("GET", "/api/v2/monitors")[1]["templates"]}
    lost = sorted(set(tpls) - {c["code"] for c in CASES})
    rep.check("FULL-COVER", "QA", f"{len(tpls)} mẫu cảnh báo", "Mẫu nào cũng có tình huống", not lost, lost or "đủ")
    with a.pg() as con, con.cursor() as cur:
        need_schema(cur)
        restore_structure(cur)
        seed(cur, d - timedelta(days=1))
        seed(cur, d, vn_now())

        def prepare(c: dict[str, Any]) -> tuple[str, Any]:
            t = tpls[c["code"]]
            body = {"alert_code": c["code"], "name_vi": f"[TEST] {c['code']} {c['note']}", "asset_fqn": f"{FQN}.{c['table']}", "conn_id": st["conn_id"], "schema_name": SCHEMA,
                    "table_name": c["table"], "column_name": c["col"], "metric": t["required_metrics"][0], "available_metrics": t["required_metrics"], "partition_col": "observed_for",
                    "watermark_col": "updated_at", "rule_spec": c["spec"], "tier": 3, "mode": "SHADOW", **({"monitor_id": st["monitors"][c["id"]]} if c["id"] in st["monitors"] else {})}
            if body.get("monitor_id") and c["code"][:4] in ("DQ08", "DQ09"):
                body["rule_spec"] = {**c["spec"], "reset_baseline": "true"}
            code, got = ew.call("POST", "/api/v2/monitors", body)
            mid = got.get("monitor_id")
            if not mid:
                return "", {"http": code, "error": got.get("error"), "fields": got.get("field_errors")}
            if c["history"]:
                ew.call("POST", f"/api/v2/monitors/{mid}/backfill", {"start_date": (d - timedelta(days=30)).isoformat(), "end_date": (d - timedelta(days=1)).isoformat()})
            code, got = ew.call("POST", f"/api/v2/monitors/{mid}/action", {"action": "activate"})
            return mid, None if code == 200 else {"http": code, "error": got.get("error")}

        with ThreadPoolExecutor(4) as ex:
            made = dict(zip((c["id"] for c in CASES), ex.map(prepare, CASES)))
            st["monitors"].update({k: m for k, (m, _) in made.items() if m})
            a.save_state(st)
            live = [c for c in CASES if made[c["id"]][0] and not made[c["id"]][1]]
            clean = dict(zip((c["id"] for c in live), ex.map(lambda c: a.run_monitor(ew, made[c["id"]][0], d), live)))
        hurt = {}
        for c in live:  # mỗi lần chỉ có một lỗi trong dữ liệu, nên báo động chắc chắn do đúng lỗi đó
            if c["break"]:
                sql(cur, c["break"], d=d)
            hurt[c["id"]] = a.run_monitor(ew, made[c["id"]][0], d)
            if c["break"]:
                restore_structure(cur)
                seed(cur, d, vn_now())
        for c in CASES:  # để lại toàn bộ lỗi cho người xem trên giao diện
            if c["break"]:
                sql(cur, c["break"], d=d)
        # Tỷ lệ trống tăng đều 0,5% mỗi kỳ, kỳ cuối 9,5% vẫn dưới ngưỡng 10%: chưa có sự cố nhưng phải có dự báo
        for k in range(14):
            sql(cur, "UPDATE {s}.stg_order SET province=NULL WHERE observed_for=%(p)s AND order_id IN (SELECT order_id FROM {s}.stg_order WHERE observed_for=%(p)s ORDER BY order_id LIMIT "
                     "(SELECT count(*)*%(n)s/1000 FROM {s}.stg_order WHERE observed_for=%(p)s))", p=d - timedelta(days=k), n=95 - 5 * k, d=d)
        con.commit()
        t = tpls["DQ03-T01"]
        code, got = ew.call("POST", "/api/v2/monitors", {
            "alert_code": "DQ03-T01", "name_vi": "[TEST] Dự báo: tỉnh thành trống tăng dần", "asset_fqn": f"{FQN}.stg_order", "conn_id": st["conn_id"], "schema_name": SCHEMA, "table_name": "stg_order",
            "column_name": "province", "metric": t["required_metrics"][0], "available_metrics": t["required_metrics"], "partition_col": "observed_for", "watermark_col": "updated_at",
            "rule_spec": {"fail_threshold": 0.1}, "tier": 3, "mode": "SHADOW", **({"monitor_id": st["monitors"]["FORECAST"]} if "FORECAST" in st["monitors"] else {})})
        got_run: dict[str, Any] = {"error": got.get("error")}
        if got.get("monitor_id"):
            mid = st["monitors"]["FORECAST"] = got["monitor_id"]
            a.save_state(st)
            # đo lại đủ các kỳ: lần chạy trước để lại số của dữ liệu cũ
            ew.call("POST", f"/api/v2/monitors/{mid}/backfill", {"start_date": (d - timedelta(days=13)).isoformat(), "end_date": (d - timedelta(days=1)).isoformat()})
            ew.call("POST", f"/api/v2/monitors/{mid}/action", {"action": "activate"})
            got_run = a.run_monitor(ew, mid, d)
        rep.check("FORECAST", "admin", "Tỷ lệ trống tăng dần · stg_order", "Kỳ này vẫn đạt và có dự báo sắp vượt ngưỡng, chưa mở sự cố",
                  got_run.get("status") == "PASS" and bool(got_run.get("forecast")) and not got_run.get("incident_id"),
                  {"status": got_run.get("status"), "forecast": got_run.get("forecast"), **({"error": got_run["error"]} if got_run.get("error") else {})})
    for c in CASES:
        mid, err = made[c["id"]]
        if err:
            rep.add(c["id"], "admin", c["note"], "Tạo và bật được giám sát", err, "FAIL")
            continue
        ok_clean, ok_hurt = clean[c["id"]].get("status") == "PASS", str(hurt[c["id"]].get("status")).startswith("ALERT_")
        rep.check(c["id"], "admin", f"{c['note']} · {c['table']}", "Dữ liệu đúng thì im, có lỗi thì mở sự cố", ok_clean and ok_hurt,
                  {"clean": clean[c["id"]].get("status"), "error": hurt[c["id"]].get("status"), "incident": hurt[c["id"]].get("incident_id"),
                   **({} if ok_clean and ok_hurt else {"detail": (hurt if ok_clean else clean)[c["id"]].get("detail")})})


def close_incidents(ew, st: dict[str, Any]) -> None:
    mids = set(st["monitors"].values())
    for i in ew.call("GET", "/api/v2/incidents")[1].get("incidents") or []:
        if i.get("monitor_id") in mids and i.get("incident_status") != "RESOLVED":
            print(i["incident_id"], ew.call("POST", f"/api/v2/incidents/{i['incident_id']}/close", {"close_reason": "không xử lý", "verification_note": "[TEST] dọn kiểm thử"})[0])


def ph_clean(st: dict[str, Any], drop: bool) -> None:
    ew = a.sessions()["admin"]
    for mid in sorted(set(st["monitors"].values())):
        print(mid, ew.call("POST", f"/api/v2/monitors/{mid}/action", {"action": "disable"})[1].get("mode"))
    close_incidents(ew, st)
    if not drop:
        return
    for m in st["mappings"]:
        ew.call("POST", f"/api/v2/sources/mappings/{m}/rollback", {"reason": "SP26"})
    om = a.om_admin()
    gone = [("tables", x) for x in (st.get("om_tables") or {}).values()] + [(k, x) for k, v in (st.get("om_extra") or {}).items() for x in v.values() if x]
    for kind, x in gone:
        try:
            om.req("DELETE", f"/{kind}/{x}?hardDelete=false")
        except Exception as exc:
            print("Không xóa được trong OpenMetadata:", kind, x, a.clean_text(str(exc)))
    with a.pg() as con, con.cursor() as cur:
        if marker(cur) == MARK:
            cur.execute(f"DROP SCHEMA {SCHEMA} CASCADE")
            print(f"Đã xóa schema {SCHEMA}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("phase", choices=("full-load", "full-check", "full-fix", "full-clean"))
    ap.add_argument("--conn", default="")
    ap.add_argument("--drop-schema", action="store_true")
    x = ap.parse_args()
    a.OUT.mkdir(parents=True, exist_ok=True)
    st = a.load_state()
    if x.phase == "full-clean":
        ph_clean(st, x.drop_schema)
        return 0
    if x.phase == "full-fix":
        with a.pg() as con, con.cursor() as cur:
            need_schema(cur)
            restore_structure(cur)
            seed(cur, a.day0(), vn_now())
        print(f"Đã nạp lại dữ liệu đúng cho kỳ {a.day0()}. Mở từng sự cố và bấm Đo lại.")
        return 0
    rep = a.Report(str(a.EWClient(a.ew_url(), "").call("GET", "/healthz")[1].get("system_info", {}).get("git_sha") or "Chưa xác định"))
    ph_load(rep, st, x.conn) if x.phase == "full-load" else ph_check(rep, st)
    rows = [q for q in rep.rows if q["git_sha"] == rep.sha]
    tally = {k: sum(q["status"] == k for q in rows) for k in ("PASS", "FAIL", "PARTIAL", "BLOCKED")}
    print("TỔNG", rep.sha, a.json.dumps(tally), "·", a.RESULT)
    return 1 if tally["FAIL"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
