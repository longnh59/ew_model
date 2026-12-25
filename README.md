# ew_model — Engine Cảnh Báo Sớm Chất Lượng Dữ Liệu (DQ Early Warning)

PoC hoàn chỉnh cho **Engine cảnh báo sớm chất lượng dữ liệu** kèm **phòng lab cục bộ 6 tầng lineage**, **CSDL cấu hình (`config.db`)**, **Web UI quản trị cấu hình & vận hành**, và **lập lịch tự động trên Windows Task Scheduler**.

## Cấu trúc thư mục

- [`dq_ew/`](dq_ew/): Lõi engine cảnh báo sớm (thuần Python ≥ 3.11, không cần cài thư viện ngoài cho pha 1):
  - `detect.py`: 9 phương pháp phát hiện (`MAD`, `HOLT_WINTERS`, `STL`, `CUSUM`, `PSI`, `ETA`, `DAYS_LEFT`, `RULE`, `STATE_DIFF`)
  - `ml_layer.py`: Lớp học máy tầng 2 (`AlertClassifier` có khóa bảo vệ P1, `MultivariateDetector` Tier 1, `CrossSeriesForecaster`, `MLEtaPredictor`)
  - `rules_validator.py`: Trình kiểm tra Bộ quy tắc tích hợp dữ liệu (`RULE-03`..`RULE-69`, Checklist `CHK-01`..`CHK-35`, nhóm trường đồng bộ `RULE-48`..`RULE-52`)
  - `catalog.py`: Lớp tích hợp chung Catalog (CRUD monitor, tự gợi ý monitor theo Tier, hàng đợi tính lại)
  - `dashboard.py`: Sinh giao diện phân tích HTML độc lập (`dashboard.html` — Hình 6 & Hình 7)
  - `engine.py`, `run.py`, `simulate.py`, `collect_s2.py`, `test_doc.py` (T1–T12), `test_extensions.py` (T13–T21)
- [`live_lab/`](live_lab/): Môi trường thử nghiệm thực tế trên máy cục bộ:
  - `warehouse_etl.py`: Dựng kho dữ liệu SQLite 6 tầng lineage (`dm_*` → `src` → `raw` → `stg` → `core_*` → `fct` → `rpt`/`ml`/`sandbox`) với >600k bản ghi thật
  - `collect_local.py`: Thu metric SQL push-down theo chu kỳ `K-01`..`K-05`
  - `scheduler.py` & `register_windows_tasks.ps1`: Chạy thực tế & đăng ký lịch hằng ngày/hằng giờ trên Windows Task Scheduler
  - `config_store.py` & `web_app.py`: CSDL cấu hình `config.db` (kèm `cfg_audit_log`) & Web UI tại `http://127.0.0.1:8765`
- [`datamind_deploy/`](datamind_deploy/): Bộ triển khai production cho hạ tầng **Datamind DEV (K8s v1.35, PostgreSQL HA, OpenMetadata, Airflow, Kafka, Envoy Gateway)**:
  - `pg_store.py`: DDL PostgreSQL (`config` + `metrics`) và tool migrate từ `config.db`
  - `openmetadata_adapter.py`: Đồng bộ bảng, owner, Tier, PII untagged (`MET-27`) và lineage từ OpenMetadata
  - `notifiers.py`: Webhook Chat (P1/P2), SMTP Email (P3), Kafka (`dq.alerts.out`) và cổng chặn P1 downstream
  - `airflow_dags/`: 3 DAG chuẩn (`K-01/K-02`, `K-03`, `K-04`)
  - `Dockerfile` & `k8s/`: Manifest K8s đầy đủ (Secret, Deployment, Service + Envoy `HTTPRoute`, `NetworkPolicy`)

## Chạy nhanh

### 0. Giao diện vận hành chính thức — OpenMetadata-First Operator Workspace (SP-18.1, `http://127.0.0.1:8765/`)
```powershell
# Windows (PowerShell hoặc nhấp đúp start_operator_demo.bat):
.\start_operator_demo.ps1
# Hoặc chỉ định cổng khác nếu 8765 đang bận:
.\start_operator_demo.ps1 -Port 8767
# Mở trình duyệt: http://127.0.0.1:8765/ (Health check: http://127.0.0.1:8765/health)
# Dừng ứng dụng: nhấn Ctrl+C. Chi tiết xem docs/SPM05_LOCAL_DEMO_GUIDE.md và docs/LIVE_LAB_VS_WORKSPACE_MATRIX.md
```

### 1. Chạy bộ kiểm thử lõi (21 test: T1–T21)
```bash
cd dq_ew
python -m unittest test_doc test_extensions -v
```

### 2. [Legacy Research / Regression Only] Phòng lab `live_lab` cục bộ
> **Lưu ý:** UI `live_lab` đã ngừng phát triển và chỉ giữ lại cho nghiên cứu thuật toán & regression test (`live_lab.test_*`). Giao diện vận hành chính thức duy nhất là **Operator Workspace** ở Mục 0 (`http://127.0.0.1:8765`). Nếu cần mở lab cũ để đối chiếu:
```bash
cd live_lab
python scheduler.py --mode backfill --days 60
python web_app.py --port 8767
# Mở trình duyệt: http://127.0.0.1:8767
```

### 3. Đăng ký lịch chạy tự động trên Windows (K-01/K-02, K-03, K-04)
```powershell
powershell -ExecutionPolicy Bypass -File live_lab\register_windows_tasks.ps1
```
