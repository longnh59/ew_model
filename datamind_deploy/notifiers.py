"""Kênh gửi cảnh báo thực tế (Webhook Chat, SMTP Email, Kafka) & gắn nhãn downstream P1 'chưa đủ dữ liệu' (Q-57) cho Datamind.

Biến môi trường:
- DQ_WEBHOOK_URL   : URL webhook Mattermost / Teams / Slack / Telegram bot cho P1, P2
- DQ_SMTP_HOST     : SMTP server cho bản tin tổng hợp P3 (tùy chọn DQ_SMTP_PORT, DQ_SMTP_FROM, DQ_SMTP_TO)
- DQ_KAFKA_BROKERS : Danh sách broker Kafka (vd: 10.0.10.184:9092,10.0.10.185:9092,10.0.10.186:9092)
- DQ_KAFKA_TOPIC   : Topic xuất cảnh báo (mặc định: dq.alerts.out)
"""
import json
import os
import smtplib
import sys
import urllib.parse
import urllib.request
from email.message import EmailMessage
from pathlib import Path

_DQ_EW_DIR = Path(__file__).resolve().parent.parent / "dq_ew"
if str(_DQ_EW_DIR) not in sys.path:
    sys.path.insert(0, str(_DQ_EW_DIR))
import engine  # noqa: E402


def validate_webhook_url(url):
    """BUG-02 / Q-38: Kiểm tra URL webhook chống SSRF (http/https + allowlist DQ_WEBHOOK_ALLOWED_HOSTS)."""
    parsed = urllib.parse.urlparse(str(url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host:
        raise ValueError("URL webhook phải dùng giao thức http:// hoặc https:// và có hostname hợp lệ")
    allow_env = (os.environ.get("DQ_WEBHOOK_ALLOWED_HOSTS") or "").strip()
    is_prod = os.environ.get("DQ_LAB_MODE", "1").strip().lower() in ("0", "false", "no")
    if is_prod and not allow_env:
        raise ValueError("Ở chế độ production (DQ_LAB_MODE=0) bắt buộc khai báo DQ_WEBHOOK_ALLOWED_HOSTS cho webhook")
    if allow_env:
        allowed = {h.strip().lower() for h in allow_env.split(",") if h.strip()}
        if host not in allowed:
            raise ValueError(f"Host webhook '{host}' không nằm trong danh sách cho phép DQ_WEBHOOK_ALLOWED_HOSTS")
    return parsed.geturl()


def send_webhook(message, priority="P1", metadata=None, webhook_url=None, timeout=10, notify_content="aggregate_only"):
    """Gửi cảnh báo P1/P2 qua HTTP Webhook (Mattermost / Slack / Teams / generic JSON); lọc nội dung tổng hợp theo POL-04."""
    url = webhook_url or os.environ.get("DQ_WEBHOOK_URL", "")
    if not url:
        return {"sent": False, "reason": "DQ_WEBHOOK_URL chưa cấu hình"}
    url = validate_webhook_url(url)
    safe_msg = engine.sanitize_notification_message(message, notify_content)
    safe_meta = engine.sanitize_notification_metadata(metadata or {}, notify_content)
    payload = {
        "text": f"[{priority}] {safe_msg}",
        "priority": priority,
        "metadata": safe_meta,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return {"sent": 200 <= resp.status < 300, "status": resp.status}


def send_email_digest(subject, body_text, to_addrs=None, smtp_host=None, smtp_port=25, from_addr=None, notify_content="aggregate_only"):
    """Gửi bản tin tổng hợp P3 / báo cáo tuần qua SMTP nội bộ; lọc nội dung tổng hợp theo POL-04."""
    host = smtp_host or os.environ.get("DQ_SMTP_HOST", "")
    if not host:
        return {"sent": False, "reason": "DQ_SMTP_HOST chưa cấu hình"}
    port = int(os.environ.get("DQ_SMTP_PORT", smtp_port))
    sender = from_addr or os.environ.get("DQ_SMTP_FROM", "dq-ew@datamind.local")
    recipients = to_addrs or [x.strip() for x in os.environ.get("DQ_SMTP_TO", "").split(",") if x.strip()]
    if not recipients:
        return {"sent": False, "reason": "DQ_SMTP_TO trống"}
    msg = EmailMessage()
    msg["Subject"] = engine.sanitize_notification_message(subject, notify_content)
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content(engine.sanitize_notification_message(body_text, notify_content))
    with smtplib.SMTP(host, port, timeout=10) as s:
        s.send_message(msg)
    return {"sent": True, "recipients": recipients}


def publish_kafka_alert(event_dict, brokers=None, topic=None, notify_content="aggregate_only"):
    """Đẩy sự kiện cảnh báo lên cụm Kafka Datamind (10.0.10.184-186:9092); lọc nội dung tổng hợp theo POL-04."""
    brokers_str = brokers or os.environ.get("DQ_KAFKA_BROKERS", "")
    topic = topic or os.environ.get("DQ_KAFKA_TOPIC", "dq.alerts.out")
    if not brokers_str:
        return {"sent": False, "reason": "DQ_KAFKA_BROKERS chưa cấu hình"}
    try:
        from kafka import KafkaProducer
    except ImportError:
        return {"sent": False, "reason": "Chưa cài kafka-python"}
    safe_event = engine.sanitize_notification_metadata(event_dict, notify_content)
    prod = KafkaProducer(
        bootstrap_servers=[b.strip() for b in brokers_str.split(",") if b.strip()],
        value_serializer=lambda v: json.dumps(v, ensure_ascii=False).encode("utf-8"),
    )
    prod.send(topic, safe_event)
    prod.flush(timeout=10)
    prod.close()
    return {"sent": True, "topic": topic}


# SIM-02: Đã loại bỏ hàm dispatch_notifications trùng lặp; dùng live_lab/scheduler.dispatch_outbox làm một nguồn sự thật duy nhất.

DOWNSTREAM_LABEL_TEXT = "chưa đủ dữ liệu"


def get_downstream_label_status(eng, table_name):
    """POL-01 (Q-57, Q-44.7, UC-43.O1–O4, SM-05.T5): Gắn nhãn 'chưa đủ dữ liệu' cho bảng/báo cáo downstream khi có P1 mở; không chặn publish."""
    scope = str(eng.d.get("p1_label_downstream") or "all").strip()
    targets = [table_name] + (eng.upstream(table_name) if table_name in eng.tables else [])
    placeholders = ",".join("?" * len(targets))
    rows = eng.con.execute(
        f"SELECT id, table_name, priority, status, monitor_ids FROM incident "
        f"WHERE table_name IN ({placeholders}) AND priority='P1' AND status!=?",
        (*targets, engine.CLOSED),
    ).fetchall()
    p1_list = [dict(r) for r in rows]
    has_deadline = bool((eng.tables.get(table_name) or {}).get("deadline", "").strip())
    applies = bool(p1_list) and (scope != "hard_deadline_only" or has_deadline)
    return {
        "labeled": applies,
        "label": DOWNSTREAM_LABEL_TEXT if applies else None,
        "blocked": False,  # Q-57: gắn nhãn, không chặn publish
        "publish_allowed": True,
        "policy_scope": scope,
        "p1_incidents": p1_list if applies else [],
        "blocking_incidents": p1_list if applies else [],
    }


def check_table_blocked(eng, table_name):
    """Tương thích ngược cho Airflow Gate/Sensor: ủy quyền sang get_downstream_label_status (POL-01 / Q-57)."""
    return get_downstream_label_status(eng, table_name)
