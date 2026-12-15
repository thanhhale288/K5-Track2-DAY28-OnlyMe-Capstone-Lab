"""Hai DAG: dữ liệu mỗi phút (bronze -> silver -> contract -> gold -> publish) và tài liệu mỗi 10 phút.
Mỗi task chỉ gọi HTTP tới service pipeline; dữ liệu không đi qua Airflow."""
from datetime import datetime, timedelta

import requests
from airflow import DAG
from airflow.operators.python import PythonOperator

PIPELINE = "http://pipeline:8000"
DEFAULT = {"owner": "day28", "retries": 1, "retry_delay": timedelta(seconds=20)}


def step(path):
    def run(**_):
        r = requests.post(f"{PIPELINE}{path}", timeout=300)
        r.raise_for_status()
        return r.json()
    return run


def contract_step(**_):
    # Hợp đồng vi phạm -> 422: không retry, để DAG đỏ ở đây và các bước sau thành upstream_failed.
    r = requests.post(f"{PIPELINE}/steps/contract", timeout=300)
    if r.status_code == 422:
        raise RuntimeError(f"contract_check thất bại: {r.json()['detail']}")
    r.raise_for_status()
    return r.json()


with DAG("day28_data", schedule="* * * * *", start_date=datetime(2026, 1, 1), catchup=False,
         max_active_runs=1, default_args=DEFAULT, tags=["day28"]) as dag_data:
    bronze = PythonOperator(task_id="bronze", python_callable=step("/steps/bronze"))
    silver = PythonOperator(task_id="silver_build", python_callable=step("/steps/silver"))
    contract = PythonOperator(task_id="contract_check", python_callable=contract_step, retries=0)
    gold = PythonOperator(task_id="silver_to_gold", python_callable=step("/steps/gold"))
    publish = PythonOperator(task_id="publish", python_callable=step("/steps/publish"))
    bronze >> silver >> contract >> gold >> publish

with DAG("day28_docs", schedule="*/10 * * * *", start_date=datetime(2026, 1, 1), catchup=False,
         max_active_runs=1, default_args=DEFAULT, tags=["day28"]) as dag_docs:
    PythonOperator(task_id="embed_and_index_docs", python_callable=step("/steps/docs"))
