# SP-11 — Hướng Dẫn Cài Đặt Máy Chủ Linux (Docker Compose & Systemd — Agent 6)

> **Thư mục triển khai:** `deploy/` (`docker/`, `systemd/`, `scripts/`, `config/`, `monitoring/`, `backup/`, `migrations/`)  
> **An toàn mặc định:** Toàn bộ script trong `deploy/scripts/*.sh` chạy mặc định ở chế độ **`--dry-run`** (không mở kết nối mạng thật, không thay đổi máy chủ).

---

## 1. Cấu trúc bộ cài đặt `deploy/`

```text
deploy/
  docker/
    Dockerfile                  # Python 3.12-slim, user non-root ewops, TZ=Asia/Ho_Chi_Minh, HEALTHCHECK
    docker-compose.yml          # PostgreSQL 16 + ew-web + ew-scheduler + ew-outbox-worker
  systemd/
    ew-web.service              # Hardened systemd unit (NoNewPrivileges, ProtectSystem=strict)
    ew-scheduler.service
    ew-outbox-worker.service
  scripts/
    preflight.sh                # Kiểm tra 10 hạng mục máy chủ (CPU, RAM, Disk, TZ, Port, Deps, Perms, DNS, TLS, PG)
    install.sh                  # Cài đặt theo --mode=docker hoặc --mode=systemd
    start.sh / stop.sh / status.sh
    upgrade.sh / rollback.sh
    backup.sh / restore.sh
  config/
    .env.example                # Mẫu biến môi trường (0 secret thật)
  monitoring/
    prometheus-scrape.yml       # Thu thập /metrics
    healthcheck.sh              # Kiểm tra /healthz và /readyz
  backup/
    backup-policy.conf          # RPO 60 phút, RTO 30 phút, lưu giữ 30 ngày, kiểm tra SHA-256
  migrations/
    001_sp06_up.sql .. 004_sp11_down.sql
```

## 2. Yêu cầu tài nguyên tối thiểu (Khuyến nghị tham chiếu — cần hiệu chỉnh khi Pilot)

| Quy mô giám sát | vCPU | RAM | Disk (Data + Backup) | PostgreSQL 16 |
|---|---:|---:|---:|---|
| Pilot (~100 bảng) | 4 vCPU | 8 GB | 50 GB SSD | 2 vCPU / 4 GB RAM |
| Mở rộng (~1.000 bảng) | 8 vCPU | 16 GB | 200 GB SSD | 4 vCPU / 16 GB RAM |
| Toàn doanh nghiệp (~10.000 bảng) | 16 vCPU | 32 GB | 500 GB+ SSD | Cụm HA 8 vCPU / 32 GB RAM |

> *Ghi chú:* Múi giờ bắt buộc **`Asia/Ho_Chi_Minh`**, cổng mặc định web **`8766`** (bind `127.0.0.1` sau reverse proxy HTTPS/TLS).

## 3. Quy trình cài đặt từng bước trên Linux DEV/UAT

```bash
# Bước 1: Sao chép mẫu biến môi trường và điền giá trị từ Secret Manager (KHÔNG commit .env!)
cp deploy/config/.env.example deploy/config/.env
chmod 600 deploy/config/.env

# Bước 2: Chạy kiểm tra Preflight (thử --dry-run trước, sau đó --live)
bash deploy/scripts/preflight.sh --dry-run --env-file=deploy/config/.env
bash deploy/scripts/preflight.sh --live --env-file=deploy/config/.env

# Bước 3: Kiểm tra OpenMetadata Preflight
python3 datamind_deploy/sp11_om_preflight.py --om-base-url "$OM_BASE_URL" --live-probe --allow-external

# Bước 4A: Cài đặt bằng Docker Compose
bash deploy/scripts/install.sh --mode=docker --dry-run --env-file=deploy/config/.env
bash deploy/scripts/install.sh --mode=docker --apply --env-file=deploy/config/.env

# Bước 4B (thay thế): Cài đặt bằng Linux systemd
sudo bash deploy/scripts/install.sh --mode=systemd --dry-run --env-file=/etc/ew_model/ew.env
sudo bash deploy/scripts/install.sh --mode=systemd --apply --env-file=/etc/ew_model/ew.env

# Bước 5: Kiểm tra trạng thái & sức khỏe dịch vụ
bash deploy/scripts/status.sh --mode=docker --live --env-file=deploy/config/.env
```

> Xem thêm danh mục thông tin hạ tầng chủ dự án cần cung cấp trước khi cài đặt tại `docs/SP11_DEV_INFRA_CHECKLIST.md`.
