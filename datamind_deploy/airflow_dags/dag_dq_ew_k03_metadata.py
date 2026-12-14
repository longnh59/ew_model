"""Airflow DAG: K-03 kiểm tra metadata & heartbeat định kỳ mỗi 1 giờ."""
import json
import os
import urllib.request
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

DQ_API = os.environ.get("DQ_EW_API_URL", "http://dq-ew-api.data-governance.svc.cluster.local:8765")


def run_k03(**context):
    req = urllib.request.Request(
        f"{DQ_API}/api/run",
        data=json.dumps({"mode": "k03"}).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        res = json.loads(resp.read().decode("utf-8"))
    print("DQ K-03 result:", json.dumps(res, ensure_ascii=False))
    return res


with DAG(
    dag_id="dq_ew_k03_hourly_metadata",
    description="DQ Early Warning: thu metadata & heartbeat K-03 mỗi giờ",
    schedule="5 * * * *",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    default_args={"owner": "data-governance", "retries": 1, "retry_delay": timedelta(minutes=3)},
    tags=["dq_ew", "K-03"],
) as dag:
    PythonOperator(task_id="collect_metadata_k03", python_callable=run_k03)
