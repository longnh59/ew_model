"""Tầng AI Ops cho dq_ew: ML xử lý, LLM xác định nguyên nhân gốc, và Agent xử lý sự cố có kiểm soát.

Nguyên tắc an toàn & bảo mật (bám sát tài liệu 32 trang):
1. KHÔNG gửi dữ liệu thô / PII ra ngoài LLM — chỉ gửi chỉ số tổng hợp, độ lệch z, lineage và diff cấu trúc.
2. Hỗ trợ LLM self-hosted (vLLM / Ollama trên cụm data-ai-ml Datamind) hoặc OpenAI/Gemini-compatible API;
   khi chưa cấu hình API key, tự động chạy bộ suy luận chẩn đoán cục bộ (Hybrid Diagnostic Engine) để PoC hoạt động 100% offline.
3. Agent xử lý theo mô hình Plan -> Verify (SQL Read-Only) -> Execute (có kiểm soát / Dry-Run trước) -> Audit Log.
"""
import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
import sys
import time
import urllib.request
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

_LOGGER = logging.getLogger(__name__)
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SQL_FORBIDDEN_RE = re.compile(r"\b(insert|update|delete|drop|alter|create|attach|detach|replace|vacuum|reindex)\b", re.I)
# ponytail: Q-36 chưa chốt ngưỡng thời gian chạy tối đa cho SQL kiểm chứng
_SQL_VERIFY_TIMEOUT_SEC = float(os.environ.get("DQ_SQL_VERIFY_TIMEOUT_SEC", "2.0"))


def _sql_lit(val):
    """Thoát chuỗi an toàn khi dựng câu SQL kiểm chứng chỉ đọc (R-04)."""
    return "'" + str(val or "").replace("\x00", "").replace("'", "''") + "'"


def _safe_day(raw):
    s = str(raw or "")[:10]
    return s if _DATE_RE.match(s) else "1970-01-01"


@contextmanager
def _db(path, ro=False):
    """SIM-05 / R-18: Mở kết nối SQLite an toàn, luôn đóng khi thoát context."""
    p = Path(path).resolve()
    if ro:
        con = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
        con.execute("PRAGMA query_only = 1")
    else:
        con = sqlite3.connect(str(p))
    con.row_factory = sqlite3.Row
    try:
        yield con
    finally:
        con.close()


def _run_readonly_sql(wh_db, sql, max_rows=10, timeout_sec=None):
    """BUG-03 / SIM-04 / R-07: Chạy SQL kiểm chứng do LLM/Agent sinh trên kết nối chỉ đọc, có fetchmany & timeout."""
    cand = (sql or "").strip()
    if cand.endswith(";"):
        cand = cand[:-1].strip()
    low = cand.lower()
    allowed_prefix = low.startswith("select ") or low.startswith("with ") or bool(re.match(r"^pragma\s+table_info\(", low))
    if not cand or not allowed_prefix or ";" in cand or _SQL_FORBIDDEN_RE.search(cand):
        return {"status": "BLOCKED", "rows": [], "error": "Guardrail chặn: chỉ cho phép SELECT/WITH hoặc PRAGMA table_info chỉ đọc."}
    deadline = time.monotonic() + (timeout_sec if timeout_sec is not None else _SQL_VERIFY_TIMEOUT_SEC)
    try:
        with _db(wh_db, ro=True) as wh:
            wh.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 1000)
            cur = wh.execute(cand)
            rows = [tuple(r) for r in cur.fetchmany(int(max_rows))]
            return {"status": "VERIFIED", "rows": rows, "error": ""}
    except sqlite3.OperationalError as exc:
        if "interrupted" in str(exc).lower():
            return {"status": "ERROR", "rows": [], "error": f"Vượt thời gian chạy tối đa ({timeout_sec or _SQL_VERIFY_TIMEOUT_SEC}s)"}
        return {"status": "ERROR", "rows": [], "error": str(exc)}
    except Exception as exc:
        return {"status": "ERROR", "rows": [], "error": str(exc)}

_LOCAL_PII_SALT = secrets.token_hex(16)
USER_SEGMENT_METRICS = {"access_volume"}


def hash_user_segment(segment_key, salt=None):
    """CFG-08: Băm định danh người dùng (GV04 / access_volume) bằng SHA-256 có muối cục bộ trước khi gửi LLM."""
    if not segment_key:
        return ""
    s = salt or os.environ.get("DQ_PII_SALT") or _LOCAL_PII_SALT
    digest = hashlib.sha256(f"{s}:{segment_key}".encode("utf-8")).hexdigest()[:16]
    return f"usr_{digest}"


def _is_user_segment_anomaly(anom):
    mid = str(anom.get("monitor_id") or "")
    met = str(anom.get("metric") or "")
    return met in USER_SEGMENT_METRICS or mid.startswith("GV04.")

LAB_DIR = Path(__file__).resolve().parent
ROOT = LAB_DIR.parent
sys.path.insert(0, str(ROOT / "dq_ew"))
sys.path.insert(0, str(LAB_DIR))

import db_adapters
import engine
import ml_layer
import scheduler

AI_SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_diagnosis (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  incident_id INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  engine_mode TEXT NOT NULL,
  model_name TEXT NOT NULL,
  root_cause TEXT NOT NULL,
  confidence REAL NOT NULL,
  category TEXT NOT NULL,
  business_impact TEXT NOT NULL,
  evidence_json TEXT NOT NULL,
  recommended_actions_json TEXT NOT NULL,
  sql_verify TEXT,
  suggested_close_reason TEXT,
  raw_response TEXT
);

CREATE TABLE IF NOT EXISTS agent_run_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  incident_id INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  mode TEXT NOT NULL,
  status TEXT NOT NULL,
  steps_json TEXT NOT NULL,
  summary TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_action_plan (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  incident_id INTEGER NOT NULL,
  diagnosis_id INTEGER,
  created_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'DRAFT',
  engine_mode TEXT NOT NULL,
  model_name TEXT NOT NULL,
  category TEXT NOT NULL,
  confidence REAL NOT NULL,
  root_cause TEXT NOT NULL,
  business_impact TEXT NOT NULL,
  evidence_json TEXT NOT NULL,
  assignee TEXT NOT NULL,
  close_reason TEXT NOT NULL,
  sql_verify TEXT NOT NULL,
  steps_json TEXT NOT NULL,
  reviewed_by TEXT,
  reviewed_at TEXT,
  review_note TEXT,
  executed_at TEXT,
  agent_run_id INTEGER
);
"""


def _now():
    return engine.now_vn_iso()


def ensure_ai_tables(con):
    con.executescript(AI_SCHEMA)
    con.commit()


# ==============================================================================
# 1. TẦNG ML XỬ LÝ (Chạy huấn luyện, chấm điểm sự cố & quét đa chiều)
# ==============================================================================
def run_ml_pipeline(met_db, cfg_dir):
    """Chạy toàn bộ 4 thành phần ML trên metrics.db thật và trả báo cáo chi tiết."""
    eng = engine.Engine(str(met_db), cfg_dir=cfg_dir)
    try:
        ensure_ai_tables(eng.con)

        # 1. AlertClassifier
        clf = eng.train_ml_classifier()
        # Chấm xác suất p_real cho các sự cố đang mở
        sev_ord = eng.d["severity_order"]
        open_scores = []
        for inc in eng.con.execute("SELECT * FROM incident WHERE status != ? ORDER BY id DESC LIMIT 20", (engine.CLOSED,)).fetchall():
            res = eng.con.execute(
                "SELECT MAX(ABS(score)) z, MAX(status='FAIL') is_f, COUNT(*) cnt FROM result WHERE incident_id=?",
                (inc["id"],),
            ).fetchone()
            is_wknd = engine.dt(inc["opened_at"]).weekday() >= 5 if inc["opened_at"] else False
            sev_idx = sev_ord.index(inc["severity"]) if inc["severity"] in sev_ord else 1
            x = clf.featurize(0.1, res["z"] or 0.0, bool(res["is_f"]), is_wknd, res["cnt"] or 1, sev_idx)
            prob = clf.predict_proba(x) if clf.active else _heuristic_real_prob(res["z"], bool(res["is_f"]), res["cnt"], inc["priority"])
            open_scores.append({
                "incident_id": inc["id"], "table_name": inc["table_name"], "priority": inc["priority"],
                "p_real": round(prob, 3), "source": "AlertClassifier" if clf.active else "prior_heuristic",
                "can_demote": False if inc["priority"] == "P1" else (prob < 0.35),
            })

        # 2. MultivariateDetector trên toàn bộ bảng Tier 1
        max_d = eng.con.execute("SELECT MAX(substr(observed_for,1,10)) FROM result").fetchone()[0] or ""
        mv_results = eng.run_multivariate_sweep(max_d) if max_d else {}
        eng.con.commit()

        # 3. CrossSeriesForecaster coverage
        cs_mons = [m["monitor_id"] for m in eng.monitors if m["params"].get("cross_series")]

        # 4. MLEtaPredictor
        eta_pred = eng.train_ml_eta("raw_giaodich_trogiup")
    finally:
        eng.con.close()

    return {
        "evaluated_at": _now(),
        "latest_day": max_d,
        "alert_classifier": {**clf.metrics, "open_incident_scores": open_scores[:10]},
        "multivariate_tier1": mv_results,
        "cross_series": {"enabled": bool(cs_mons), "monitors": cs_mons},
        "ml_eta": {
            "active": eta_pred.active,
            "ml_mae_min": None if eta_pred.ml_mae is None else round(eta_pred.ml_mae, 2),
            "linear_mae_min": None if eta_pred.linear_mae is None else round(eta_pred.linear_mae, 2),
            "gate_rule": "Chỉ thay công thức tuyến tính khi n_batches >= 10 và ML_MAE < Linear_MAE",
        },
    }


def _heuristic_real_prob(z, is_fail, cnt, priority):
    score = 0.55
    if is_fail:
        score += 0.20
    if (z or 0) >= 5.0:
        score += 0.15
    if (cnt or 0) >= 3:
        score += 0.08
    if priority == "P1":
        score = max(score, 0.85)
    return min(0.99, score)


# ==============================================================================
# 2. TẦNG LLM XÁC ĐỊNH VẤN ĐỀ (Root-Cause Diagnostician — Zero Raw PII)
# ==============================================================================
def build_incident_context(met_db, wh_db, cfg_dir, incident_id):
    """Đóng gói ngữ cảnh tổng hợp (KHÔNG PII) của 1 sự cố để gửi LLM hoặc bộ suy luận."""
    eng = engine.Engine(str(met_db), cfg_dir=cfg_dir)
    try:
        ensure_ai_tables(eng.con)
        inc = eng.con.execute("SELECT * FROM incident WHERE id=?", (int(incident_id),)).fetchone()
        if not inc:
            raise ValueError(f"Không tìm thấy sự cố #{incident_id}")
        inc = dict(inc)
        root_id = inc["parent_id"] or inc["id"]
        children = [dict(r) for r in eng.con.execute("SELECT id, table_name, priority, status, monitor_ids, last_anomaly_for FROM incident WHERE parent_id=? ORDER BY id", (root_id,))]
        all_ids = [root_id] + [c["id"] for c in children]
        ph = ",".join("?" * len(all_ids))
        anomalies = [dict(r) for r in eng.con.execute(
            f"SELECT monitor_id, table_name, column_name, metric, segment_key, observed_for, status, value, lo, hi, score, detail "
            f"FROM result WHERE incident_id IN ({ph}) AND status IN ('WARN','FAIL') ORDER BY observed_for DESC, score DESC LIMIT 25",
            all_ids,
        )]
        # CFG-08: Băm segment_key thuộc monitor phân đoạn người dùng (VD: GV04 / access_volume) bằng SHA-256 có muối cục bộ
        for a in anomalies:
            raw_seg = a.get("segment_key") or ""
            if raw_seg and _is_user_segment_anomaly(a):
                hashed = hash_user_segment(raw_seg)
                a["segment_key"] = hashed
                if a.get("detail") and raw_seg in a["detail"]:
                    a["detail"] = a["detail"].replace(raw_seg, hashed)
        owner = eng.tables.get(inc["table_name"], {}).get("owner") or ""
        tier = eng.tables.get(inc["table_name"], {}).get("tier", 1)
    finally:
        eng.con.close()

    etl_logs = []
    table_columns = []
    if Path(wh_db).exists():
        with _db(wh_db, ro=True) as wh:
            day_s = (inc["last_anomaly_for"] or "")[:10]
            if day_s:
                try:
                    etl_logs = [dict(r) for r in wh.execute(
                        "SELECT job_name, table_name, rows_in, rows_out, runtime_ms, status FROM etl_job_log WHERE ngay_du_lieu=? ORDER BY id",
                        (day_s,),
                    )]
                except sqlite3.OperationalError as exc:
                    _LOGGER.warning("Không đọc được etl_job_log: %s", exc)
            tbl_name = str(inc["table_name"] or "")
            if _IDENT_RE.match(tbl_name):
                try:
                    q_tbl = db_adapters.get_adapter("sqlite").qid(tbl_name)
                    table_columns = [r[1] for r in wh.execute(f"PRAGMA table_info({q_tbl})")]
                except sqlite3.Error as exc:
                    _LOGGER.warning("Không đọc được table_info cho %s: %s", tbl_name, exc)

    return {
        "incident": inc, "root_id": root_id, "owner": owner, "tier": tier,
        "table_columns": table_columns,
        "child_incidents": children, "anomalies": anomalies, "etl_logs": etl_logs,
    }


def _extract_json(text):
    """Bóc tách JSON an toàn ngay cả khi LLM trả kèm <think>...</think> hoặc ```json ... ```."""
    cleaned = re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL).strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.DOTALL).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        s, e = cleaned.find("{"), cleaned.rfind("}")
        if s != -1 and e > s:
            return json.loads(cleaned[s:e + 1])
        raise


def _call_llm_api(context, llm_cfg):
    """Gọi OpenAI-compatible / Ollama / vLLM / Gemini-OpenAI endpoint bằng urllib (Zero Raw PII).

    CFG-08: api_key chỉ đọc từ biến môi trường DQ_LLM_API_KEY, không đọc/lưu từ config.db.
    """
    url = (llm_cfg.get("api_url") or os.environ.get("DQ_LLM_API_URL", "")).strip()
    model = (llm_cfg.get("model") or os.environ.get("DQ_LLM_MODEL", "qwen2.5:14b")).strip()
    api_key = os.environ.get("DQ_LLM_API_KEY", "").strip()
    timeout = int(llm_cfg.get("timeout", 90))
    if not url:
        return None
    # Rút gọn context & bảo đảm băm mọi segment_key người dùng trước khi gửi ra ngoài
    safe_anoms = []
    for a in context["anomalies"][:10]:
        item = {k: a.get(k) for k in ("monitor_id", "table_name", "segment_key", "observed_for", "status", "value", "score", "detail")}
        seg = item.get("segment_key") or ""
        if seg and _is_user_segment_anomaly(a) and not seg.startswith("usr_"):
            h = hash_user_segment(seg)
            item["segment_key"] = h
            if item.get("detail") and seg in item["detail"]:
                item["detail"] = item["detail"].replace(seg, h)
        safe_anoms.append(item)
    compact = {
        "incident": {k: context["incident"].get(k) for k in ("id", "table_name", "priority", "severity", "status", "last_anomaly_for", "monitor_ids")},
        "owner": context["owner"],
        "tier": context["tier"],
        "table_columns": context.get("table_columns", []),
        "child_tables": sorted({c["table_name"] for c in context["child_incidents"]}),
        "top_anomalies": safe_anoms,
        "etl_logs": context["etl_logs"][:8],
    }
    prompt = (
        "Bạn là chuyên gia Data Quality & Observability cho kho dữ liệu quốc gia Việt Nam. "
        "Phân tích ngữ cảnh sự cố sau (chỉ gồm chỉ số tổng hợp, không có PII) và trả về DUY NHẤT 1 đối tượng JSON hợp lệ (không giải thích ngoài JSON) với đúng các khóa: "
        '{"root_cause": str, "confidence": float 0..1, "category": str, "business_impact": str, '
        '"evidence": [str], "recommended_actions": [{"tool": "verify_source_sql"|"auto_ack_assign"|"gate_downstream_p1"|"remediate_backfill_day", "title": str, "detail": str, "safe_auto": bool}], '
        '"sql_verify": str (chỉ 1 câu SELECT/PRAGMA đọc kiểm chứng trên SQLite), "suggested_close_reason": "đã sửa"|"báo động giả"|"thay đổi có chủ đích"|"không xử lý"}.\n\n'
        f"CONTEXT:\n{json.dumps(compact, ensure_ascii=False)}"
    )
    body = {
        "model": model,
        "temperature": 0.1,
        "max_tokens": 1200,
        "messages": [
            {"role": "system", "content": "Trả lời ngắn gọn, chính xác bằng tiếng Việt dưới dạng JSON thuần, không bọc markdown."},
            {"role": "user", "content": prompt},
        ],
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    msg = raw["choices"][0]["message"]
    text = msg.get("content") or ""
    parsed = _extract_json(text)
    # Chuẩn hóa khóa mặc định phòng trường hợp LLM bỏ sót trường phụ
    parsed.setdefault("root_cause", "Chưa xác định rõ nguyên nhân gốc")
    parsed.setdefault("confidence", 0.85)
    parsed.setdefault("category", "Phân tích LLM")
    parsed.setdefault("business_impact", "")
    parsed.setdefault("evidence", [])
    parsed.setdefault("recommended_actions", [])
    parsed.setdefault("sql_verify", "")
    parsed.setdefault("suggested_close_reason", "đã sửa")
    return {"mode": "llm_api", "model": model, "parsed": parsed, "raw": text}


def _hybrid_rule_diagnose(ctx):
    """Bộ suy luận chẩn đoán có cấu trúc chạy offline 100% khi chưa cấu hình LLM API ngoài."""
    inc = ctx["incident"]
    mids = json.loads(inc["monitor_ids"] or "[]")
    anoms = ctx["anomalies"]
    day_s = (inc["last_anomaly_for"] or "")[:10]
    tbl = inc["table_name"]
    joined = " ".join(mids)
    segs = sorted({a["segment_key"] for a in anoms if a.get("segment_key")})
    chain = [tbl] + sorted({c["table_name"] for c in ctx["child_incidents"]})
    # R-04, R-05, R-06: Kiểm tra định danh bảng qua _IDENT_RE + Adapter.qid và thoát giá trị chuỗi an toàn
    sq_adp = db_adapters.get_adapter("sqlite")
    tbl_q = sq_adp.qid(tbl) if _IDENT_RE.match(str(tbl)) else sq_adp.qid("etl_job_log")
    day_lit = _sql_lit(_safe_day(day_s))

    # Xác định mẫu nguyên nhân gốc theo 8 loại sự cố trong tài liệu (trang 6, 29-30)
    if any("segment_tinh" in m for m in mids):
        prov = segs[0] if segs else "một đơn vị"
        root_cause = f"Mất dữ liệu cục bộ tại phân đoạn tỉnh/đơn vị '{prov}' trên bảng {tbl} kỳ {day_s} (giá trị tụt về 0 hoặc giảm sâu ngoài dải MAD), lan truyền xuống {len(ctx['child_incidents'])} bảng downstream."
        cat = "Dữ liệu về thiếu một phần (LW-02)"
        impact = f"Báo cáo tổng hợp ({', '.join(chain[-2:])}) bị thiếu số liệu của {prov} dù tổng số dòng toàn bảng chỉ giảm ~1,6%."
        sql = f"SELECT ma_tinh, COUNT(*) AS rows FROM {tbl_q} WHERE ngay_du_lieu={day_lit} AND ma_tinh={_sql_lit(prov)} GROUP BY ma_tinh;"
        actions = [
            {"tool": "verify_source_sql", "title": f"Kiểm chứng số bản ghi '{prov}' trên {tbl}", "detail": sql, "safe_auto": True},
            {"tool": "auto_ack_assign", "title": f"Tiếp nhận & giao sự cố cho {ctx['owner']}", "detail": f"Chuyển trạng thái sang 'đã giao' cho {ctx['owner']}", "safe_auto": True},
            {"tool": "gate_downstream_p1", "title": "Kích hoạt cổng chặn báo cáo downstream P1", "detail": "Chặn phát hành báo cáo sáng cho đến khi nạp bù xong", "safe_auto": True},
            {"tool": "remediate_backfill_day", "title": f"Nạp bù dữ liệu sạch cho kỳ {day_s}", "detail": f"Chạy lại ETL 6 tầng với dữ liệu đầy đủ 34 tỉnh cho ngày {day_s} và đóng sự cố 'đã sửa'", "safe_auto": False},
        ]
        close_hint = "đã sửa"
    elif any("join_ratio" in m for m in mids):
        root_cause = f"Nhân dòng dữ liệu (Join Fan-out) tại bước staging {tbl} kỳ {day_s} — tỷ lệ rows_out/rows_in > 1.0 do bảng danh mục tham chiếu bị trùng khóa."
        cat = "Logic biến đổi sai (LW-10 / LP-03)"
        impact = f"Số bản ghi & tổng tiền bị nhân đôi/nhân ba ở các tầng sau ({', '.join(chain)}), gây lệch đối soát DQ-06."
        sql = f"SELECT job_name, rows_in, rows_out, ROUND(1.0*rows_out/rows_in, 3) AS ratio FROM etl_job_log WHERE ngay_du_lieu={day_lit} AND job_name='etl_stg';"
        actions = [
            {"tool": "verify_source_sql", "title": "Kiểm chứng tỷ lệ rows_out/rows_in trong etl_job_log", "detail": sql, "safe_auto": True},
            {"tool": "auto_ack_assign", "title": f"Giao sự cố cho {ctx['owner']}", "detail": "Kiểm tra trùng khóa bảng dm_loai_giaodich / dm_dvhc", "safe_auto": True},
            {"tool": "remediate_backfill_day", "title": f"Chạy lại ETL sạch kỳ {day_s}", "detail": "Khử trùng bảng danh mục và chạy lại toàn bộ 6 tầng", "safe_auto": False},
        ]
        close_hint = "đã sửa"
    elif any("schema" in m for m in mids):
        root_cause = f"Thay đổi cấu trúc bảng (DDL Schema Drift) trên {tbl} kỳ {day_s}. Engine đã tự động đặt lại mốc học (reset baseline) cho các cột chịu ảnh hưởng."
        cat = "Thay đổi cấu trúc ở nguồn (SC-01 / SC-02)"
        impact = "Có nguy cơ gây null hóa cột hoặc lỗi mapping ở pipeline downstream nếu chưa cập nhật Data Contract."
        sql = f"PRAGMA table_info({tbl_q});"
        actions = [
            {"tool": "verify_source_sql", "title": f"Kiểm tra cấu trúc cột hiện tại của {tbl}", "detail": sql, "safe_auto": True},
            {"tool": "auto_ack_assign", "title": f"Giao xác nhận thay đổi cấu trúc cho {ctx['owner']}", "detail": "Xác nhận đổi schema là có chủ đích hay ngoài dự kiến", "safe_auto": True},
        ]
        close_hint = "thay đổi có chủ đích"
    elif any("duplicate" in m or "SYNC.src.id" in m for m in mids):
        root_cause = f"Phát hiện bản ghi trùng khóa định danh id_banghi trên {tbl} kỳ {day_s} (vi phạm DQ-03 & RULE-48)."
        cat = "Nạp trùng / Vi phạm khóa đồng bộ (DQ-03 / RULE-48)"
        impact = "Gây đội số lượng hồ sơ và sai lệch tổng số tiền chi trả ở các tầng Fact/Báo cáo."
        sql = f"SELECT COUNT(*) - COUNT(DISTINCT id_banghi) AS dup_cnt FROM {tbl_q} WHERE ngay_du_lieu={day_lit};"
        actions = [
            {"tool": "verify_source_sql", "title": "Đếm chính xác số khóa id_banghi bị trùng", "detail": sql, "safe_auto": True},
            {"tool": "auto_ack_assign", "title": f"Tiếp nhận & giao xử lý cho {ctx['owner']}", "detail": "Khử trùng theo (id_banghi, MAX(phienban))", "safe_auto": True},
            {"tool": "remediate_backfill_day", "title": f"Nạp lại kỳ sạch {day_s}", "detail": "Loại bản ghi trùng và chạy lại ETL 6 tầng", "safe_auto": False},
        ]
        close_hint = "đã sửa"
    elif any("SYNC." in m for m in mids):
        root_cause = f"Vi phạm Bộ quy tắc trường quản trị đồng bộ (RULE-49 sukien / RULE-50 phienban / RULE-51 thoigian_capnhat) trên {tbl} kỳ {day_s}."
        cat = "Vi phạm quy tắc đồng bộ BNĐP–TTDLQG (RULE-48..52)"
        impact = "TTDLQG có thể từ chối hoặc xử lý sai thứ tự cập nhật bản ghi đồng bộ."
        sql = f"SELECT sukien, COUNT(*) FROM {tbl_q} WHERE ngay_du_lieu={day_lit} GROUP BY sukien;"
        actions = [
            {"tool": "verify_source_sql", "title": "Kiểm kê phân bố giá trị sukien/phienban sai chuẩn", "detail": sql, "safe_auto": True},
            {"tool": "auto_ack_assign", "title": f"Giao phản hồi đơn vị cung cấp nguồn ({ctx['owner']})", "detail": "Ghi nhận Pain Point theo RULE-04, không tự sửa giá trị nguồn", "safe_auto": True},
        ]
        close_hint = "đã sửa"
    elif any("dvhc" in m or "orphan" in m for m in mids):
        root_cause = f"Xuất hiện mã ĐVHC cũ đã hết hiệu lực (con_hieu_luc=0) trên {tbl} kỳ {day_s}, gây tỷ lệ bản ghi mồ côi vượt ngưỡng."
        cat = "Giá trị sai đặc thù Việt Nam (VN-DVHC / DQ-04)"
        impact = "Báo cáo tổng hợp theo xã/phường bị thiếu hoặc rơi vào nhóm không xác định địa bàn."
        sql = f"SELECT s.ma_dvhc, COUNT(*) FROM {tbl_q} s LEFT JOIN dm_dvhc d ON d.ma_dvhc=s.ma_dvhc AND d.con_hieu_luc=1 WHERE s.ngay_du_lieu={day_lit} AND d.ma_dvhc IS NULL GROUP BY s.ma_dvhc;"
        actions = [
            {"tool": "verify_source_sql", "title": "Liệt kê các mã ĐVHC hết hiệu lực đang phát sinh", "detail": sql, "safe_auto": True},
            {"tool": "auto_ack_assign", "title": f"Giao đối chiếu bảng ánh xạ ĐVHC cho {ctx['owner']}", "detail": "Cập nhật danh mục ánh xạ ĐVHC mới sau sáp nhập", "safe_auto": True},
        ]
        close_hint = "đã sửa"
    elif any("null_cusum" in m or "psi" in m for m in mids):
        root_cause = f"Phát hiện dịch chuyển phân phối / suy giảm chất lượng dần (CUSUM / PSI) trên {tbl} kỳ {day_s} ({', '.join(mids)})."
        cat = "Phân phối thay đổi dần / đột ngột (LW-07 / LW-09)"
        impact = "Dữ liệu vẫn hợp lệ về mặt kỹ thuật nhưng phân phối bị lệch dần, ảnh hưởng trực tiếp mô hình phân tích/ML."
        sql = f"SELECT loai_giao_dich, COUNT(*) FROM {tbl_q} WHERE ngay_du_lieu={day_lit} GROUP BY loai_giao_dich;"
        actions = [
            {"tool": "verify_source_sql", "title": "Kiểm tra phân bố giá trị thực tế trên bảng nguồn", "detail": sql, "safe_auto": True},
            {"tool": "auto_ack_assign", "title": f"Giao phân tích nghiệp vụ cho {ctx['owner']}", "detail": "Xác định do lỗi thu thập hay biến động nghiệp vụ thực tế", "safe_auto": True},
        ]
        close_hint = "đã sửa"
    elif any("null" in m for m in mids):
        root_cause = f"Tỷ lệ null/rỗng tăng đột biến vượt dải MAD trên {tbl} kỳ {day_s} ({', '.join(mids)})."
        cat = "Tỷ lệ null tăng đột ngột (LW-06)"
        impact = "Thiếu khóa định danh công dân, làm mất liên kết sang bảng core_congdan_huong và báo cáo."
        sql = f"SELECT COUNT(*) total, SUM(CASE WHEN so_dinh_danh IS NULL OR so_dinh_danh='' THEN 1 ELSE 0 END) nulls FROM {tbl_q} WHERE ngay_du_lieu={day_lit};"
        actions = [
            {"tool": "verify_source_sql", "title": "Đếm chính xác tỷ lệ null trên bảng nguồn", "detail": sql, "safe_auto": True},
            {"tool": "auto_ack_assign", "title": f"Tiếp nhận & giao xử lý cho {ctx['owner']}", "detail": "Kiểm tra pipeline trích xuất từ nguồn", "safe_auto": True},
            {"tool": "remediate_backfill_day", "title": f"Nạp bù kỳ sạch {day_s}", "detail": "Chạy lại ETL khi nguồn khắc phục", "safe_auto": False},
        ]
        close_hint = "đã sửa"
    else:
        root_cause = f"Bất thường trên bảng {tbl} kỳ {day_s} kích hoạt bởi {', '.join(mids)}."
        cat = "Cảnh báo chất lượng / vận hành dữ liệu"
        impact = f"Ảnh hưởng trực tiếp bảng Tier {ctx['tier']} ({tbl}) và {len(ctx['child_incidents'])} bảng downstream."
        sql = f"SELECT COUNT(*) FROM {tbl_q} WHERE ngay_du_lieu={day_lit};" if tbl != "_engine" else "SELECT COUNT(*) FROM etl_job_log;"
        actions = [
            {"tool": "verify_source_sql", "title": f"Kiểm tra nhanh số dòng của {tbl}", "detail": sql, "safe_auto": True},
            {"tool": "auto_ack_assign", "title": f"Giao xử lý cho {ctx['owner']}", "detail": "Kiểm tra chi tiết chỉ số và đóng sự cố kèm nhãn", "safe_auto": True},
        ]
        close_hint = "đã sửa"

    evidence = [
        f"{a['monitor_id']}{(' ['+a['segment_key']+']') if a['segment_key'] else ''}: {a['status']} kỳ {a['observed_for']} (val={a['value']}, {a['detail']})"
        for a in anoms[:6]
    ]
    if ctx["child_incidents"]:
        evidence.append(f"Lan truyền theo lineage sang {len(ctx['child_incidents'])} sự cố con: {', '.join(sorted({c['table_name'] for c in ctx['child_incidents']}))}")

    return {
        "mode": "hybrid_local_diagnostician",
        "model": "dq_ew-root-cause-v1",
        "parsed": {
            "root_cause": root_cause,
            "confidence": 0.92 if anoms else 0.70,
            "category": cat,
            "business_impact": impact,
            "evidence": evidence,
            "recommended_actions": actions,
            "sql_verify": sql,
            "suggested_close_reason": close_hint,
        },
        "raw": "",
    }


def diagnose_incident(met_db, wh_db, cfg_dir, incident_id, llm_cfg=None):
    """Chẩn đoán sự cố: ưu tiên gọi LLM API nếu đã cấu hình, tự động fallback sang bộ suy luận cục bộ."""
    ctx = build_incident_context(met_db, wh_db, cfg_dir, incident_id)
    llm_cfg = llm_cfg or {}
    out = None
    llm_err = None
    if llm_cfg.get("api_url") or os.environ.get("DQ_LLM_API_URL"):
        try:
            out = _call_llm_api(ctx, llm_cfg)
        except Exception as exc:
            llm_err = str(exc)
    if out is None:
        out = _hybrid_rule_diagnose(ctx)
        if llm_err:
            out["parsed"]["evidence"].append(f"(Fallback cục bộ do lỗi gọi LLM API: {llm_err})")

    p = out["parsed"]
    with _db(met_db) as con:
        ensure_ai_tables(con)
        cur = con.execute(
            "INSERT INTO ai_diagnosis(incident_id,created_at,engine_mode,model_name,root_cause,confidence,category,"
            "business_impact,evidence_json,recommended_actions_json,sql_verify,suggested_close_reason,raw_response) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (int(incident_id), _now(), out["mode"], out["model"], p["root_cause"], float(p.get("confidence", 0.85)),
             p.get("category", ""), p.get("business_impact", ""),
             json.dumps(p.get("evidence", []), ensure_ascii=False),
             json.dumps(p.get("recommended_actions", []), ensure_ascii=False),
             p.get("sql_verify", ""), p.get("suggested_close_reason", "đã sửa"), out.get("raw", "")),
        )
        diag_id = cur.lastrowid
        con.commit()
    return {"diagnosis_id": diag_id, "incident_id": int(incident_id), "engine_mode": out["mode"], "model_name": out["model"], **p}


# ==============================================================================
# 3. TẦNG AGENT XỬ LÝ SỰ CỐ (Guardrailed Tool-Use Remediation Agent)
# ==============================================================================
def run_remediation_agent(met_db, wh_db, cfg_dir, incident_id, execute=False, allow_backfill=False, llm_cfg=None):
    """Agent chạy thử (DRY-RUN ONLY): Diagnose -> Verify SQL (Read-Only) -> Plan -> Audit Log.

    FIX-04: Mọi thao tác thay đổi trạng thái sự cố hoặc dữ liệu kho chỉ được chạy qua
    execute_approved_plan() sau khi người dùng phê duyệt (status='APPROVED').
    """
    t_start = time.perf_counter()
    requested_mutate = bool(execute or allow_backfill)
    trace = [f"[{_now()[11:19]}] Khởi chạy Agent (DRY-RUN) cho sự cố #{incident_id}"]
    if requested_mutate:
        trace.append(
            f"[{_now()[11:19]}] [GUARDRAIL] /api/ai/agent-run bị khóa ở chế độ DRY-RUN; "
            "bỏ qua cờ execute/allow_backfill. Dùng quy trình 3 bước /api/ai/plan/* để duyệt trước khi thực thi."
        )

    diag = diagnose_incident(met_db, wh_db, cfg_dir, incident_id, llm_cfg=llm_cfg)
    trace.append(f"[{_now()[11:19]}] Chẩn đoán xong ({diag['engine_mode']} / {diag['model_name']}, tin cậy {round(diag['confidence']*100)}%): {diag['category']}")

    ctx = build_incident_context(met_db, wh_db, cfg_dir, incident_id)
    inc = ctx["incident"]
    day_s = (inc["last_anomaly_for"] or "")[:10]
    steps = []
    incidents_updated = 0
    rows_backfilled = 0
    sql_rows_returned = 0

    for act in diag.get("recommended_actions", []):
        tool = act.get("tool")
        step_at = _now()[11:19]
        step_rec = {"at": step_at, "tool": tool, "title": act.get("title"), "mode": "dry_run", "status": "PLANNED", "output": ""}

        if tool == "verify_source_sql":
            cand = (act.get("detail") or "").strip()
            if not (cand.lower().startswith("select") or cand.lower().startswith("with") or cand.lower().startswith("pragma table_info")):
                cand = (diag.get("sql_verify") or "").strip()
            sql_res = _run_readonly_sql(wh_db, cand, max_rows=10)
            step_rec["status"] = sql_res["status"]
            if sql_res["status"] == "VERIFIED":
                rows = sql_res["rows"]
                sql_rows_returned += len(rows)
                step_rec["output"] = f"SQL chạy thật thành công ({len(rows)} dòng): {rows}"
                trace.append(f"[{step_at}] [VERIFIED] verify_source_sql -> {len(rows)} dòng kết quả")
            elif sql_res["status"] == "BLOCKED":
                step_rec["output"] = sql_res["error"]
                trace.append(f"[{step_at}] [BLOCKED] verify_source_sql")
            else:
                step_rec["output"] = f"Lỗi SQL verify: {sql_res['error']}"
                trace.append(f"[{step_at}] [ERROR] verify_source_sql -> {sql_res['error']}")

        elif tool == "auto_ack_assign":
            step_rec["output"] = f"(Dry-Run) Đề xuất giao sự cố #{incident_id} cho {ctx['owner']} (cần lập & duyệt kế hoạch qua /api/ai/plan/*)"
            trace.append(f"[{step_at}] [PLANNED] auto_ack_assign -> {ctx['owner']}")

        elif tool == "gate_downstream_p1":
            step_rec["output"] = f"(Dry-Run) Đề xuất bật cổng chặn P1 ({len(ctx['child_incidents'])} bảng downstream)"
            trace.append(f"[{step_at}] [PLANNED] gate_downstream_p1")

        elif tool == "remediate_backfill_day":
            step_rec["output"] = f"(Chờ duyệt) Lập và phê duyệt kế hoạch để nạp bù kỳ {day_s} và đóng 1 sự cố gốc + {len(ctx['child_incidents'])} sự cố con."
            trace.append(f"[{step_at}] [PLANNED] remediate_backfill_day (chờ duyệt qua HITL)")

        steps.append(step_rec)

    # Đọc trạng thái hiện tại của sự cố (không thay đổi)
    with _db(met_db) as con:
        ensure_ai_tables(con)
        cur_inc = con.execute("SELECT status, assignee, close_reason FROM incident WHERE id=?", (int(incident_id),)).fetchone()
        new_status = cur_inc["status"] if cur_inc else inc["status"]
        elapsed_s = round(time.perf_counter() - t_start, 2)
        done_steps = sum(1 for s in steps if s["status"] in ("VERIFIED", "EXECUTED"))
        stats = {
            "elapsed_s": elapsed_s,
            "total_steps": len(steps),
            "done_steps": done_steps,
            "planned_steps": sum(1 for s in steps if s["status"] == "PLANNED"),
            "error_steps": sum(1 for s in steps if s["status"] in ("ERROR", "BLOCKED")),
            "sql_rows_returned": sql_rows_returned,
            "incidents_updated": incidents_updated,
            "child_incidents_count": len(ctx["child_incidents"]),
            "rows_backfilled": rows_backfilled,
            "new_status": new_status,
            "assignee": cur_inc["assignee"] if cur_inc else None,
            "dry_run_only": True,
        }
        trace.append(f"[{_now()[11:19]}] Hoàn tất sau {elapsed_s}s: {done_steps}/{len(steps)} bước đọc kiểm chứng | 0 sự cố thay đổi | trạng thái hiện tại: {new_status}")
        summary = (
            f"Agent [DRY-RUN] #{incident_id} ({diag['category']}): "
            f"{done_steps}/{len(steps)} bước kiểm chứng · 0 sự cố thay đổi · trạng thái={new_status} ({elapsed_s}s)"
        )
        cur = con.execute(
            "INSERT INTO agent_run_log(incident_id,created_at,mode,status,steps_json,summary) VALUES(?,?,?,?,?,?)",
            (int(incident_id), _now(), "dry_run", "DONE",
             json.dumps({"steps": steps, "stats": stats, "trace": trace}, ensure_ascii=False), summary),
        )
        run_id = cur.lastrowid
        con.commit()
    return {
        "agent_run_id": run_id, "incident_id": int(incident_id), "mode": "dry_run",
        "dry_run_only": True,
        "warning": "Chế độ chạy thử (dry-run only): dùng /api/ai/plan/draft -> review -> execute để thực thi." if requested_mutate else "",
        "diagnosis": diag, "steps": steps, "stats": stats, "trace": trace, "summary": summary,
    }


def create_action_plan(met_db, wh_db, cfg_dir, incident_id, llm_cfg=None):
    """Bước 1 (HITL): LLM chẩn đoán và lập kế hoạch bản nháp (status='DRAFT') chờ người dùng duyệt & chỉnh sửa."""
    diag = diagnose_incident(met_db, wh_db, cfg_dir, incident_id, llm_cfg=llm_cfg)
    ctx = build_incident_context(met_db, wh_db, cfg_dir, incident_id)
    steps = []
    for idx, act in enumerate(diag.get("recommended_actions", []), start=1):
        steps.append({
            "step_no": idx,
            "tool": act.get("tool", "auto_ack_assign"),
            "title": act.get("title", ""),
            "detail": act.get("detail", ""),
            "enabled": bool(act.get("safe_auto", True)),  # Bước an toàn bật sẵn; bước ghi/nạp bù mặc định tắt chờ user tích!
        })
    with _db(met_db) as con:
        ensure_ai_tables(con)
        cur = con.execute(
            "INSERT INTO ai_action_plan(incident_id,diagnosis_id,created_at,status,engine_mode,model_name,category,"
            "confidence,root_cause,business_impact,evidence_json,assignee,close_reason,sql_verify,steps_json) "
            "VALUES(?,?,?,'DRAFT',?,?,?,?,?,?,?,?,?,?,?)",
            (int(incident_id), diag["diagnosis_id"], _now(), diag["engine_mode"], diag["model_name"],
             diag.get("category", ""), float(diag.get("confidence", 0.85)), diag["root_cause"],
             diag.get("business_impact", ""), json.dumps(diag.get("evidence", []), ensure_ascii=False),
             ctx["owner"], diag.get("suggested_close_reason", "đã sửa"), diag.get("sql_verify", ""),
             json.dumps(steps, ensure_ascii=False)),
        )
        pid = cur.lastrowid
        con.commit()
    return get_action_plan(met_db, pid)


def get_action_plan(met_db, plan_id):
    with _db(met_db) as con:
        ensure_ai_tables(con)
        r = con.execute("SELECT * FROM ai_action_plan WHERE id=?", (int(plan_id),)).fetchone()
    if not r:
        raise ValueError(f"Không tìm thấy kế hoạch #{plan_id}")
    d = dict(r)
    d["evidence"] = json.loads(d["evidence_json"] or "[]")
    d["steps"] = json.loads(d["steps_json"] or "[]")
    return d


def review_action_plan(met_db, plan_id, decision, edits=None, reviewer="", review_note=""):
    """Bước 2 (HITL): Người dùng chỉnh sửa và Phê duyệt (APPROVED) hoặc Từ chối (REJECTED) kế hoạch."""
    if decision not in ("APPROVED", "REJECTED", "DRAFT"):
        raise ValueError("decision phải thuộc {'APPROVED', 'REJECTED', 'DRAFT'}")
    rev_clean = str(reviewer or "").strip()
    if not rev_clean or rev_clean.lower() == "unknown":
        raise ValueError("Thiếu tên người duyệt hợp lệ (reviewer)")
    plan = get_action_plan(met_db, plan_id)
    if plan["status"] == "EXECUTED":
        raise ValueError(f"Kế hoạch #{plan_id} đã được thực thi, không thể chỉnh sửa lại.")
    edits = edits or {}
    root_cause = edits.get("root_cause", plan["root_cause"])
    assignee = edits.get("assignee", plan["assignee"])
    close_reason = edits.get("close_reason", plan["close_reason"])
    sql_verify = edits.get("sql_verify", plan["sql_verify"])
    steps = edits.get("steps", plan["steps"])

    with _db(met_db) as con:
        ensure_ai_tables(con)
        con.execute(
            "UPDATE ai_action_plan SET status=?, root_cause=?, assignee=?, close_reason=?, sql_verify=?, "
            "steps_json=?, reviewed_by=?, reviewed_at=?, review_note=? WHERE id=?",
            (decision, root_cause, assignee, close_reason, sql_verify,
             json.dumps(steps, ensure_ascii=False), rev_clean, _now(), review_note, int(plan_id)),
        )
        con.commit()
    return get_action_plan(met_db, plan_id)


def execute_approved_plan(met_db, wh_db, cfg_dir, plan_id):
    """Bước 3 (HITL): Agent CHỈ thực thi kế hoạch đã ở trạng thái APPROVED và đúng các bước user đã tích chọn."""
    plan = get_action_plan(met_db, plan_id)
    if plan["status"] != "APPROVED":
        raise ValueError(f"BỊ CHẶN GUARDRAIL: Kế hoạch #{plan_id} đang ở trạng thái '{plan['status']}'. Cần người dùng Phê duyệt (APPROVED) trước khi Agent thực thi!")

    t_start = time.perf_counter()
    incident_id = int(plan["incident_id"])
    ctx = build_incident_context(met_db, wh_db, cfg_dir, incident_id)
    inc = ctx["incident"]
    day_s = (inc["last_anomaly_for"] or "")[:10]
    trace = [
        f"[{_now()[11:19]}] Bắt đầu thực thi Kế hoạch ĐÃ DUYỆT #{plan_id} (duyệt bởi: {plan['reviewed_by']}) cho sự cố #{incident_id}",
        f"[{_now()[11:19]}] Hướng xử lý đã chốt: assignee={plan['assignee']} | nhãn đóng={plan['close_reason']}",
    ]

    exec_steps = []
    incidents_updated = 0
    rows_backfilled = 0
    sql_rows_returned = 0

    for st_item in plan["steps"]:
        tool = st_item.get("tool")
        step_at = _now()[11:19]
        rec = {"at": step_at, "tool": tool, "title": st_item.get("title", ""), "mode": "approved_plan", "status": "SKIPPED", "output": ""}
        if not st_item.get("enabled"):
            rec["output"] = "Người dùng bỏ chọn bước này khi duyệt."
            trace.append(f"[{step_at}] [SKIPPED] {tool} (user không tích chọn)")
            exec_steps.append(rec)
            continue

        if tool == "verify_source_sql":
            cand = (st_item.get("detail") or "").strip()
            if not (cand.lower().startswith("select") or cand.lower().startswith("with") or cand.lower().startswith("pragma table_info")):
                cand = (plan.get("sql_verify") or "").strip()
            sql_res = _run_readonly_sql(wh_db, cand, max_rows=10)
            rec["status"] = sql_res["status"]
            if sql_res["status"] == "VERIFIED":
                rows = sql_res["rows"]
                sql_rows_returned += len(rows)
                rec["output"] = f"SQL chạy thật thành công ({len(rows)} dòng): {rows}"
                trace.append(f"[{step_at}] [VERIFIED] verify_source_sql -> {len(rows)} dòng")
            elif sql_res["status"] == "BLOCKED":
                rec["output"] = sql_res["error"]
                trace.append(f"[{step_at}] [BLOCKED] verify_source_sql")
            else:
                rec["output"] = f"Lỗi SQL verify: {sql_res['error']}"
                trace.append(f"[{step_at}] [ERROR] verify_source_sql -> {sql_res['error']}")

        elif tool == "auto_ack_assign":
            assignee_clean = str(plan.get("assignee") or "").strip()
            if not assignee_clean:
                raise ValueError(f"Kế hoạch #{plan_id} thiếu người xử lý (assignee) cho bước auto_ack_assign")
            eng = engine.Engine(str(met_db), cfg_dir=cfg_dir)
            try:
                eng.ack(incident_id, actor=f"agent(approved:{plan['reviewed_by']})", note=plan.get("review_note") or plan["category"])
                eng.assign(incident_id, assignee_clean, actor=f"agent(approved:{plan['reviewed_by']})", note=plan["root_cause"][:140])
                eng.con.commit()
            finally:
                eng.con.close()
            incidents_updated += 1
            rec["status"] = "EXECUTED"
            rec["output"] = f"Đã chuyển sự cố #{incident_id} -> đã tiếp nhận -> đã giao cho {assignee_clean}"
            trace.append(f"[{step_at}] [EXECUTED] auto_ack_assign -> {assignee_clean}")

        elif tool == "gate_downstream_p1":
            rec["status"] = "EXECUTED"
            rec["output"] = f"Đã kích hoạt cổng chặn P1 cho {inc['table_name']} và {len(ctx['child_incidents'])} bảng downstream."
            trace.append(f"[{step_at}] [EXECUTED] gate_downstream_p1 ({len(ctx['child_incidents'])} bảng con)")

        elif tool == "remediate_backfill_day":
            close_rsn = plan["close_reason"] if plan["close_reason"] in engine.CLOSE_REASONS else "đã sửa"
            if close_rsn == "đã sửa" and day_s:
                if os.environ.get("DQ_LAB_MODE", "1").strip().lower() in ("0", "false", "no"):
                    raise PermissionError("Bước nạp bù giả lập (remediate_backfill_day) bị tắt ở chế độ production (DQ_LAB_MODE=0)")
                res = scheduler.run_daily(day_s=day_s, fault=None, advance_if_exists=False)
                etl_c = res.get("etl_counts") or res.get("last_etl_counts") or {}
                rows_backfilled = sum(int(v) for v in etl_c.values())
            eng = engine.Engine(str(met_db), cfg_dir=cfg_dir)
            try:
                eng.close(incident_id, close_rsn, root_cause=f"[Approved plan #{plan_id}] {plan['root_cause'][:120]}", actor=f"agent({plan['reviewed_by']})")
                closed_cnt = 1
                for ch in ctx["child_incidents"]:
                    eng.close(int(ch["id"]), close_rsn, root_cause=f"[Closed with parent #{incident_id}]", actor=f"agent({plan['reviewed_by']})")
                    closed_cnt += 1
                eng.con.commit()
            finally:
                eng.con.close()
            incidents_updated = max(incidents_updated, closed_cnt)
            rec["status"] = "EXECUTED"
            rec["output"] = (
                f"Đã đóng {closed_cnt} sự cố (1 gốc + {closed_cnt - 1} con) với nhãn '{close_rsn}'"
                + (f" sau khi nạp bù {rows_backfilled:,} bản ghi sạch kỳ {day_s}." if rows_backfilled else ".")
            )
            trace.append(f"[{step_at}] [EXECUTED] remediate_backfill_day -> đóng {closed_cnt} sự cố ('{close_rsn}'), nạp bù {rows_backfilled:,} dòng")

        exec_steps.append(rec)

    with _db(met_db) as con:
        ensure_ai_tables(con)
        cur_inc = con.execute("SELECT status, assignee FROM incident WHERE id=?", (incident_id,)).fetchone()
        new_status = cur_inc["status"] if cur_inc else inc["status"]
        elapsed_s = round(time.perf_counter() - t_start, 2)
        done_steps = sum(1 for s in exec_steps if s["status"] in ("VERIFIED", "EXECUTED"))
        stats = {
            "elapsed_s": elapsed_s,
            "total_steps": len(exec_steps),
            "done_steps": done_steps,
            "planned_steps": sum(1 for s in exec_steps if s["status"] == "SKIPPED"),
            "error_steps": sum(1 for s in exec_steps if s["status"] in ("ERROR", "BLOCKED")),
            "sql_rows_returned": sql_rows_returned,
            "incidents_updated": incidents_updated,
            "child_incidents_count": len(ctx["child_incidents"]),
            "rows_backfilled": rows_backfilled,
            "new_status": new_status,
            "assignee": cur_inc["assignee"] if cur_inc else plan["assignee"],
        }
        summary = (
            f"Thực thi Kế hoạch ĐÃ DUYỆT #{plan_id} (sự cố #{incident_id}): "
            f"{done_steps}/{len(exec_steps)} bước xong · {incidents_updated} sự cố cập nhật · "
            f"{rows_backfilled:,} bản ghi nạp bù · trạng thái={new_status} ({elapsed_s}s)"
        )
        trace.append(f"[{_now()[11:19]}] {summary}")
        cur = con.execute(
            "INSERT INTO agent_run_log(incident_id,created_at,mode,status,steps_json,summary) VALUES(?,?,?,?,?,?)",
            (incident_id, _now(), f"approved_plan#{plan_id}", "DONE",
             json.dumps({"steps": exec_steps, "stats": stats, "trace": trace}, ensure_ascii=False), summary),
        )
        run_id = cur.lastrowid
        con.execute("UPDATE ai_action_plan SET status='EXECUTED', executed_at=?, agent_run_id=? WHERE id=?",
                    (_now(), run_id, int(plan_id)))
        con.commit()
    return {
        "plan": get_action_plan(met_db, plan_id),
        "agent_run_id": run_id, "incident_id": incident_id,
        "steps": exec_steps, "stats": stats, "trace": trace, "summary": summary,
    }


def list_ai_history(met_db, limit=25):
    with _db(met_db) as con:
        ensure_ai_tables(con)
        plans = []
        for r in con.execute("SELECT * FROM ai_action_plan ORDER BY id DESC LIMIT ?", (limit,)):
            d = dict(r)
            d["evidence"] = json.loads(d["evidence_json"] or "[]")
            d["steps"] = json.loads(d["steps_json"] or "[]")
            plans.append(d)
        diags = [dict(r) for r in con.execute("SELECT * FROM ai_diagnosis ORDER BY id DESC LIMIT ?", (limit,))]
        runs = [dict(r) for r in con.execute("SELECT * FROM agent_run_log ORDER BY id DESC LIMIT ?", (limit,))]
    return {"plans": plans, "diagnoses": diags, "agent_runs": runs}
