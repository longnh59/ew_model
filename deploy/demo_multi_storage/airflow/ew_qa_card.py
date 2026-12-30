"""Hai job thật của bộ kiểm thử thẻ (schema ew_qa_om), chạy trên Airflow của OpenMetadata.

ew_qa_card_source  hệ thống thẻ giao dữ liệu của các kỳ được yêu cầu
ew_qa_card_etl     chờ nguồn -> stg -> core -> mart. Nguồn chưa giao thì job dừng ở bước chờ, các bảng sau không có kỳ mới (dữ liệu đến trễ)

Tham số chạy: {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD", "defects": true|false}. Bỏ trống thì chạy kỳ hôm qua theo giờ Việt Nam.
`inlets`, `outlets` là lineage mà connector Airflow của OpenMetadata đọc. Mọi dòng dữ liệu là tổng hợp.
"""
from datetime import date, datetime, timedelta, timezone

from airflow.sdk import DAG, BaseHook, get_current_context, task

CONN, SCHEMA, FQN = "ew_qa_om_pg", "ew_qa_om", "demo_bank_pg.bank_dwh.ew_qa_om"
COMMON = {"schedule": None, "start_date": datetime(2026, 1, 1), "catchup": False, "tags": ["ew_qa"], "max_active_runs": 1,
          "params": {"start": "", "end": "", "defects": False}, "default_args": {"retries": 0}}


def table(name, key):
    return {"entity": "table", "fqn": f"{FQN}.{name}", "key": key}


def days():
    p = get_current_context()["params"]
    last = date.fromisoformat(p["end"]) if p.get("end") else datetime.now(timezone(timedelta(hours=7))).date() - timedelta(days=1)
    first = date.fromisoformat(p["start"]) if p.get("start") else last
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def run(statements, analyze, **extra):
    """Mỗi kỳ là một giao dịch: xóa kỳ rồi nạp lại, nên chạy lại không sinh trùng. ANALYZE để profiler của OpenMetadata đọc đúng số dòng."""
    import psycopg2

    c = BaseHook.get_connection(CONN)
    con = psycopg2.connect(host=c.host, port=c.port, dbname=c.schema, user=c.login, password=c.password, options=f"-c search_path={SCHEMA} -c timezone=Asia/Ho_Chi_Minh")
    try:
        for d in days():
            with con, con.cursor() as cur:
                for q in statements:
                    cur.execute(q, {"d": d, **extra})
                print(f"Kỳ {d}: {cur.rowcount} dòng")
        with con, con.cursor() as cur:
            cur.execute("ANALYZE " + analyze)
    finally:
        con.close()


with DAG("ew_qa_card_source", description="Hệ thống thẻ giao dữ liệu nguồn", **COMMON):

    @task(outlets=[table("src_merchant", "src")])
    def deliver_merchant():
        run(["DELETE FROM src_merchant",
             "INSERT INTO src_merchant SELECT 'M'||lpad(i::text,3,'0'), 'Đơn vị '||i, (ARRAY['GROCERY','FUEL','TRAVEL','FOOD'])[1+i%%4], 'VN', now() FROM generate_series(1,40) i"], "src_merchant")

    @task(outlets=[table("src_card_txn", "src")])
    def deliver_card_txn():
        run(["DELETE FROM src_card_txn WHERE observed_for=%(d)s",
             """INSERT INTO src_card_txn SELECT to_char(%(d)s::date,'YYMMDD')||lpad(i::text,5,'0'), %(d)s, 'C'||lpad((i*7%%180+1)::text,4,'0'), 'M'||lpad((i*13%%40+1)::text,3,'0'),
                       round((20000+(i*7919%%5000)*100)::numeric,2), (ARRAY['APPROVED','APPROVED','APPROVED','DECLINED'])[1+i%%4], %(d)s::timestamp+make_interval(mins=>i*3%%1440), now()
                FROM generate_series(1,480) i""",
             # lỗi có chủ đích: 5% số tiền âm và 10 giao dịch bị giao hai lần
             "UPDATE src_card_txn SET amount=-amount WHERE observed_for=%(d)s AND %(bad)s AND right(txn_id,1)='7' AND right(txn_id,2)::int<50",
             "INSERT INTO src_card_txn SELECT * FROM src_card_txn WHERE observed_for=%(d)s AND %(bad)s AND right(txn_id,5)::int<=10"],
            "src_card_txn", bad=bool(get_current_context()["params"].get("defects")))

    deliver_merchant() >> deliver_card_txn()

with DAG("ew_qa_card_etl", description="ETL giao dịch thẻ: chờ nguồn, stg, core, mart", **COMMON):

    @task
    def wait_source():
        import psycopg2

        c = BaseHook.get_connection(CONN)
        con = psycopg2.connect(host=c.host, port=c.port, dbname=c.schema, user=c.login, password=c.password)
        try:
            with con, con.cursor() as cur:
                cur.execute(f"SELECT DISTINCT observed_for FROM {SCHEMA}.src_card_txn WHERE observed_for=ANY(%s)", (days(),))
                missing = sorted(set(days()) - {r[0] for r in cur.fetchall()})
        finally:
            con.close()
        if missing:
            raise RuntimeError("Hệ thống thẻ chưa giao dữ liệu kỳ " + ", ".join(map(str, missing)))

    @task(inlets=[table("src_card_txn", "stg")], outlets=[table("stg_card_txn", "stg")])
    def load_stg():
        run(["DELETE FROM stg_card_txn WHERE observed_for=%(d)s",
             "INSERT INTO stg_card_txn SELECT DISTINCT txn_id, observed_for, card_id, merchant_id, abs(amount), status, event_time, now() FROM src_card_txn WHERE observed_for=%(d)s"], "stg_card_txn")

    @task(inlets=[table("stg_card_txn", "core"), table("src_merchant", "core")], outlets=[table("core_card_txn", "core")])
    def build_core():
        run(["DELETE FROM core_card_txn WHERE observed_for=%(d)s",
             "INSERT INTO core_card_txn SELECT s.txn_id, s.observed_for, s.card_id, s.merchant_id, m.category, s.amount, s.status, now() FROM stg_card_txn s LEFT JOIN src_merchant m USING (merchant_id) WHERE s.observed_for=%(d)s"], "core_card_txn")

    @task(inlets=[table("core_card_txn", "mart")], outlets=[table("mart_card_daily", "mart"), table("mart_merchant_risk", "mart")])
    def build_mart():
        run(["DELETE FROM mart_card_daily WHERE observed_for=%(d)s", "DELETE FROM mart_merchant_risk WHERE observed_for=%(d)s",
             "INSERT INTO mart_merchant_risk SELECT observed_for, merchant_id, count(*), count(*) FILTER (WHERE status='DECLINED'), round(avg((status='DECLINED')::int),4), now() FROM core_card_txn WHERE observed_for=%(d)s GROUP BY 1,2",
             "INSERT INTO mart_card_daily SELECT observed_for, category, count(*), sum(amount), now() FROM core_card_txn WHERE observed_for=%(d)s GROUP BY 1,2"], "mart_card_daily, mart_merchant_risk")

    wait_source() >> load_stg() >> build_core() >> build_mart()
