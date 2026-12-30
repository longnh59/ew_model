"""SP-12B regression cases. SQLite data generated independently at run time.
The loopback and patched provider tests are contract tests only."""
import datetime as dt
import os
import json
import re
import random
import secrets
import sqlite3
import unittest
from unittest.mock import patch
from contextlib import closing

import test_sp12a_real_llm_workspace as harness
from sp12_dq_collectors import collect_and_compute_dq_on_connection
from sp12a_llm_vault_and_providers import LLMProviderError


class TestSP12BAuthenticity(unittest.TestCase):
    def setUp(self):
        self.h = harness.TestSP12ARealLLMAndPersonalWorkspace()
        self.h.setUp()
        self.addCleanup(self.h.tearDown)
        self.svc = self.h.svc

    def test_wrong_challenge_and_cross_incident(self):
        a = self.svc.personal_ai
        u = "sess-admin-sys"
        cr = a.create_my_connection(u, dict(name="test", provider_id="ollama",
            endpoint_url=self.h.prov_url, model_id="test-model"))
        cid = cr["connection"]["connection_id"]
        def response(*args, **kwargs):
            return dict(content="fixed wrong output", completed_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                        latency_ms=1, request_id=None, usage={})
        with patch("sp12a_personal_ai_service.llm_mod.call_provider_chat", side_effect=response):
            result = a.test_my_connection(u, cid, level="inference", confirm_cost=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_code"], "INFERENCE_CHALLENGE_FAILED")
        self.assertNotEqual(a.list_my_connections(u)["connections"][0]["inference_status"], "INFERENCE_VERIFIED")
        for case in ("wrong_nonce", "wrong_sum", "missing_field"):
            def challenge(*args, **kwargs):
                prompt = kwargs["messages"][-1]["content"]
                nonce = re.search(r"\[([0-9A-F]{8})\]", prompt).group(1)
                numbers = re.search(r"tổng của (\d+) \+ (\d+)", prompt)
                total = int(numbers.group(1)) + int(numbers.group(2))
                ans = {"nonce": nonce, "sum": total}
                if case == "wrong_nonce": ans["nonce"] = "INVALID"
                if case == "wrong_sum": ans["sum"] += 1
                if case == "missing_field": del ans["sum"]
                return {**response(), "content": json.dumps(ans)}
            with patch("sp12a_personal_ai_service.llm_mod.call_provider_chat", side_effect=challenge):
                negative = a.test_my_connection(u, cid, level="inference", confirm_cost=True)
            self.assertFalse(negative["ok"], case)
            self.assertEqual(negative["error_code"], "INFERENCE_CHALLENGE_FAILED")
        x = a._prepare_chat_call(u, "INC-003", prompt_text="initial question", connection_id=cid)
        with self.assertRaises(LLMProviderError):
            a._prepare_chat_call(u, "INC-001", prompt_text="new question", connection_id=cid,
                                 conversation_id=x["conversation_id"])

    def test_checkpoint_and_segment_missing(self):
        day = dt.date.today().isoformat()
        with closing(sqlite3.connect(":memory:")) as c:
            c.execute("CREATE TABLE jobs(observed_for, collected_at, loaded_rows, rate_per_second, expected_total, batch_started_at, completed, job_status, watermark_ts)")
            start = dt.datetime.combine(dt.date.today(), dt.time(1), dt.timezone.utc)
            for i in range(501):
                now = (start + dt.timedelta(seconds=i)).isoformat()
                c.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?)",
                    (day, now, i+1, 0 if i==500 else 1, 501, start.isoformat(), i==500, "DONE" if i==500 else "RUNNING", now))
            def batch():
                return collect_and_compute_dq_on_connection(c, dialect="sqlite", conn_id="any", dq_code="DQ-10", table="jobs", observed_for=day)
            r = batch()
            self.assertEqual(r["observed_value"], round(500/60, 2))
            self.assertEqual(r["loaded_rows"], 501)
            c.execute("UPDATE jobs SET expected_total=NULL")
            self.assertEqual(batch()["status"], "INSUFFICIENT_DATA")
            c.execute("UPDATE jobs SET expected_total=501, completed=0")
            self.assertEqual(batch()["status"], "INSUFFICIENT_DATA")
            c.execute("CREATE TABLE txns(observed_for, area, updated_at)")
            c.executemany("INSERT INTO txns VALUES(?,?,?)", [(day, "East" if i%2 else "West", start.isoformat()) for i in range(100)])
            def segments(spec):
                return collect_and_compute_dq_on_connection(c, dialect="sqlite", conn_id="any", dq_code="DQ-14", table="txns", column="area", observed_for=day, rule_spec=spec)
            self.assertEqual(segments({"segment_col":"area"})["status"], "INSUFFICIENT_DATA")
            self.assertEqual(segments({"segment_col":"area","expected_segments":["East","West"]})["observed_value"], 0)

    def test_dynamic_real_baseline(self):
        seed = int(os.environ["SP12B_QA_SEED"]) if os.environ.get("SP12B_QA_SEED") else secrets.randbits(32)
        rng = random.Random(seed)
        print("SP12B dynamic seed =", seed)
        table = f"txns_{seed:x}"
        mon = f"MON-NEW-{seed:x}"
        src = self.h.tmp_dir / "new.sqlite"
        u = "sess-admin-sys"
        today = dt.date.today()-dt.timedelta(days=1)
        self.svc.upsert_db_connection(u, dict(conn_id="CONN-NEW", name="new", db_type="sqlite", path=str(src), read_only=True))
        self.svc.save_monitor(u,dict(monitor_id=mon,asset_fqn="dwh.banking.raw_banking_t02",
            alert_code="DQ03-T01",name_vi="new",column_name="so_dinh_danh",conn_id="CONN-NEW",
            table_name=table,metric="null_rate",mode="ACTIVE",available_metrics=["null_rate"]))
        with closing(sqlite3.connect(src)) as c:
            c.execute(f"CREATE TABLE {table}(observed_for, so_dinh_danh, updated_at)")
            c.commit()
            for i in range(11):
                day = (today-dt.timedelta(days=10-i)).isoformat()
                n = rng.randrange(900,1300)
                k = n//4 if i==10 else int(n*rng.uniform(.018,.022))
                vals = [(day,None if j<k else f"ID{j}",day+"T06:00:00+07:00") for j in range(n)]
                rng.shuffle(vals)
                c.executemany(f"INSERT INTO {table} VALUES(?,?,?)", vals); c.commit()
                r = self.svc.scheduler.run_single_monitor(mon, observed_for=day, force_rerun=True)
                self.assertEqual(r["collected"]["observed_value"], round(k/n, 6))  # engine làm tròn 6 chữ số; so với k/n thô thì tỷ lệ như 26/1280 lệch đúng 5e-7
                if i < 10:
                    self.assertEqual(r["eval_status"], "INSUFFICIENT_DATA")
                    self.assertIsNone(r["incident_id"])
                else:
                    self.assertEqual(r["evaluated"]["baseline"]["count"],10)
                    self.assertEqual(r["eval_status"],"FAIL",r)
                    self.assertTrue(r["incident_id"])


        # An unobserved period must not be colored PASS, and the observed
        # incident period must use the actual scheduler measurement.
        health = self.svc.get_data_health(u)
        cells = [c for row in health["grid"]["rows"] if row["asset_fqn"]=="dwh.banking.raw_banking_t02" for c in row["cells"]]
        observed = next(c for c in cells if c["date"] == today.isoformat())
        self.assertEqual(observed["status"], "FAIL")
        self.assertEqual(observed["observed_value"], round(k/n, 6))
        self.assertTrue(any(c["status"]=="NOT_EVALUATED" and c["observed_value"] is None for c in cells))
        # Rerun of same day cannot enter its own training set.
        again = self.svc.scheduler.run_single_monitor(mon, observed_for=today.isoformat(), force_rerun=True)
        self.assertEqual(again["evaluated"]["baseline"]["count"], 10)
        self.assertEqual(again["incident_id"], r["incident_id"])
