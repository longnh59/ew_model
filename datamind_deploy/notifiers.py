"""Kênh gửi cảnh báo thực tế (Webhook Chat, SMTP Email, Kafka) & API chặn downstream P1 cho Datamind.

Biến môi trường:
- DQ_WEBHOOK_URL   : URL webhook Mattermost / Teams / Slack / Telegram bot cho P1, P2
- DQ_SMTP_HOST     : SMTP server cho bản tin tổng hợp P3 (tùy chọn DQ_SMTP_PORT, DQ_SMTP_FROM, DQ_SMTP_TO)
- DQ_KAFKA_BROKERS : Danh sách broker Kafka (vd: 10.0.10.184:9092,10.0.10.185:9092,10.0.10.186:9092)
- DQ_KAFKA_TOPIC   : Topic xuất cảnh báo (mặc định: dq.alerts.out)
"""
import json
import os
import smtplib
import urllib.request
from email.message import EmailMessage


def send_webhook(message, priority="P1", metadata=None, webhook_url=None, timeout=10):
    """Gửi cảnh báo P1/P2 qua HTTP Webhook (Mattermost / Slack / Teams / generic JSON)."""
    url = webhook_url or os.environ.get("DQ_WEBHOOK_URL", "")
    if not url:
        return {"sent": False, "reason": "DQ_WEBHOOK_URL chưa cấu hình"}
    payload = {
        "text": f"[{priority}] {message}",
        "priority": priority,
        "metadata": metadata or {},
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return {"sent": 200 <= resp.status < 300, "status": resp.status}


def send_email_digest(subject, body_text, to_addrs=None, smtp_host=None, smtp_port=25, from_addr=None):
    """Gửi bản tin tổng hợp P3 qua SMTP nội bộ."""
    host = smtp_host or os.environ.get("DQ_SMTP_HOST", "")
    if not host:
        return {"sent": False, "reason": "DQ_SMTP_HOST chưa cấu hình"}
    port = int(os.environ.get("DQ_SMTP_PORT", smtp_port))
    sender = from_addr or os.environ.get("DQ_SMTP_FROM", "dq-ew@datamind.local")
    recipients = to_addrs or [x.strip() for x in os.environ.get("DQ_SMTP_TO", "").split(",") if x.strip()]
    if not recipients:
        return {"sent": False, "reason": "DQ_SMTP_TO trống"}
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content(body_text)
    with smtplib.SMTP(host, port, timeout=10) as s:
        s.send_message(msg)
    return {"sent": True, "recipients": recipients}


def publish_kafka_alert(event_dict, brokers=None, topic=None):
    """Đẩy sự kiện cảnh báo lên cụm Kafka Datamind (10.0.10.184-186:9092)."""
    brokers_str = brokers or os.environ.get("DQ_KAFKA_BROKERS", "")
    topic = topic or os.environ.get("DQ_KAFKA_TOPIC", "dq.alerts.out")
    if not brokers_str:
        return {"sent": False, "reason": "DQ_KAFKA_BROKERS chưa cấu hình"}
    try:
        from kafka import KafkaProducer
    except ImportError:
        return {"sent": False, "reason": "Chưa cài kafka-python"}
    prod = KafkaProducer(
        bootstrap_servers=[b.strip() for b in brokers_str.split(",") if b.strip()],
        value_serializer=lambda v: json.dumps(v, ensure_ascii=False).encode("utf-8"),
    )
    prod.send(topic, event_dict)
    prod.flush(timeout=10)
    prod.close()
    return {"sent": True, "topic": topic}


def dispatch_notifications(eng, webhook_url=None):
    """Định tuyến các thông báo từ bảng notification theo mức ưu tiên P1–P4."""
    rows = eng.con.execute(
        "SELECT rowid, incident_id, at, priority, channel, owner, message FROM notification ORDER BY rowid DESC LIMIT 50"
    ).fetchall()
    dispatched = []
    for r in rows:
        pri = r["priority"]
        if pri in ("P1", "P2"):
            res = send_webhook(r["message"], priority=pri, metadata={
                "incident_id": r["incident_id"], "owner": r["owner"], "channel": r["channel"], "at": r["at"],
            }, webhook_url=webhook_url)
            dispatched.append({"incident_id": r["incident_id"], "priority": pri, **res})
    return dispatched


def check_table_blocked(eng, table_name):
    """Dùng cho Airflow Gate / Sensor: trả True nếu bảng hoặc bảng upstream đang có sự cố P1 chưa đóng."""
    targets = [table_name] + (eng.upstream(table_name) if table_name in eng.tables else [])
    placeholders = ",".join("?" * len(targets))
    rows = eng.con.execute(
        f"SELECT id, table_name, priority, status, monitor_ids FROM incident "
        f"WHERE table_name IN ({placeholders}) AND priority='P1' AND status!='đã xử lý'",
        targets,
    ).fetchall()
    return {"blocked": len(rows) > 0, "blocking_incidents": [dict(r) for r in rows]}
