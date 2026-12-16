"""Bộ lập lịch chạy thực tế theo đúng chu kỳ K-01..K-05 của plan trên máy cục bộ.

Nâng cấp theo báo cáo rà soát:
- Backfill mặc định 91 ngày (13 tuần — đủ cửa sổ học 12 tuần + 5 tuần warm-up SHADOW) với ~4.000 dòng/ngày (~2 triệu dòng/12 bảng).
- Hỗ trợ `--mode advance --days N`: nạp nối tiếp N ngày liên tiếp từ MAX(ngay_du_lieu)+1 thay vì ghi đè mãi 1 ngày.
- `--mode daily`: tự động phát hiện và nạp bù ngày bị hổng (nếu máy tắt cuối tuần) hoặc tiến sang ngày kế tiếp nếu `advance_if_exists=True`.
- `--mode k03`, `--mode k04`, `--mode k05` (MET-28 truy cập theo giờ). Chu kỳ K-06 chưa áp dụng (chờ QF-04).
- Chạy đầy đủ 31/31 MET + quét đa chiều ML #2 (`run_multivariate_sweep`).
"""
import argparse
import fnmatch
import json
import logging
import os
import random
import sqlite3
import sys
import threading
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

_LOGGER = logging.getLogger(__name__)
# BUG-04 / R-20: Khóa RLock toàn cục đảm bảo tại một thời điểm chỉ có 1 chu kỳ thu & đánh giá chạy (cho phép tái nhập từ run_daily -> run_advance)
RUN_LOCK = threading.RLock()


def _require_lab_mode(action_label):
    """R-26 / SIM-07: Chặn mọi đường gọi bộ sinh dữ liệu giả lập khi DQ_LAB_MODE=0."""
    if os.environ.get("DQ_LAB_MODE", "1").strip().lower() in ("0", "false", "no"):
        raise PermissionError(f"Thao tác giả lập '{action_label}' bị tắt ở chế độ production (DQ_LAB_MODE=0)")

LAB_DIR = Path(__file__).resolve().parent
ROOT = LAB_DIR.parent
sys.path.insert(0, str(ROOT / "dq_ew"))
sys.path.insert(0, str(LAB_DIR))
sys.path.insert(0, str(ROOT / "datamind_deploy"))

import collect_local
import engine
import notifiers
import warehouse_etl

WH_DB = LAB_DIR / "warehouse.db"
MET_DB = LAB_DIR / "metrics.db"
CFG_DIR = LAB_DIR / "config"
RUNS_DIR = LAB_DIR / "runs"
OUTBOX_DIR = LAB_DIR / "outbox"
LOG_FILE = LAB_DIR / "scheduler_log.jsonl"
TZ = "+07:00"


def _load_channels_from_store():
    """Đọc kênh cấu hình từ config.db khi dispatch_outbox được gọi từ scheduler (R-23)."""
    cfg_db = LAB_DIR / "config.db"
    if not cfg_db.exists():
        return []
    import config_store
    st = config_store.ConfigStore(cfg_db, CFG_DIR)
    try:
        return st.list_channels()
    finally:
        st.con.close()


def dispatch_outbox(eng, outbox_dir=None, channels_cfg=None):
    """FIX-07, BUG-06 & POL-02 (UC-42.O6): Gửi notification theo từng kênh; gửi lại kênh FAILED tối đa notify_retry.max_attempts lần."""
    obox = Path(outbox_dir or OUTBOX_DIR)
    obox.mkdir(parents=True, exist_ok=True)
    retry_cfg = eng.d.get("notify_retry") if isinstance(eng.d.get("notify_retry"), dict) else {}
    max_attempts = max(1, int(retry_cfg["max_attempts"])) if "max_attempts" in retry_cfg and retry_cfg["max_attempts"] is not None else 1

    eng.con.execute(
        "CREATE TABLE IF NOT EXISTS notification_delivery("
        "notification_rowid INTEGER PRIMARY KEY, dispatched_at TEXT NOT NULL, "
        "transport TEXT NOT NULL, status TEXT NOT NULL, target TEXT, error TEXT DEFAULT '', attempts INTEGER DEFAULT 0)"
    )
    dcols = {r[1] for r in eng.con.execute("PRAGMA table_info(notification_delivery)")}
    if "error" not in dcols:
        eng.con.execute("ALTER TABLE notification_delivery ADD COLUMN error TEXT DEFAULT ''")
    if "attempts" not in dcols:
        eng.con.execute("ALTER TABLE notification_delivery ADD COLUMN attempts INTEGER DEFAULT 0")
    eng.con.execute(
        "CREATE TABLE IF NOT EXISTS notification_delivery_channel("
        "notification_rowid INTEGER NOT NULL, transport TEXT NOT NULL, target TEXT NOT NULL, "
        "dispatched_at TEXT NOT NULL, status TEXT NOT NULL, error TEXT DEFAULT '', attempts INTEGER DEFAULT 0, "
        "PRIMARY KEY (notification_rowid, transport, target))"
    )
    ccols = {r[1] for r in eng.con.execute("PRAGMA table_info(notification_delivery_channel)")}
    if "attempts" not in ccols:
        eng.con.execute("ALTER TABLE notification_delivery_channel ADD COLUMN attempts INTEGER DEFAULT 0")

    resolved_channels = _load_channels_from_store() if channels_cfg is None else list(channels_cfg)
    content_mode = str(eng.d.get("notify_content") or "aggregate_only")

    rows = eng.con.execute(
        "SELECT n.rowid, n.incident_id, n.at, n.priority, n.channel, n.owner, n.message, "
        "i.table_name AS inc_table, d.status AS prev_status, COALESCE(d.attempts, 0) AS prev_attempts "
        "FROM notification n "
        "LEFT JOIN incident i ON i.id = n.incident_id "
        "LEFT JOIN notification_delivery d ON d.notification_rowid = n.rowid "
        "WHERE d.notification_rowid IS NULL OR (d.status = 'FAILED' AND COALESCE(d.attempts, 0) < ?) "
        "ORDER BY n.rowid ASC",
        (max_attempts,),
    ).fetchall()
    sent = 0
    failed = 0
    exhausted = 0
    for r in rows:
        day_tag = (r["at"] or engine.now_vn_iso())[:10]
        target_file = obox / f"notifications_{day_tag}.jsonl"
        now_iso = engine.now_vn_iso()
        tbl_name = r["inc_table"] or ""
        # POL-05 (UC-42.O2): Định tuyến người nhận theo Tier từ notify_recipients_by_tier; không fallback sang owner khi Tier chỉ đi digest/weekly
        recip_info = eng.resolve_notification_recipients(tbl_name) if tbl_name and tbl_name in eng.tables else {
            "tier": None, "roles": [], "owners": [r["owner"]] if r["owner"] else [], "route": "direct", "pending_roles": [],
        }
        is_batched_tier = recip_info["route"] in ("daily_digest", "weekly_report") and r["priority"] != "P1"
        resolved_owners = [] if is_batched_tier else (recip_info["owners"] or ([str(r["owner"])] if r["owner"] else []))
        safe_msg = engine.sanitize_notification_message(r["message"], content_mode)
        rec = engine.sanitize_notification_metadata({
            "notification_rowid": r["rowid"],
            "incident_id": r["incident_id"],
            "at": r["at"],
            "dispatched_at": now_iso,
            "priority": r["priority"],
            "channel": recip_info["route"] if is_batched_tier else r["channel"],
            "owner": recip_info["route"] if is_batched_tier else (resolved_owners[0] if resolved_owners else (r["owner"] or "")),
            "table_name": tbl_name,
            "tier": recip_info["tier"],
            "recipients": recip_info,
            "message": safe_msg,
            "transport": "local_outbox",
        }, content_mode)
        prev_ch = {
            (row[0], row[1]): (row[2], int(row[3] or 0))
            for row in eng.con.execute(
                "SELECT transport, target, status, COALESCE(attempts, 0) FROM notification_delivery_channel "
                "WHERE notification_rowid=?",
                (r["rowid"],),
            )
        }
        already_sent = {k for k, (st_v, _) in prev_ch.items() if st_v == "SENT"}

        def _mark_ch(tr, tgt, st_val, err_msg=""):
            prev_att = prev_ch.get((tr, tgt), ("", 0))[1]
            eng.con.execute(
                "INSERT OR REPLACE INTO notification_delivery_channel"
                "(notification_rowid, transport, target, dispatched_at, status, error, attempts) VALUES(?,?,?,?,?,?,?)",
                (r["rowid"], tr, tgt, now_iso, st_val, err_msg, prev_att + 1),
            )

        if ("local_outbox", target_file.name) not in already_sent:
            with open(target_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            _mark_ch("local_outbox", target_file.name, "SENT")

        # Xác định danh sách kênh ngoài cần gửi tức thời (P3 & Tier 3/4 đi bản tin định kỳ ở run_scheduled_digests — POL-03/POL-05)
        targets = []
        if not is_batched_tier and r["priority"] != "P3" and r["channel"] != "daily_digest":
            owner_candidates = resolved_owners or [""]
            for ch in resolved_channels:
                if not ch.get("enabled") or ch.get("priority") != r["priority"]:
                    continue
                owner_pat = (ch.get("owner_pattern") or "*").strip() or "*"
                if owner_pat != "*" and not any(fnmatch.fnmatch(ow, owner_pat) for ow in owner_candidates):
                    continue
                ctype = ch.get("channel_type")
                tgt = (ch.get("target") or "").strip()
                if ctype in ("webhook", "email") and tgt:
                    targets.append((ctype, tgt))
            # Chỉ fallback sang biến môi trường khi chưa có kênh webhook khớp trong cfg_channels
            if r["priority"] in ("P1", "P2") and os.environ.get("DQ_WEBHOOK_URL") and not any(t[0] == "webhook" for t in targets):
                targets.append(("webhook", os.environ["DQ_WEBHOOK_URL"].strip()))
        if os.environ.get("DQ_KAFKA_BROKERS"):
            targets.append(("kafka", os.environ.get("DQ_KAFKA_TOPIC", "dq.alerts.out")))

        extra_transports = []
        errors = []
        for ctype, tgt in targets:
            if (ctype, tgt) in already_sent:
                extra_transports.append(ctype)
                continue
            try:
                if ctype == "webhook":
                    res = notifiers.send_webhook(safe_msg, priority=r["priority"], metadata=rec, webhook_url=tgt, notify_content=content_mode)
                elif ctype == "email":
                    addrs = [x.strip() for x in tgt.split(",") if x.strip()]
                    res = notifiers.send_email_digest(f"[{r['priority']}] DQ Alert #{r['incident_id']}", safe_msg, to_addrs=addrs, notify_content=content_mode)
                elif ctype == "kafka":
                    res = notifiers.publish_kafka_alert(rec, topic=tgt, notify_content=content_mode)
                else:
                    continue
                if res.get("sent"):
                    _mark_ch(ctype, tgt, "SENT")
                    extra_transports.append(ctype)
                else:
                    msg = f"{ctype}({tgt}): {res.get('reason') or res.get('status') or 'failed'}"
                    _mark_ch(ctype, tgt, "FAILED", msg)
                    errors.append(msg)
            except Exception as exc:
                _LOGGER.warning("BUG-06: gửi %s thất bại cho notification #%s: %s", ctype, r["rowid"], exc)
                msg = f"{ctype}({tgt}): {exc}"
                _mark_ch(ctype, tgt, "FAILED", msg)
                errors.append(msg)

        new_attempts = int(r["prev_attempts"] or 0) + 1
        status = "FAILED" if errors else "SENT"
        transport = "+".join(["local_outbox"] + sorted(set(extra_transports)))
        eng.con.execute(
            "INSERT OR REPLACE INTO notification_delivery(notification_rowid, dispatched_at, transport, status, target, error, attempts) "
            "VALUES(?,?,?,?,?,?,?)",
            (r["rowid"], now_iso, transport, status, str(target_file.name), "; ".join(errors), new_attempts),
        )
        if status == "FAILED":
            failed += 1
            if new_attempts >= max_attempts:
                exhausted += 1
        else:
            sent += 1
    eng.con.commit()
    return {"dispatched": sent, "failed": failed, "exhausted": exhausted, "outbox_dir": str(obox)}


_WEEKDAY_MAP = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6}


def _parse_hhmm(hhmm):
    parts = str(hhmm).strip().split(":")
    return int(parts[0]), int(parts[1]) if len(parts) > 1 else 0


def _parse_weekly_spec(spec):
    toks = str(spec).strip().upper().split()
    wd = _WEEKDAY_MAP.get(toks[0], 0) if toks else 0
    hh, mm = _parse_hhmm(toks[1])
    return wd, hh, mm


def run_scheduled_digests(eng, now=None, outbox_dir=None, channels_cfg=None):
    """POL-03 & POL-02 (UC-42.O5, O6, R-23): Gom P3 chưa gửi thành bản tin lúc daily_digest_at và Tier 4 lúc weekly_report_at; phản ánh đúng SENT/FAILED & retry tối đa max_attempts."""
    obox = Path(outbox_dir or OUTBOX_DIR)
    obox.mkdir(parents=True, exist_ok=True)
    sched = eng.d.get("notify_schedule") if isinstance(eng.d.get("notify_schedule"), dict) else {}
    if not sched.get("daily_digest_at") or not sched.get("weekly_report_at"):
        raise ValueError("Thiếu khóa notify_schedule.daily_digest_at hoặc weekly_report_at trong policy.json")
    daily_at = str(sched["daily_digest_at"])
    weekly_at = str(sched["weekly_report_at"])
    retry_cfg = eng.d.get("notify_retry") if isinstance(eng.d.get("notify_retry"), dict) else {}
    max_attempts = max(1, int(retry_cfg["max_attempts"])) if "max_attempts" in retry_cfg and retry_cfg["max_attempts"] is not None else 1
    content_mode = str(eng.d.get("notify_content") or "aggregate_only")

    ref_now = engine.dt(now) if now else engine.now_vn()
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=engine.TZ_VN)
    ref_iso = ref_now.isoformat(timespec="seconds")

    eng.con.execute(
        "CREATE TABLE IF NOT EXISTS notification_digest_log("
        "kind TEXT NOT NULL, period_key TEXT NOT NULL, sent_at TEXT NOT NULL, "
        "item_count INTEGER DEFAULT 0, target TEXT DEFAULT '', "
        "status TEXT NOT NULL DEFAULT 'SENT', error TEXT DEFAULT '', attempts INTEGER DEFAULT 0, "
        "PRIMARY KEY (kind, period_key))"
    )
    dl_cols = {r[1] for r in eng.con.execute("PRAGMA table_info(notification_digest_log)")}
    for col, ddl in (("status", "TEXT NOT NULL DEFAULT 'SENT'"), ("error", "TEXT DEFAULT ''"), ("attempts", "INTEGER DEFAULT 0")):
        if col not in dl_cols:
            eng.con.execute(f"ALTER TABLE notification_digest_log ADD COLUMN {col} {ddl}")
    eng.con.execute(
        "CREATE TABLE IF NOT EXISTS notification_digest_item("
        "notification_rowid INTEGER PRIMARY KEY, digest_period TEXT NOT NULL, sent_at TEXT NOT NULL)"
    )

    resolved_channels = _load_channels_from_store() if channels_cfg is None else list(channels_cfg)
    email_targets_p3 = [
        ch["target"].strip() for ch in resolved_channels
        if ch.get("enabled") and ch.get("priority") == "P3" and ch.get("channel_type") == "email" and ch.get("target")
    ]
    out = {"daily_digest": {"sent": False, "failed": False, "count": 0}, "weekly_report": {"sent": False, "failed": False, "count": 0}}

    def _can_attempt(kind, pkey):
        row = eng.con.execute(
            "SELECT status, COALESCE(attempts, 0) AS att FROM notification_digest_log WHERE kind=? AND period_key=?",
            (kind, pkey),
        ).fetchone()
        if not row:
            return True, 0
        if row["status"] == "SENT":
            return False, int(row["att"])
        return int(row["att"]) < max_attempts, int(row["att"])

    # 1. Bản tin hằng ngày (P3 chưa đưa vào bản tin trước đó) lúc daily_digest_at
    d_hh, d_mm = _parse_hhmm(daily_at)
    day_key = ref_now.date().isoformat()
    if (ref_now.hour, ref_now.minute) >= (d_hh, d_mm):
        can_try, prev_att = _can_attempt("daily_digest", day_key)
        if can_try:
            p3_rows = eng.con.execute(
                "SELECT n.rowid, n.incident_id, n.at, n.priority, n.owner, n.message, i.table_name "
                "FROM notification n LEFT JOIN incident i ON i.id = n.incident_id "
                "LEFT JOIN notification_digest_item di ON di.notification_rowid = n.rowid "
                "WHERE (n.priority = 'P3' OR n.channel = 'daily_digest') AND di.notification_rowid IS NULL "
                "ORDER BY n.rowid ASC"
            ).fetchall()
            items = [
                engine.sanitize_notification_metadata({
                    "incident_id": r["incident_id"], "at": r["at"], "priority": r["priority"],
                    "table_name": r["table_name"] or "", "owner": r["owner"] or "",
                    "message": engine.sanitize_notification_message(r["message"], content_mode),
                }, content_mode)
                for r in p3_rows
            ]
            digest_rec = engine.sanitize_notification_metadata({
                "digest_date": day_key, "dispatched_at": ref_iso, "priority": "P3",
                "channel": "daily_digest", "count": len(items), "items": items,
            }, content_mode)
            target_fp = obox / f"daily_digest_{day_key}.jsonl"
            err_msg = ""
            body_txt = "\n".join(f"- #{it.get('incident_id')} [{it.get('table_name')}]: {it.get('message')}" for it in items) or "Không có cảnh báo P3 mới."
            if email_targets_p3 or (os.environ.get("DQ_SMTP_HOST") and os.environ.get("DQ_SMTP_TO")):
                try:
                    eres = notifiers.send_email_digest(
                        f"[Bản tin DQ P3] {day_key} ({len(items)} mục)", body_txt,
                        to_addrs=email_targets_p3 or None, notify_content=content_mode,
                    )
                    if not eres.get("sent"):
                        err_msg = str(eres.get("reason") or "send_email_digest failed")
                except Exception as exc:
                    _LOGGER.warning("POL-03: gửi email daily_digest thất bại: %s", exc)
                    err_msg = str(exc)
            if not err_msg:
                with open(target_fp, "a", encoding="utf-8") as f:
                    f.write(json.dumps(digest_rec, ensure_ascii=False) + "\n")
                for r in p3_rows:
                    eng.con.execute(
                        "INSERT OR IGNORE INTO notification_digest_item(notification_rowid, digest_period, sent_at) VALUES(?,?,?)",
                        (r["rowid"], day_key, ref_iso),
                    )
            st_val = "FAILED" if err_msg else "SENT"
            eng.con.execute(
                "INSERT OR REPLACE INTO notification_digest_log(kind, period_key, sent_at, item_count, target, status, error, attempts) "
                "VALUES(?,?,?,?,?,?,?,?)",
                ("daily_digest", day_key, ref_iso, len(items), target_fp.name, st_val, err_msg, prev_att + 1),
            )
            out["daily_digest"] = {
                "sent": not bool(err_msg), "failed": bool(err_msg), "error": err_msg,
                "attempts": prev_att + 1, "count": len(items), "target": str(target_fp),
            }

    # 2. Báo cáo tuần (Tier 4) lúc weekly_report_at
    w_wd, w_hh, w_mm = _parse_weekly_spec(weekly_at)
    iso_y, iso_w, _ = ref_now.isocalendar()
    week_key = f"{iso_y}-W{iso_w:02d}"
    if ref_now.weekday() == w_wd and (ref_now.hour, ref_now.minute) >= (w_hh, w_mm):
        can_try_w, prev_att_w = _can_attempt("weekly_report", week_key)
        if can_try_w:
            t4_tables = sorted(t for t, row in eng.tables.items() if int(row.get("tier") or 4) == 4)
            t4_items = []
            if t4_tables:
                ph = ",".join("?" * len(t4_tables))
                since_iso = (ref_now - timedelta(days=7)).date().isoformat()
                inc_rows = eng.con.execute(
                    f"SELECT id, table_name, priority, status, monitor_ids, last_anomaly_for FROM incident "
                    f"WHERE table_name IN ({ph}) AND COALESCE(last_anomaly_for, '') >= ? ORDER BY id ASC",
                    (*t4_tables, since_iso),
                ).fetchall()
                for ir in inc_rows:
                    t4_items.append(engine.sanitize_notification_metadata({
                        "incident_id": ir["id"], "table_name": ir["table_name"], "priority": ir["priority"],
                        "message": f"{ir['table_name']} ({ir['monitor_ids']}) kỳ {ir['last_anomaly_for']} [{ir['status']}]",
                    }, content_mode))
            w_rec = engine.sanitize_notification_metadata({
                "report_week": week_key, "dispatched_at": ref_iso, "tier": 4,
                "channel": "weekly_report", "count": len(t4_items), "items": t4_items,
            }, content_mode)
            w_fp = obox / f"weekly_report_{week_key}.jsonl"
            with open(w_fp, "a", encoding="utf-8") as f:
                f.write(json.dumps(w_rec, ensure_ascii=False) + "\n")
            eng.con.execute(
                "INSERT OR REPLACE INTO notification_digest_log(kind, period_key, sent_at, item_count, target, status, error, attempts) "
                "VALUES(?,?,?,?,?,?,?,?)",
                ("weekly_report", week_key, ref_iso, len(t4_items), w_fp.name, "SENT", "", prev_att_w + 1),
            )
            out["weekly_report"] = {"sent": True, "failed": False, "attempts": prev_att_w + 1, "count": len(t4_items), "target": str(w_fp)}

    eng.con.commit()
    return out


def run_digest(met_db=None, now=None):
    """POL-03 & R-20: Chạy chu kỳ gom bản tin ngày / báo cáo tuần dưới khóa RUN_LOCK và ghi log_event."""
    with RUN_LOCK:
        eng = engine.Engine(str(met_db or MET_DB), cfg_dir=CFG_DIR)
        try:
            res = run_scheduled_digests(eng, now=now)
            log_event("digest", res)
            return res
        finally:
            eng.con.close()


def run_gate(table_name, met_db=None, cfg_dir=None):
    """POL-01 (Q-57, UC-43): Kiểm tra trạng thái gắn nhãn 'chưa đủ dữ liệu' cho bảng downstream; không chặn publish."""
    eng = engine.Engine(str(met_db or MET_DB), cfg_dir=cfg_dir or CFG_DIR)
    try:
        res = notifiers.get_downstream_label_status(eng, table_name)
        return {"table": table_name, **res}
    finally:
        eng.con.close()


def log_event(mode, info):
    rec = {"at": engine.now_vn_iso(), "mode": mode, **info}
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def _get_max_day(wh):
    r = wh.execute("SELECT MAX(ngay_du_lieu), COUNT(DISTINCT ngay_du_lieu) FROM src_hoso_trogiup").fetchone()
    return (date.fromisoformat(r[0]) if r and r[0] else None), int(r[1] or 0)


def run_backfill(days=91, seed=42, end_date=None, base_rows=4000):
    _require_lab_mode("backfill")
    with RUN_LOCK:
        for p in (WH_DB, MET_DB):
            if p.exists():
                os.remove(p)
        if OUTBOX_DIR.exists():
            for fp in OUTBOX_DIR.glob("*.jsonl"):
                fp.unlink()
        wh = warehouse_etl.init_warehouse(WH_DB)
        eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
        try:
            rnd = random.Random(seed)
            end_d = date.fromisoformat(end_date) if end_date else (date.today() - timedelta(days=1))
            start_d = end_d - timedelta(days=days - 1)

            total_pts = 0
            storage = 1.0e12
            for i in range(days):
                day = start_d + timedelta(days=i)
                days_before_end = (end_d - day).days
                fault = warehouse_etl.LIVE_FAULT_PLAN.get(days_before_end)
                drift_elapsed = (21 - days_before_end) if days_before_end <= 21 else 0
                storage += 2.2e9
                rows = warehouse_etl.generate_day_source_rows(
                    day, rnd, eng.holidays, fault=fault, drift_days_elapsed=drift_elapsed,
                    day_index=i, base_rows=base_rows,
                )
                warehouse_etl.run_day_etl(wh, day, rows, fault=fault, rnd=rnd, day_index=i, storage_bytes=storage)
                # Thu đủ 31/31 metric (truy cập theo giờ thu cho 28 ngày gần nhất để nhẹ SQLite)
                total_pts += collect_local.collect_all_for_day(wh, eng, str(day), include_hourly=(days_before_end < 28))

            eng.con.commit()
            eng.replay(auto_label=False)
            eng.run_multivariate_sweep(str(end_d))
            eng.con.commit()
            dispatch_outbox(eng)
            out = eng.write_run(RUNS_DIR, f"backfill-{days}d")

            table_counts = {}
            for tbl in ("dm_tinh", "dm_dvhc", "dm_loai_giaodich", "src_hoso_trogiup", "raw_giaodich_trogiup",
                        "stg_giaodich_trogiup", "core_congdan_huong", "core_chitiet_chitra",
                        "fct_chitra_ngay", "rpt_tonghop_tinh_ngay", "ml_feature_congdan", "sandbox_phantich", "etl_job_log"):
                table_counts[tbl] = wh.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]

            s = eng.summary()
            distinct_mets = [r[0] for r in eng.con.execute("SELECT DISTINCT metric FROM metric_point ORDER BY metric")]
            info = {
                "range": f"{start_d}..{end_d}",
                "days": days,
                "total_warehouse_rows": sum(table_counts.values()),
                "table_counts": table_counts,
                "metric_points": total_pts,
                "distinct_metrics_count": len(distinct_mets),
                "root_incidents": s["root_incidents"],
                "child_incidents": s["child_incidents"],
                "notifications": s["notifications"],
                "run_dir": str(out),
            }
            log_event("backfill", info)
            print(f"[BACKFILL] Hoàn tất {days} ngày ({start_d} .. {end_d}) | {len(distinct_mets)} loại metric")
            print(f"  Tổng bản ghi thật trong warehouse.db: {info['total_warehouse_rows']:,}")
            print(f"  Tổng điểm metric SQL: {total_pts:,} | Sự cố gốc: {s['root_incidents']} | Con: {s['child_incidents']} | Thông báo: {s['notifications']}")
            return info
        finally:
            wh.close()
            eng.con.close()


def run_advance(n_days=1, fault=None, slow_batch=False, base_rows=4000):
    """Nạp nối tiếp N ngày mới liên tiếp tính từ MAX(ngay_du_lieu) + 1 trong warehouse.db."""
    _require_lab_mode("advance")
    with RUN_LOCK:
        wh = warehouse_etl.init_warehouse(WH_DB)
        eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
        try:
            max_d, existing_days = _get_max_day(wh)
            start_d = (max_d + timedelta(days=1)) if max_d else date.today()

            last_storage = wh.execute("SELECT MAX(storage_bytes) FROM ops_daily_telemetry").fetchone()[0] or 1.2e12
            days_loaded = []
            total_pts = 0
            last_counts = {}
            for step in range(max(1, int(n_days))):
                day = start_d + timedelta(days=step)
                day_s = str(day)
                is_last = (step == int(n_days) - 1)
                cur_fault = fault if is_last else None
                rnd = random.Random(int(day.strftime("%Y%m%d")))
                day_idx = existing_days + step
                last_storage += 2.2e9
                rows = warehouse_etl.generate_day_source_rows(day, rnd, eng.holidays, fault=cur_fault, day_index=day_idx, base_rows=base_rows)

                if is_last and slow_batch:
                    night = day + timedelta(days=1)
                    expected = len(rows)
                    for hhmm, pct, rate in (("01:30", 0.10, 0.18), ("02:30", 0.30, 0.15), ("03:30", 0.50, 0.16)):
                        eng.ingest({
                            "table_name": "raw_giaodich_trogiup", "metric": "load_progress",
                            "observed_for": day_s, "collected_at": f"{night}T{hhmm}:00{TZ}",
                            "value": expected * pct, "payload": {"rate": rate, "expected_total": float(expected)},
                        })

                last_counts = warehouse_etl.run_day_etl(wh, day, rows, fault=cur_fault, rnd=rnd, day_index=day_idx, storage_bytes=last_storage)
                col_at = f"{day + timedelta(days=1)}T05:05:00{TZ}"
                total_pts += collect_local.collect_all_for_day(wh, eng, day_s, collected_at=col_at, include_hourly=True)
                days_loaded.append(day_s)

            eng.con.commit()
            eng.replay(auto_label=False)
            mv = eng.run_multivariate_sweep(days_loaded[-1])
            eng.con.commit()
            dispatch_outbox(eng)
            out = eng.write_run(RUNS_DIR, f"advance-{days_loaded[-1]}")
            s = eng.summary()
            info = {
                "days_loaded": days_loaded, "n_days": len(days_loaded), "fault": fault, "slow_batch": slow_batch,
                "last_etl_counts": last_counts, "metric_points_added": total_pts,
                "root_incidents": s["root_incidents"], "child_incidents": s["child_incidents"],
                "multivariate": {k: v.get("status") for k, v in mv.items()},
                "run_dir": str(out),
            }
            log_event("advance", info)
            print(f"[ADVANCE +{len(days_loaded)}d -> {days_loaded[-1]}] pts=+{total_pts} | root={s['root_incidents']} child={s['child_incidents']}")
            return info
        finally:
            wh.close()
            eng.con.close()


def run_daily(day_s=None, fault=None, slow_batch=False, advance_if_exists=True):
    """Chạy kỳ hằng ngày trên kho lab giả lập; bị chặn ở production (DQ_LAB_MODE=0)."""
    _require_lab_mode("daily")
    with RUN_LOCK:
        wh = warehouse_etl.init_warehouse(WH_DB)
        try:
            max_d, _ = _get_max_day(wh)
            if day_s is None:
                today = date.today()
                if max_d and max_d < today:
                    gap = (today - max_d).days
                    wh.close()
                    wh = None
                    return run_advance(n_days=gap, fault=fault, slow_batch=slow_batch)
                if max_d and max_d >= today and advance_if_exists:
                    wh.close()
                    wh = None
                    return run_advance(n_days=1, fault=fault, slow_batch=slow_batch)
            # Trường hợp chỉ định ngày cụ thể
            eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
            try:
                day = date.fromisoformat(day_s) if day_s else date.today()
                day_s = str(day)
                rnd = random.Random(int(day.strftime("%Y%m%d")))
                rows = warehouse_etl.generate_day_source_rows(day, rnd, eng.holidays, fault=fault)
                counts = warehouse_etl.run_day_etl(wh, day, rows, fault=fault, rnd=rnd)
                pts = collect_local.collect_all_for_day(wh, eng, day_s, collected_at=datetime.now().astimezone().isoformat(timespec="seconds"))
                eng.con.commit()
                eng.replay(auto_label=False)
                mv = eng.run_multivariate_sweep(day_s)
                eng.con.commit()
                dispatch_outbox(eng)
                out = eng.write_run(RUNS_DIR, f"daily-{day_s}")
                s = eng.summary()
                info = {
                    "day": day_s, "fault": fault, "etl_counts": counts, "metric_points": pts,
                    "root_incidents": s["root_incidents"], "child_incidents": s["child_incidents"],
                    "multivariate": {k: v.get("status") for k, v in mv.items()}, "run_dir": str(out),
                }
                log_event("daily", info)
                return info
            finally:
                eng.con.close()
        finally:
            if wh is not None:
                wh.close()


def run_k03():
    # BUG-07 / R-18 & BUG-11 & R-20: luôn giữ RUN_LOCK, đóng kết nối DB, tắt refresh_ml ở chu kỳ metadata nhanh
    with RUN_LOCK, closing(sqlite3.connect(WH_DB)) as wh:
        eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
        try:
            max_d, _ = _get_max_day(wh)
            day_s = str(max_d or date.today())
            now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
            total_rows = wh.execute("SELECT COUNT(*) FROM raw_giaodich_trogiup").fetchone()[0]
            collect_local.collect_k03_metadata(wh, eng, day_s, now_iso, 1)
            eng.con.commit()
            eng.replay(auto_label=False, refresh_ml=False)
            dispatch_outbox(eng)
            # POL-03 (UC-42.O5): K-03 chạy mỗi giờ nên mang luôn việc gom bản tin; giờ gửi đọc từ notify_schedule mỗi lần chạy
            # ponytail: bản tin trễ tối đa 1 chu kỳ K-03 sau giờ đặt; cần đúng phút thì tách tác vụ digest riêng (--mode digest)
            digest = run_scheduled_digests(eng)
            info = {"day": day_s, "raw_total_rows": total_rows, "heartbeat": "OK", "digest": digest}
            log_event("k03", info)
            return info
        finally:
            eng.con.close()


def run_k04():
    # BUG-07 / R-18 & BUG-11 & R-20
    with RUN_LOCK, closing(sqlite3.connect(WH_DB)) as wh:
        eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
        try:
            max_d, _ = _get_max_day(wh)
            day_s = str(max_d or date.today())
            now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
            collect_local.collect_k04_governance(wh, eng, day_s, now_iso)
            eng.con.commit()
            eng.replay(auto_label=False, refresh_ml=False)
            dispatch_outbox(eng)
            info = {"day": day_s, "governance": "OK"}
            log_event("k04", info)
            return info
        finally:
            eng.con.close()


def run_k05(day_s=None):
    """FIX-06: Chu kỳ K-05 — thu lưu lượng truy cập theo giờ (MET-28 access_volume)."""
    with RUN_LOCK, closing(sqlite3.connect(WH_DB)) as wh:
        eng = engine.Engine(str(MET_DB), cfg_dir=CFG_DIR)
        try:
            max_d, _ = _get_max_day(wh)
            target_day = day_s or str(max_d or (date.today() - timedelta(days=1)))
            pts = collect_local.collect_k05_access(wh, eng, target_day)
            eng.con.commit()
            eng.replay(auto_label=False, refresh_ml=False)
            dispatch_outbox(eng)
            info = {"day": target_day, "metric_points": pts, "access_k05": "OK"}
            log_event("k05", info)
            print(f"[K-05] Thu MET-28 access_volume kỳ {target_day}: +{pts} điểm")
            return info
        finally:
            eng.con.close()


def run_domains_backfill(domains_arg="all", days=45, seed=101, rows_per_day=300):
    """Dựng và nạp dữ liệu cho các domain mở rộng (y_te, dan_cu, thue, ngan_hang, giao_duc)."""
    _require_lab_mode("domains-backfill")
    import config_store
    import domains
    with RUN_LOCK:
        store = config_store.ConfigStore(LAB_DIR / "config.db", CFG_DIR)
        try:
            dids = list(domains.NEW_DOMAIN_IDS) if domains_arg == "all" else [x.strip() for x in domains_arg.split(",") if x.strip()]
            info = domains.backfill_domains(WH_DB, MET_DB, CFG_DIR, store, domain_ids=dids, days=days, seed=seed, rows_per_day=rows_per_day)
            log_event("domains-backfill", info)
            print(f"[DOMAINS BACKFILL] {len(info['domains'])} domain ({info['range']}) | +{info['metric_points_added']:,} điểm | DB={info['db_sizes_mb']}")
            return info
        finally:
            store.con.close()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["backfill", "daily", "advance", "k03", "k04", "k05", "gate", "digest", "domains-backfill"], required=True)
    ap.add_argument("--days", type=int, default=91)
    ap.add_argument("--date", default=None)
    ap.add_argument("--fault", default=None)
    ap.add_argument("--slow-batch", action="store_true")
    ap.add_argument("--table", default=None, help="Tên bảng kiểm tra trạng thái gắn nhãn P1 'chưa đủ dữ liệu' theo Q-57 (--mode gate)")
    ap.add_argument("--met-db", default=None, help="Đường dẫn metrics.db tùy chọn")
    ap.add_argument("--domains", default="all", help="Danh sách domain cách bằng dấu phẩy hoặc 'all' (--mode domains-backfill)")
    a = ap.parse_args(argv)
    if a.mode == "backfill":
        run_backfill(days=a.days, end_date=a.date)
    elif a.mode == "advance":
        run_advance(n_days=a.days, fault=a.fault, slow_batch=a.slow_batch)
    elif a.mode == "daily":
        run_daily(day_s=a.date, fault=a.fault, slow_batch=a.slow_batch)
    elif a.mode == "k03":
        run_k03()
    elif a.mode == "k04":
        run_k04()
    elif a.mode == "k05":
        run_k05(day_s=a.date)
    elif a.mode == "domains-backfill":
        run_domains_backfill(domains_arg=a.domains, days=a.days if a.days != 91 else 45)
    elif a.mode == "digest":
        print(json.dumps(run_digest(met_db=a.met_db), ensure_ascii=False))
    elif a.mode == "gate":
        if not a.table:
            ap.error("--mode gate yêu cầu --table <tên_bảng>")
        res = run_gate(a.table, met_db=a.met_db)
        print(json.dumps(res, ensure_ascii=False))
        sys.exit(1 if res["blocked"] else 0)


if __name__ == "__main__":
    main()
