"""Airflow DAG: K-01 / K-02 thu metric sau batch & kiểm tra cổng chặn P1 trước khi chạy báo cáo.

Triển khai lên Airflow Datamind (https://dgna-dev-airflow.aequitas.dev/).
Gọi nội bộ tới service K8s: http://dq-ew-api.data-governance.svc.cluster.local:8765
"""
import json
import os
import urllib.request
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

DQ_API = os.environ.get("DQ_EW_API_URL", "http://dq-ew-api.data-governance.svc.cluster.local:8765")
# BUG-09 / R-29: Hằng trạng thái đóng đồng bộ với dq_ew.engine.CLOSED (Airflow worker không import trực tiếp dq_ew)
CLOSED_STATUS = "đã xử lý"


def _post(path, payload):
    req = urllib.request.Request(
        f"{DQ_API}{path}",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_k01_k02(**context):
    res = _post("/api/run", {"mode": "daily"})
    print("DQ K-01/K-02 result:", json.dumps(res, ensure_ascii=False))
    return res


def check_p1_gate(**context):
    """Chặn DAG báo cáo downstream nếu có sự cố P1 đang mở trên tầng nguồn/raw."""
    with urllib.request.urlopen(f"{DQ_API}/api/incidents", timeout=30) as resp:
        incidents = json.loads(resp.read().decode("utf-8"))
    open_p1 = [i for i in incidents if i.get("priority") == "P1" and i.get("status") != CLOSED_STATUS]
    if open_p1:
        raise RuntimeError(f"CHẶN DOWNSTREAM: còn {len(open_p1)} sự cố P1 chưa xử lý: {[i['id'] for i in open_p1]}")
    print("P1 Gate PASS: không có sự cố P1 đang mở.")


with DAG(
    dag_id="dq_ew_k01_k02_daily_batch",
    description="DQ Early Warning: thu metric K-01/K-02 sau batch và kiểm tra cổng P1",
    schedule="0 5 * * *",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    default_args={"owner": "data-governance", "retries": 1, "retry_delay": timedelta(minutes=5)},
    tags=["dq_ew", "K-01", "K-02"],
) as dag:
    t_collect = PythonOperator(task_id="collect_and_evaluate_k01_k02", python_callable=run_k01_k02)
    t_gate = PythonOperator(task_id="p1_downstream_gate", python_callable=check_p1_gate)
    t_collect >> t_gate
