"""Airflow DAG: K-04 kiểm tra quản trị, PII chưa gắn nhãn & Bộ quy tắc hằng ngày lúc 06:00."""
import json
import os
import urllib.request
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

DQ_API = os.environ.get("DQ_EW_API_URL", "http://dq-ew-api.data-governance.svc.cluster.local:8765")


def run_k04(**context):
    req = urllib.request.Request(
        f"{DQ_API}/api/run",
        data=json.dumps({"mode": "k04"}).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    print("DQ K-04 result:", json.dumps(res, ensure_ascii=False))
    return res


with DAG(
    dag_id="dq_ew_k04_daily_governance",
    description="DQ Early Warning: kiểm tra quản trị, PII & Bộ quy tắc K-04 hằng ngày",
    schedule="0 6 * * *",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    default_args={"owner": "data-governance", "retries": 1, "retry_delay": timedelta(minutes=5)},
    tags=["dq_ew", "K-04"],
) as dag:
    PythonOperator(task_id="governance_audit_k04", python_callable=run_k04)
