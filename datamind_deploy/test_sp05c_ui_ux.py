"""SP-05C Tests cho Agent 5 (Operator UX 3 khu vực, SVG chart, phím tắt, không hardcode, HTTP monitoring)."""
import json
import sys
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import om_e2e_service
import om_workspace_server


class SP05COperatorUxTests(unittest.TestCase):
    def setUp(self):
        self.svc = om_e2e_service.OfflineWorkspaceService()
        self.httpd = om_workspace_server.create_server(host="127.0.0.1", port=0, service=self.svc)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        self.svc.close()

    def _get(self, path, session_id=None):
        headers = {}
        if session_id:
            headers["Authorization"] = f"Bearer {session_id}"
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8")

    def test_01_three_zone_vietnamese_ui_and_accessibility_rules(self):
        code, html = self._get("/")
        self.assertEqual(code, 200)
        # Đủ 3 khu vực chính theo yêu cầu SP-05C Agent 5
        for zone in ('data-zone="my_work"', 'data-zone="incident_dossier"', 'data-zone="integration_monitor"'):
            self.assertIn(zone, html)
        # Có biểu đồ SVG, 3 khối bằng chứng tách bạch, điều hướng bàn phím, trạng thái loading
        for marker in ("metric-svg", "Bằng chứng gốc", "Bằng chứng đo lại", "Sức khỏe hiện tại", "keydown", "loadingBanner", ":focus-visible"):
            self.assertIn(marker, html)
        # Không hardcode Minh/Lan/orders/EW-241, không CDN, không inline onclick/style
        for forbidden in ("Minh", "Lan", "svc.db.sales.orders", "EW-241"):
            self.assertNotIn(forbidden, html)
        self.assertNotRegex(html, r'<(?:script|link)[^>]+https?://')
        self.assertNotRegex(html, r'\bonclick\s*=')
        self.assertNotRegex(html, r'\bstyle\s*=')

    def test_02_monitoring_endpoint_returns_outbox_dlq_connectors_and_scoped_audit(self):
        code, raw = self._get("/api/v1/monitoring", session_id="sess-usr-op-01")
        self.assertEqual(code, 200)
        data = json.loads(raw)
        self.assertIn("sync_health", data)
        self.assertIn("outbox", data)
        self.assertIn("dlq", data)
        self.assertIn("connectors", data)
        self.assertGreaterEqual(len(data["outbox"]), 4)
        self.assertGreaterEqual(len(data["connectors"]), 4)

        # Kiểm toán ngoài phạm vi chỉ thấy 0 bản ghi outbox/connector của core_dwh
        code2, raw2 = self._get("/api/v1/monitoring", session_id="sess-usr-aud-03")
        self.assertEqual(code2, 200)
        data2 = json.loads(raw2)
        self.assertEqual(data2["outbox"], [])
        self.assertEqual(data2["connectors"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
