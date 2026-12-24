"""Kiểm thử SP-M04 (Agent 4): Schema Drift, Pipeline Health, Data Timeliness & Data Contract."""
import copy
import json
import unittest

import dq_pipeline_contract as pc
from engine import Engine


class TestSPM04PipelineAndContract(unittest.TestCase):
    def test_01_dq09_schema_all_10_cases_and_4_compatibility_levels(self):
        base = {
            "columns": {
                "id": {"type": "BIGINT", "nullable": False},
                "code": {"type": "VARCHAR", "max_length": 50, "nullable": True},
                "amount": {"type": "DECIMAL", "precision": 18, "scale": 2, "nullable": False},
            },
            "primary_key": ["id"],
            "partition_by": ["biz_date"],
        }
        # 1. Thêm cột nullable -> BACKWARD_COMPATIBLE / PASS
        c1 = copy.deepcopy(base)
        c1["columns"]["note"] = {"type": "VARCHAR", "max_length": 100, "nullable": True}
        r1 = pc.evaluate_schema_compatibility({"prev_schema": base, "curr_schema": c1})
        self.assertEqual(r1["compatibility"], pc.COMPAT_BACKWARD)
        self.assertEqual(r1["status"], "PASS")

        # 2. Thêm cột bắt buộc (NOT NULL không default) -> BREAKING / FAIL
        c2 = copy.deepcopy(base)
        c2["columns"]["mandatory_tag"] = {"type": "VARCHAR", "nullable": False}
        r2 = pc.evaluate_schema_compatibility({"prev_schema": base, "curr_schema": c2})
        self.assertEqual(r2["compatibility"], pc.COMPAT_BREAKING)
        self.assertEqual(r2["status"], "FAIL")

        # 3. Giảm độ dài, giảm precision, đổi nullable, đổi PK, đổi partition -> BREAKING
        c3 = copy.deepcopy(base)
        c3["columns"]["code"]["max_length"] = 20
        c3["columns"]["code"]["nullable"] = False
        c3["columns"]["amount"]["precision"] = 12
        c3["primary_key"] = ["id", "code"]
        c3["partition_by"] = ["region"]
        r3 = pc.evaluate_schema_compatibility({"prev_schema": base, "curr_schema": c3})
        self.assertEqual(r3["compatibility"], pc.COMPAT_BREAKING)
        for tag in ("LENGTH_REDUCED", "PRECISION_REDUCED", "NULLABLE_TO_NOT_NULL", "PRIMARY_KEY_CHANGED", "PARTITION_STRUCTURE_CHANGED"):
            self.assertIn(tag, r3["reason_code"])

        # 4. Đổi NOT NULL -> nullable -> CONDITIONALLY_COMPATIBLE / WARN
        c4 = copy.deepcopy(base)
        c4["columns"]["amount"]["nullable"] = True
        r4 = pc.evaluate_schema_compatibility({"prev_schema": base, "curr_schema": c4})
        self.assertEqual(r4["compatibility"], pc.COMPAT_CONDITIONAL)
        self.assertEqual(r4["status"], "WARN")

        # 5. Thiếu snapshot -> UNKNOWN / SKIP
        r5 = pc.evaluate_schema_compatibility({"missing_observation": True})
        self.assertEqual(r5["compatibility"], pc.COMPAT_UNKNOWN)
        self.assertEqual(r5["status"], "SKIP")

    def test_02_dq10_pipeline_health_all_10_cases(self):
        self.assertEqual(pc.evaluate_pipeline_health({"job_status": "NOT_STARTED"})["status"], "FAIL")
        self.assertEqual(pc.evaluate_pipeline_health({"job_status": "HUNG"})["status"], "FAIL")
        self.assertEqual(pc.evaluate_pipeline_health({"job_status": "RUNNING", "job_runtime_min": 240})["status"], "FAIL")
        self.assertEqual(pc.evaluate_pipeline_health({"job_status": "RUNNING", "retry_count": 4})["status"], "FAIL")
        self.assertEqual(pc.evaluate_pipeline_health({"job_status": "RUNNING", "upstream_completed": False})["status"], "FAIL")
        self.assertEqual(pc.evaluate_pipeline_health({"job_status": "SUCCESS", "rows_loaded": 0})["status"], "FAIL")
        self.assertEqual(pc.evaluate_pipeline_health({"job_status": "SUCCESS", "partial_completion": True})["status"], "FAIL")
        self.assertEqual(pc.evaluate_pipeline_health({"job_status": "SUCCESS", "run_count_for_period": 2})["status"], "FAIL")
        self.assertEqual(pc.evaluate_pipeline_health({"skipped_batch": True})["status"], "FAIL")
        self.assertEqual(pc.evaluate_pipeline_health({"dependency_failed": True})["status"], "FAIL")
        self.assertEqual(pc.evaluate_pipeline_health({"job_status": "SUCCESS", "rows_loaded": 5000, "job_runtime_min": 45})["status"], "PASS")

    def test_03_dq13_timeliness_all_8_cases_and_backfill_distinction(self):
        self.assertEqual(pc.evaluate_data_timeliness({"late_arriving_rate": 0.12})["status"], "FAIL")
        self.assertEqual(pc.evaluate_data_timeliness({"out_of_order_rate": 0.08})["status"], "FAIL")
        self.assertEqual(pc.evaluate_data_timeliness({"wrong_business_date_count": 5})["status"], "FAIL")
        self.assertEqual(pc.evaluate_data_timeliness({"future_ts_count": 2})["status"], "FAIL")
        self.assertEqual(pc.evaluate_data_timeliness({"watermark_regressed": True})["status"], "FAIL")
        self.assertEqual(pc.evaluate_data_timeliness({"post_report_cutoff_count": 10})["status"], "FAIL")
        self.assertEqual(pc.evaluate_data_timeliness({"timezone_mismatch_count": 3})["status"], "FAIL")
        # Backfill đã duyệt không bị báo lỗi giả
        r_bf = pc.evaluate_data_timeliness({"watermark_regressed": True, "is_approved_backfill": True})
        self.assertEqual(r_bf["status"], "PASS")
        self.assertEqual(r_bf["reason_code"], "APPROVED_BACKFILL")

    def test_04_dq16_data_contract_immutable_and_real_engine_integration(self):
        contract = {
            "contract_owner": "team_finance_data",
            "effective_date": "2026-01-01",
            "contract_version": "2.1",
            "required_columns": ["tx_id", "amount", "currency"],
            "allowed_datatypes": {"amount": ["DECIMAL", "NUMERIC"], "currency": ["VARCHAR"]},
            "expected_freshness_hours": 4.0,
            "expected_schema_version": "2.1",
            "allowed_null_rate": 0.01,
            "allowed_duplicate_rate": 0.0,
            "allowed_domain_values": {"currency": ["VND", "USD"]},
            "expected_partition_coverage": ["2026-12-20"],
            "business_rules": ["amount_non_negative"],
        }
        orig_copy = copy.deepcopy(contract)
        bad_obs = {
            "columns": {"tx_id": "BIGINT", "amount": "VARCHAR", "currency": "VARCHAR"},
            "schema_version": "2.2",
            "freshness_hours": 6.5,
            "null_rate": 0.05,
            "duplicate_rate": 0.01,
            "domain_values": {"currency": ["VND", "ZZZ"]},
            "partition_coverage": [],
            "business_rule_results": {"amount_non_negative": False},
        }
        r_fail = pc.evaluate_data_contract({"contract": contract, "observed": bad_obs})
        self.assertEqual(r_fail["status"], "FAIL")
        self.assertFalse(r_fail["contract_mutated"])
        self.assertEqual(contract, orig_copy)  # Không tự sửa contract

        # Thay đổi đã được phê duyệt
        r_appr = pc.evaluate_data_contract({"contract": contract, "observed": bad_obs, "approved_contract_change": "CHG-2026-99"})
        self.assertEqual(r_appr["status"], "PASS")

        # Chạy qua Engine thật
        eng = Engine()
        self.addCleanup(eng.con.close)
        mon = {"monitor_id": "M.CONTRACT", "met_id": "MET-DC", "alert_codes": "DQ-16", "table_name": "raw_giao_dich",
               "column_name": "", "metric": "data_contract", "segment_key": "", "method": "DQ_CONTRACT",
               "seasonality": "none", "severity": "Cao", "tiers": "1|2", "consecutive_n": "1", "params": {}}
        eng.monitors.append(mon)
        eng.by_key[("raw_giao_dich", "", "data_contract")].append(mon)
        eng.set_state("M.CONTRACT", mode="ACTIVE")
        pt = {"table_name": "raw_giao_dich", "column_name": "", "metric": "data_contract", "segment_key": "",
              "observed_for": "2026-12-20", "collected_at": "2026-12-20T06:00:00", "value": 0.0, "denominator": None,
              "payload": json.dumps({"contract": contract, "observed": bad_obs}), "is_final": 1, "injected": ""}
        self.assertEqual(eng.evaluate(pt)[0]["status"], "SKIP")
        eng.d["spm04"]["dq_pipeline_contract"] = True
        res = eng.evaluate(pt)
        self.assertEqual(res[0]["status"], "FAIL")
        self.assertIsNotNone(res[0]["incident_id"])


if __name__ == "__main__":
    unittest.main()
