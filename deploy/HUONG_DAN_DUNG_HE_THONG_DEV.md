# Hướng dẫn dựng và vận hành toàn trình hệ thống DEV

Tài liệu này tổng hợp đầy đủ quy trình dựng từ đầu (Ubuntu 24.04 LTS) đến vận hành trên giao diện cho hệ thống DEV tích hợp gồm:

1. **OpenMetadata `2.1.2`** (kèm PostgreSQL, Elasticsearch, Airflow Ingestion).
2. **DataMind Portal (`DGNAmetadata`)** (Next.js + `gov-postgres`).
3. **EW Model (`ew_model`)** (PostgreSQL 16 + `web` + `scheduler` + `outbox-worker` + Nginx TLS `om-tls`).
4. **Bộ dữ liệu Demo đa lưu trữ** (PostgreSQL 16, MySQL 8.4, ClickHouse 24.8, RustFS S3 tương thích MinIO, SQLite).
5. **Đăng nhập OpenMetadata-First** (Email + Mật khẩu, không lưu mật khẩu trong EW) và hướng dẫn đồng bộ, tạo Monitor trên UI.

> **Lưu ý bảo mật:** Tài liệu không chứa mật khẩu thật, JWT token thật hay IP public cố định. Hãy thay các placeholder `<SERVER_IP>`, `<DAN_OM_BOT_TOKEN_VAO_DAY>` bằng giá trị thực tế trên máy chủ của bạn. Không commit `.env`, `.env.demo`, `.demo_accounts.txt` hoặc thư mục `certs/` lên Git.

---

## Tổng quan kiến trúc & Bản đồ cổng dịch vụ

### Sơ đồ kiến trúc

```mermaid
flowchart LR
    User["Trình duyệt máy cá nhân<br/>(qua SSH Tunnel)"]

    subgraph Proxy["Nginx TLS Gateway (om-tls)"]
        P8443[":8443 HTTPS"]
        P3443[":3443 HTTPS"]
        P8743[":8743 HTTPS"]
    end

    subgraph OM["OpenMetadata 2.1.2 (openmetadata_app_net)"]
        OM_SRV["openmetadata_server :8585"]
        OM_PG["openmetadata_postgresql :5432"]
        OM_ES["openmetadata_elasticsearch :9200"]
        OM_AF["openmetadata_ingestion<br/>(Airflow 3 :8080)"]
    end

    subgraph DGNA["DataMind Portal (dgna_internal)"]
        DGNA_WEB["dgnametadata-web-1 :3000"]
        DGNA_PG["dgnametadata-gov-postgres-1 :5432"]
    end

    subgraph EW["EW Model (ew-dev_default)"]
        EW_WEB["ew-dev-web-1 :8766"]
        EW_SCH["ew-dev-scheduler-1"]
        EW_OUT["ew-dev-outbox-1"]
        EW_PG["ew-dev-postgres-1 :5432"]
    end

    subgraph Demo["5 Nguồn dữ liệu Demo (chỉ bind 127.0.0.1)"]
        D_PG["demo_bank_pg<br/>PostgreSQL 16 (:5435)"]
        D_MY["demo_ecom_mysql<br/>MySQL 8.4 (:3307)"]
        D_CH["demo_telemetry_ch<br/>ClickHouse 24.8 (:8123/:9009)"]
        D_S3["demo_datalake_minio<br/>RustFS S3 (:9002/:9003)"]
        D_SQ["demo_finance_lake.db<br/>SQLite (:ro)"]
    end

    User --> P8443 --> OM_SRV
    User --> P3443 --> DGNA_WEB
    User --> P8743 --> EW_WEB
    User -.->|SSH -L 8080| OM_AF
    User -.->|SSH -L 9003| D_S3

    OM_SRV --> OM_PG
    OM_SRV --> OM_ES
    OM_SRV --> OM_AF

    DGNA_WEB --> DGNA_PG
    DGNA_WEB --> OM_SRV

    EW_WEB --> EW_PG
    EW_WEB -->|OM_BASE_URL=https://om-tls:8443/api/v1| P8443
    EW_SCH --> EW_PG
    EW_OUT --> EW_PG

    EW_WEB --> D_PG
    EW_WEB --> D_MY
    EW_WEB --> D_CH
    EW_WEB --> D_SQ
    OM_AF --> D_PG
    OM_AF --> D_MY
    OM_AF --> D_CH
    OM_AF --> D_S3
```

### Yêu cầu máy chủ tối thiểu

| Thành phần | Tối thiểu | Khuyến nghị (chạy đủ stack + 4 DB demo) |
|---|---|---|
| Hệ điều hành | Ubuntu 24.04 LTS (x86_64) | Ubuntu 24.04.2 LTS |
| CPU | 8 vCPU | 10 vCPU trở lên |
| RAM | 16 GiB (+ 8 GiB swap) | 32 GiB |
| Ổ đĩa | 100 GiB SSD | 200 GiB SSD |

### Bản đồ mạng Docker & Cổng dịch vụ

| Mạng Docker | Vai trò |
|---|---|
| `openmetadata_app_net` | Mạng chung do OpenMetadata tạo; kết nối OM, Airflow, DGNAmetadata, `om-tls` và 4 DB nguồn demo. |
| `dgna_internal` | Mạng nội bộ giữa `dgnametadata-web-1` và `dgnametadata-gov-postgres-1`. |
| `ew-dev_default` | Mạng nội bộ của EW Model (`postgres`, `web`, `scheduler`, `outbox`, `om-tls`) và 4 DB nguồn demo. |

| Dịch vụ / Container | Cổng nội bộ Docker | Cổng host / Proxy | Ghi chú |
|---|---|---|---|
| `openmetadata_server` | `8585` | `om-tls` `:8443` (HTTPS) | REST API: `https://om-tls:8443/api/v1` |
| `openmetadata_ingestion` (Airflow 3) | `8080` | `8080` (khuyến nghị qua SSH Tunnel) | UI & API Airflow Ingestion |
| `openmetadata_postgresql` | `5432` | nội bộ | CSDL metadata của OpenMetadata |
| `openmetadata_elasticsearch` | `9200` / `9300` | nội bộ | Tìm kiếm metadata (yêu cầu `vm.max_map_count`) |
| `dgnametadata-web-1` | `3000` | `127.0.0.1:3000` / `om-tls` `:3443` | DataMind Portal |
| `dgnametadata-gov-postgres-1` | `5432` | nội bộ (`dgna_internal`) | CSDL lớp quản trị `gov` |
| `ew-dev-web-1` | `8766` | `127.0.0.1:8766` / `om-tls` `:8743` | EW Model Operator Workspace |
| `ew-dev-scheduler-1` / `ew-dev-outbox-1` | — | — | Worker chạy nền (`scheduler`, `outbox-worker`) |
| `ew-dev-postgres-1` | `5432` | nội bộ (`ew-dev_default`) | Volume `ew-dev_data` |
| `demo_bank_pg` (PostgreSQL 16) | `5432` | `127.0.0.1:5435` | `bank_dwh` (`raw`, `stg`, `core`, `mart`) |
| `demo_ecom_mysql` (MySQL 8.4) | `3306` | `127.0.0.1:3307` | `ecom_oltp`, `ecom_mart` |
| `demo_telemetry_ch` (ClickHouse 24.8) | `8123` / `9000` | `127.0.0.1:8123` / `127.0.0.1:9009` | `analytics_olap` |
| `demo_datalake_minio` (RustFS S3) | `9000` / `9001` | `127.0.0.1:9002` (API) / `127.0.0.1:9003` (UI) | Network alias `demo-datalake-minio` |
| SQLite demo | mount `:ro` | `/opt/ew_model/demo_sqlite/demo_finance_lake.db` | Mount vào EW tại `/var/lib/ew_model/demo_sqlite/` |

---

## Phần 1 — Chuẩn bị máy chủ Ubuntu 24.04 LTS

### 1.1 Cài đặt Docker Engine, Docker Compose plugin và công cụ cơ bản

Chạy với quyền `root`:

```bash
apt-get update
apt-get install -y ca-certificates curl git jq openssl ufw gnupg lsb-release

# Cài Docker Engine & Compose plugin chính thức
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
  https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  > /etc/apt/sources.list.d/docker.list

apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
docker --version
docker compose version
```

### 1.2 Cấu hình kernel cho Elasticsearch

OpenMetadata sử dụng Elasticsearch, cần `vm.max_map_count >= 262144`:

```bash
sysctl -w vm.max_map_count=262144
echo "vm.max_map_count=262144" > /etc/sysctl.d/99-openmetadata.conf
sysctl --system | grep vm.max_map_count
```

### 1.3 Tạo user vận hành `ewops`, thư mục dự án và UFW

```bash
# Tạo user ewops (không cần sudo khi chạy docker)
id -u ewops >/dev/null 2>&1 || adduser --disabled-password --gecos "" ewops
usermod -aG docker ewops

# Tạo các thư mục triển khai và cấp quyền cho ewops
mkdir -p /opt/openmetadata /opt/dgnametadata /opt/dgnametadata-deploy /opt/ew_model
chown -R ewops:ewops /opt/openmetadata /opt/dgnametadata /opt/dgnametadata-deploy /opt/ew_model

# Bật UFW cơ bản (chỉ mở SSH và 3 cổng HTTPS proxy nếu cần truy cập trực tiếp từ IP tin cậy)
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw enable
ufw status
```

> **Cảnh báo Docker iptables:** Docker tự thêm luật `iptables` vượt qua `ufw` đối với mọi cổng publish dạng `0.0.0.0:<port>`. Với các cổng nhạy cảm (`5432`, `9200`, `8080`, `8585`), hãy chặn ở **Firewall/Security Group của nhà cung cấp cloud** hoặc bind về `127.0.0.1` và truy cập hoàn toàn qua **SSH Tunnel** (Phần 7).

### 1.4 Cấu hình SSH key GitHub & Clone 2 repository

Chuyển sang user `ewops`:

```bash
su - ewops

# Kiểm tra kết nối SSH tới GitHub (nếu chưa có key thì sinh bằng ssh-keygen -t ed25519)
if [ ! -f ~/.ssh/id_ed25519 ]; then
  ssh-keygen -t ed25519 -C "ew-platform-dev-01" -N "" -f ~/.ssh/id_ed25519
  echo "=== Them public key nay vao GitHub (Settings -> SSH keys) ==="
  cat ~/.ssh/id_ed25519.pub
fi

ssh -T git@github.com
```

> Khi SSH lần đầu hỏi `Are you sure you want to continue connecting (yes/no/[fingerprint])?`, gõ chính xác `yes` (không có khoảng trắng thừa) rồi nhấn Enter.

Clone 2 repository vào `/opt`:

```bash
# 1. DataMind Portal (DGNAmetadata)
git clone git@github.com:kienntt/DGNAmetadata.git /opt/dgnametadata
git -C /opt/dgnametadata log -1 --oneline

# 2. EW Model (nhánh DEV đa lưu trữ + đăng nhập tài khoản OpenMetadata)
git clone --branch feat/dev-multi-storage-demo --single-branch \
  git@github.com:longnh59/ew_model.git /opt/ew_model
git -C /opt/ew_model log -1 --oneline
```

---

## Phần 2 — Dựng OpenMetadata `2.1.2`

### 2.1 Khởi chạy OpenMetadata stack (PostgreSQL + Elasticsearch + Airflow)

Chạy dưới user `ewops`:

```bash
cd /opt/openmetadata

# Tải file docker-compose PostgreSQL chính thức của OpenMetadata 2.1.2
curl -fsSLO https://github.com/open-metadata/OpenMetadata/releases/download/2.1.2-release/docker-compose-postgres.yml

# (Khuyến nghị) Kiểm tra xem đã có mạng openmetadata_app_net chưa để tránh đụng dải subnet
docker network ls | grep openmetadata || true

# Khởi chạy stack (nếu muốn đặt tên project khớp mặc định: openmetadata)
docker compose -p openmetadata -f docker-compose-postgres.yml up -d
```

> **Lưu ý nếu dùng bản compose cũ hơn (ví dụ `2.1.1`) hoặc gặp lỗi `Pool overlaps`:** xem mục khắc phục sự cố ở [Phần 9.3](#93-khắc-phục-các-lỗi-thực-tế-đã-gặp).

### 2.2 Xác minh OpenMetadata & Airflow Ingestion

Đợi 1–3 phút cho migration và Airflow khởi động xong:

```bash
docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"

# 1. Kiểm tra OpenMetadata Server
curl -fsS http://127.0.0.1:8585/api/v1/system/version; echo ""

# 2. Kiểm tra Airflow 3 Ingestion API
curl -fsS http://127.0.0.1:8080/api/v2/monitor/health | jq .
```

Kết quả mong đợi:
- `openmetadata_server`, `openmetadata_postgresql`, `openmetadata_elasticsearch`, `openmetadata_ingestion` đều `Up` (`healthy`).
- `system/version` trả JSON có `"version":"2.1.2"`.
- Airflow health trả `metadatabase`, `scheduler`, `dag_processor` đều `"healthy"`.

### 2.3 Đổi mật khẩu Admin & Lấy `OM_BOT_TOKEN`

1. Mở giao diện OpenMetadata (qua SSH Tunnel `-L 8585:127.0.0.1:8585` hoặc tạm qua Proxy sau khi dựng Phần 4):
   - Đăng nhập mặc định: `admin@open-metadata.org` / `admin`.
   - **Đổi mật khẩu Admin ngay lập tức** (Avatar -> Profile -> Change Password).
2. Vào **Settings → Bots → `ingestion-bot`** (hoặc tạo 1 bot read-only riêng cho EW).
3. Bấm **Copy JWT Token** và giữ lại để dán vào `<DAN_OM_BOT_TOKEN_VAO_DAY>` ở Phần 4.

---

## Phần 3 — Dựng DataMind Portal (`DGNAmetadata`)

Để giữ thư mục Git `/opt/dgnametadata` luôn sạch, đặt toàn bộ file cấu hình triển khai tại `/opt/dgnametadata-deploy`.

Chạy dưới user `ewops`:

```bash
cd /opt/dgnametadata-deploy

# 1. Tạo file .env (quyền 600)
umask 077
cat > .env <<EOF
GOV_POSTGRES_USER=dgna_gov
GOV_POSTGRES_PASSWORD=$(openssl rand -hex 24)
GOV_POSTGRES_DB=dgna_gov
SESSION_SECRET=$(openssl rand -base64 32 | tr '+/' '-_' | tr -d '=')
GOV_CRON_SECRET=$(openssl rand -base64 32 | tr '+/' '-_' | tr -d '=')
OM_BASE_URL=http://openmetadata_server:8585/api/v1
OM_ACCOUNT_TOKENS_URL=https://<SERVER_IP>:8443/users/profile/tokens
TRUSTED_PROXY_HOPS=1
EOF
chmod 600 .env

# 2. Tạo docker-compose.yml nối thẳng vào mạng openmetadata_app_net có sẵn
cat > docker-compose.yml <<'EOF'
name: dgnametadata

services:
  gov-postgres:
    image: postgres:16-alpine
    restart: unless-stopped
    environment:
      POSTGRES_USER: ${GOV_POSTGRES_USER}
      POSTGRES_PASSWORD: ${GOV_POSTGRES_PASSWORD}
      POSTGRES_DB: ${GOV_POSTGRES_DB}
    volumes:
      - gov_db_data:/var/lib/postgresql/data
    networks:
      - dgna_internal
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${GOV_POSTGRES_USER} -d ${GOV_POSTGRES_DB}"]
      interval: 5s
      retries: 20

  web:
    image: dgnametadata:local
    build:
      context: /opt/dgnametadata
      dockerfile: Dockerfile
    restart: unless-stopped
    depends_on:
      gov-postgres:
        condition: service_healthy
    environment:
      OM_BASE_URL: ${OM_BASE_URL}
      OM_ACCOUNT_TOKENS_URL: ${OM_ACCOUNT_TOKENS_URL}
      SESSION_SECRET: ${SESSION_SECRET}
      GOV_DATABASE_URL: postgres://${GOV_POSTGRES_USER}:${GOV_POSTGRES_PASSWORD}@gov-postgres:5432/${GOV_POSTGRES_DB}
      GOV_CRON_SECRET: ${GOV_CRON_SECRET}
      TRUSTED_PROXY_HOPS: ${TRUSTED_PROXY_HOPS}
    ports:
      - "127.0.0.1:3000:3000"
    networks:
      - dgna_internal
      - openmetadata_app_net

volumes:
  gov_db_data:

networks:
  dgna_internal:
  openmetadata_app_net:
    external: true
EOF

# 3. Build image (lần đầu ~2–4 phút)
docker compose build

# 4. Bật gov-postgres và chạy migration lớp gov
docker compose up -d gov-postgres
docker compose run --rm web node ops/gov/migrate.mjs

# 5. Khởi chạy DGNAmetadata web
docker compose up -d web
```

### Kiểm tra `DGNAmetadata`

```bash
docker compose -f /opt/dgnametadata-deploy/docker-compose.yml ps
curl -fsS http://127.0.0.1:3000/api/bff/health; echo ""
```

Kết quả mong đợi:

```json
{"ok":true,"mock":false,"om":{"configured":true,"reachable":true}}
```

---

## Phần 4 — Dựng EW Model + HTTPS Reverse Proxy (`om-tls`)

EW Model chạy ở chế độ production-like (`EW_PRODUCTION_MODE=true`, `EW_STORAGE_BACKEND=postgresql`) nên bắt buộc `OM_BASE_URL` phải dùng **HTTPS**. Ta dùng container `nginx:1.27-alpine` (`om-tls`) để terminate TLS cho cả 3 dịch vụ mà không cần `sudo` hay sửa file Git gốc.

### 4.1 Sinh chứng chỉ TLS tự ký nội bộ

Thay `<SERVER_IP>` bằng IP máy chủ (nếu chỉ truy cập qua SSH Tunnel thì vẫn giữ `DNS:om-tls,DNS:localhost,IP:127.0.0.1`):

```bash
mkdir -p /opt/ew_model/certs
openssl req -x509 -newkey rsa:2048 -sha256 -days 365 -nodes \
  -keyout /opt/ew_model/certs/dev-key.pem \
  -out /opt/ew_model/certs/dev-cert.pem \
  -subj "/CN=om-tls" \
  -addext "subjectAltName=DNS:om-tls,DNS:localhost,IP:127.0.0.1,IP:<SERVER_IP>"

chmod 644 /opt/ew_model/certs/dev-cert.pem
chmod 600 /opt/ew_model/certs/dev-key.pem
```

### 4.2 Tạo `nginx-dev.conf` và `compose.override.yml`

```bash
cd /opt/ew_model/deploy/docker

# 1. Cấu hình HTTPS Reverse Proxy cho cả 3 dịch vụ:
#    - :8443 -> OpenMetadata 2.1.2 (nội bộ https://om-tls:8443/api/v1 cho EW)
#    - :3443 -> DGNAmetadata Portal
#    - :8743 -> EW Model Operator Workspace
cat > nginx-dev.conf <<'EOF'
server_tokens off;
client_max_body_size 16m;

# 1) OpenMetadata HTTPS (dùng cho EW OM_BASE_URL & truy cập trình duyệt)
server {
    listen 8443 ssl;
    ssl_certificate     /etc/nginx/certs/dev-cert.pem;
    ssl_certificate_key /etc/nginx/certs/dev-key.pem;
    resolver 127.0.0.11 ipv6=off valid=10s;
    location / {
        set $upstream_om http://openmetadata_server:8585;
        proxy_pass $upstream_om;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
    }
}

# 2) DGNAmetadata Portal HTTPS
server {
    listen 3443 ssl;
    ssl_certificate     /etc/nginx/certs/dev-cert.pem;
    ssl_certificate_key /etc/nginx/certs/dev-key.pem;
    resolver 127.0.0.11 ipv6=off valid=10s;
    location / {
        set $upstream_dgna http://dgnametadata-web-1:3000;
        proxy_pass $upstream_dgna;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
    }
}

# 3) EW Model Operator Workspace HTTPS
server {
    listen 8743 ssl;
    ssl_certificate     /etc/nginx/certs/dev-cert.pem;
    ssl_certificate_key /etc/nginx/certs/dev-key.pem;
    resolver 127.0.0.11 ipv6=off valid=10s;
    location / {
        set $upstream_ew http://web:8766;
        proxy_pass $upstream_ew;
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_read_timeout 300s;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
    }
}
EOF

# 2. Compose override gắn SSL_CERT_FILE + service om-tls (không sửa file git gốc)
cat > compose.override.yml <<'EOF'
x-tls: &tls
  environment:
    SSL_CERT_FILE: /etc/ew/certs/dev-cert.pem
  volumes:
    - /opt/ew_model/certs/dev-cert.pem:/etc/ew/certs/dev-cert.pem:ro

services:
  om-tls:
    image: nginx:1.27-alpine
    restart: unless-stopped
    volumes:
      - ./nginx-dev.conf:/etc/nginx/conf.d/default.conf:ro
      - /opt/ew_model/certs/dev-cert.pem:/etc/nginx/certs/dev-cert.pem:ro
      - /opt/ew_model/certs/dev-key.pem:/etc/nginx/certs/dev-key.pem:ro
    ports:
      - "8443:8443"
      - "3443:3443"
      - "8743:8743"
    networks:
      - default
      - openmetadata_app_net
    healthcheck:
      test: ["CMD-SHELL", "wget -qO- --no-check-certificate https://127.0.0.1:8443/api/v1/system/version >/dev/null 2>&1 || exit 1"]
      interval: 5s
      retries: 12

  web:
    <<: *tls
    depends_on:
      om-tls:
        condition: service_healthy

  scheduler:
    <<: *tls

  outbox:
    <<: *tls

networks:
  openmetadata_app_net:
    external: true
EOF
```

### 4.3 Tạo `.env` và khởi chạy EW Model

Thay `<DAN_OM_BOT_TOKEN_VAO_DAY>` bằng JWT Token lấy ở Phần 2.3 (hoặc dùng `read -r -s` để không lưu token vào bash history):

```bash
cd /opt/ew_model/deploy/docker
read -r -s -p "Dan OM_BOT_TOKEN roi bam Enter: " OM_TOKEN_INPUT; echo ""

umask 077
cat > .env <<EOF
EW_WEB_PORT=8766
EW_PG_PASSWORD=$(openssl rand -hex 24)
OM_BASE_URL=https://om-tls:8443/api/v1
OM_BOT_TOKEN=${OM_TOKEN_INPUT}
DQ_OIDC_ISSUER=https://oidc-dev.local
DQ_OIDC_AUDIENCE=ew-model-dev
DQ_OIDC_HS256_SECRET=$(openssl rand -hex 32)
DQ_PII_SALT=$(openssl rand -hex 32)
EW_AI_VAULT_MASTER_KEY=$(openssl rand -hex 32)
DQ_AI_GATEWAY_URL=
DQ_AI_GATEWAY_ALLOWED_HOSTS=
DQ_AI_GATEWAY_TOKEN=
EOF
unset OM_TOKEN_INPUT
chmod 600 .env

# Build và khởi chạy stack EW Model + om-tls
export EW_GIT_SHA="$(git rev-parse HEAD)" EW_GIT_BRANCH="$(git rev-parse --abbrev-ref HEAD)"
docker compose -f compose.dev.yml -f compose.override.yml up -d --build
```

#### Kiểm tra và đổi khóa chủ

`EW_AI_VAULT_MASTER_KEY` mã hóa mật khẩu CSDL và khóa AI. Mất khóa này thì phải nhập lại toàn bộ, nên cần sao lưu khóa tách khỏi bản sao lưu CSDL.

Kiểm tra khóa đang dùng có đọc được mọi mục đã lưu không:

```bash
docker compose -f compose.dev.yml -f compose.override.yml run --rm --no-deps web python datamind_deploy/sp22_rotate_vault_key.py
```

Đổi khóa theo thứ tự sau. Một mục không giải mã được thì lệnh dừng và không ghi gì.

1. Dừng ba tiến trình web, scheduler và outbox. Giữ PostgreSQL chạy.
2. Đặt khóa mới vào biến `EW_AI_VAULT_NEW_MASTER_KEY` và lưu một bản sao.
3. Chạy lệnh trên với `-e EW_AI_VAULT_NEW_MASTER_KEY` đặt ngay trước chữ `web` và `--rotate` đặt ở cuối.
4. Khi lệnh báo thành công, thay giá trị `EW_AI_VAULT_MASTER_KEY` trong `.env` bằng khóa mới rồi khởi động lại ba tiến trình.

### 4.4 Kiểm tra trạng thái EW Model

```bash
docker compose -f /opt/ew_model/deploy/docker/compose.dev.yml \
  -f /opt/ew_model/deploy/docker/compose.override.yml ps

curl -fsS http://127.0.0.1:8766/readyz | jq '{ready, reasons, storage: .health.components.storage_backend, om_connected: .health.components.om_rest_catalog_connected, om_synced_at: .health.components.om_last_synced_at}'
```

Kiểm tra nhanh cả 3 cổng HTTPS proxy từ máy chủ:

```bash
curl -k -s -o /dev/null -w "OM   8443: HTTP %{http_code}\n" https://127.0.0.1:8443/
curl -k -s -o /dev/null -w "DGNA 3443: HTTP %{http_code}\n" https://127.0.0.1:3443/
curl -k -s -o /dev/null -w "EW   8743: HTTP %{http_code}\n" https://127.0.0.1:8743/healthz
```

Kết quả mong đợi: `OM 8443: HTTP 200`, `DGNA 3443: HTTP 307`, `EW 8743: HTTP 200`, `/readyz` trả `ready: true` và `om_connected: true`.

---

## Phần 5 — Dựng 4 nguồn dữ liệu Demo đa lưu trữ + SQLite & Nạp 90 ngày dữ liệu

Gói `deploy/demo_multi_storage/` cung cấp **5 hệ lưu trữ thật** (tất cả cổng host chỉ bind `127.0.0.1`), dữ liệu mùa vụ **90 ngày**, **20 kịch bản lỗi DQ thật** ở 7 ngày gần nhất, **lineage 5 tầng xuyên lưu trữ**, **4 Domain** (`Banking`, `Ecommerce`, `Digital`, `Finance`), nhãn `PII.Sensitive` / `Tier.*`, và 2 ca kiểm thử governance (`missing_owner` và `inactive_owner`).

> **Ghi chú kiến trúc:** Các driver MySQL, ClickHouse, DuckDB chỉ nạp qua overlay DEV `Dockerfile.ew-multidb` (`ew-model-dev-multidb:local`), **không** làm phình image production `deploy/docker/Dockerfile`.

### 5.1 Bảng 5 nguồn dữ liệu Demo

| Hệ lưu trữ | Service / Host nội bộ | Cổng host (`127.0.0.1`) | Database / Bucket | User chỉ đọc | Biến env mật khẩu |
|---|---|---|---|---|---|
| **PostgreSQL 16** | `demo_bank_pg` | `5435` | `bank_dwh` (`raw`, `stg`, `core`, `mart`) | `dwh_ro` | `DEMO_PG_RO_PASS` |
| **MySQL 8.4** | `demo_ecom_mysql` | `3307` | `ecom_oltp`, `ecom_mart` | `ecom_ro` | `DEMO_MYSQL_RO_PASS` |
| **ClickHouse 24.8** | `demo_telemetry_ch` | `8123` (HTTP), `9009` | `analytics_olap` | `ch_ro` | `DEMO_CH_RO_PASS` |
| **RustFS (S3 tương thích MinIO)** | `demo-datalake-minio` (alias) | `9002` (API), `9003` (UI) | `datalake-raw`, `curated`, `reports` | `DEMO_MINIO_USER` | `DEMO_MINIO_PASS` |
| **SQLite** | file mount `:ro` | `/opt/ew_model/demo_sqlite/demo_finance_lake.db` | `main` (4 bảng) | read-only | — |

### 5.2 Chạy tự động 6 bước bằng 1 lệnh

Chạy dưới user `ewops`:

```bash
cd /opt/ew_model
git fetch origin feat/dev-multi-storage-demo
git checkout feat/dev-multi-storage-demo
bash deploy/demo_multi_storage/run_demo_setup.sh
```

Script `run_demo_setup.sh` thực hiện tuần tự 6 bước (idempotent — chạy lại an toàn):

1. Sinh `deploy/demo_multi_storage/.env.demo` (`chmod 600`) nếu chưa có và tạo thư mục `/opt/ew_model/demo_sqlite`.
2. Khởi chạy 4 container lưu trữ (`demo_bank_pg`, `demo_ecom_mysql`, `demo_telemetry_ch`, `demo_datalake_minio`) và đợi healthy.
3. Build `ew-demo-seeder:local` và nạp **90 ngày** dữ liệu + tạo user chỉ đọc `dwh_ro`, `ecom_ro`, `ch_ro` *(hỗ trợ `SKIP_SEED=1` để bỏ qua bước seed, hoặc `DEMO_DAYS=30` để đổi số ngày)*.
4. Đẩy metadata, 4 Domains, Teams, Tags (`PII.Sensitive`, `Tier.*`), Lineage 5 tầng và đăng ký Ingestion Pipelines vào OpenMetadata `2.1.2`.
5. Build lại image base `ew-model-dev:local` và overlay `ew-model-dev-multidb:local`, khởi động lại `web`, `scheduler`, `outbox` kèm `compose.ew-multidb.yml`.
6. Chạy `sync_to_ew.py`: đồng bộ OM -> EW, đăng ký & test live 4 kết nối chỉ đọc, tạo **10 starter monitors** và chạy đo lần đầu.

### 5.3 Sơ đồ Lineage 5 tầng xuyên lưu trữ

```text
MinIO datalake-raw ──► PG raw.raw_payment_txn ──► stg.stg_payment_enriched ──► core.fct_daily_payment
    ──► mart.rpt_executive_revenue_daily ──► mart.rpt_sbv_regulatory_summary ──► MinIO datalake-reports

MySQL ecom_oltp.{orders,payments,shipments} ──► ecom_mart.rpt_daily_gmv
    ──► PG mart.rpt_finance_gl_reconciliation ──► mart.rpt_executive_revenue_daily

ClickHouse analytics_olap.{raw_app_events,raw_api_gateway_logs,raw_sms_otp_delivery}
    ──► rpt_digital_conversion ──► PG mart.rpt_executive_revenue_daily
```

### 5.4 Tóm tắt 20 kịch bản lỗi DQ thật được cấy ở 7 ngày gần nhất

| Hệ lưu trữ | Mã DQ | Bảng / Đối tượng | Lỗi thực tế được cấy |
|---|---|---|---|
| **PostgreSQL** | `DQ-01` | `raw.raw_loan_repayment` | Trễ freshness 6 giờ so với SLA 05:00 ở D0 (**cố tình thiếu owner**). |
| **PostgreSQL** | `DQ-02` | `raw.raw_payment_txn` | Sụt 45% số dòng ngày D0, lan truyền xuống `stg`/`core`/`mart`. |
| **PostgreSQL** | `DQ-03` | `raw.raw_customer_kyc` | Tỷ lệ NULL `national_id` & `phone` tăng từ ~0.3% lên ~18.5% ở D0. |
| **PostgreSQL** | `DQ-04` | `raw.raw_payment_txn` | Trùng lặp ~12% `txn_id` do retry ETL ở D0. |
| **PostgreSQL** | `DQ-05` | `raw.raw_payment_txn` | `amount < 0` và `currency='XXX'`; `raw_customer_kyc` có `national_id` sai 12 số. |
| **PostgreSQL** | `DQ-06` | `raw.raw_payment_txn` | Lỗi nhất quán `fee_amt > amount` ở D0. |
| **PostgreSQL** | `DQ-07` | `raw.raw_payment_txn` | Mã tỉnh orphan `province_code='99'` không có trong `raw_dim_province`. |
| **PostgreSQL** | `DQ-08` | `raw.raw_payment_txn` | PSI drift phân phối `amount` & `channel` trong 3 ngày gần nhất. |
| **PostgreSQL** | `DQ-11` | `mart.rpt_finance_gl_reconciliation` | Silent Failure: khớp số dòng nhưng lệch tổng tiền nguồn vs GL. |
| **PostgreSQL** | `DQ-14` | `raw.raw_payment_txn` | Mất trắng phân đoạn `province_code='HN'` ngày D0. |
| **PostgreSQL** | `DQ-15` | `raw.raw_customer_kyc` | Gradual drift NULL `email`: 0.5% -> 5.0% liên tục 7 ngày (CUSUM). |
| **MySQL** | `DQ-04` | `ecom_oltp.orders` | Trùng ~10% `order_id`, `shipping_fee < 0`, thiếu kênh `APP_IOS` ngày D0. |
| **MySQL** | `DQ-03` | `ecom_oltp.customers` | Tỷ lệ NULL `customer_email` tăng lên ~16% ở D0. |
| **MySQL** | `DQ-06` | `ecom_oltp.shipments` | Lỗi logic `delivered_at < shipped_at` ở D-1 và D0. |
| **MySQL** | `DQ-11` | `ecom_mart.rpt_daily_gmv` | Lệch tổng GMV vs `paid_amount` ngày D0. |
| **ClickHouse** | `DQ-02` | `analytics_olap.raw_app_events` | Sụt ~60% sự kiện iOS ở D0 & drift NULL `user_id` trong 7 ngày. |
| **ClickHouse** | `DQ-08` | `analytics_olap.raw_api_gateway_logs` | Spike lỗi 5xx & dịch chuyển `latency_ms` (**cố tình gán owner inactive**). |
| **ClickHouse** | `DQ-05` | `analytics_olap.raw_sms_otp_delivery` | `otp_delivery_ms < 0` & trễ freshness 4h ở D0. |
| **RustFS S3** | `DQ-03` | `datalake-raw/banking` | Thiếu phân vùng `dt=D0` và chứa dòng CSV lỗi định dạng ở D-1. |
| **SQLite** | `DQ-11` | `nostro_recon_daily` | Lệch đối soát Nostro & outlier tỷ giá USD/VND (`treasury_fx_rates`) ở D0. |

---

## Phần 6 — Reset sạch dữ liệu EW & Tạo tài khoản đăng nhập theo vai trò

### 6.1 Cơ chế đăng nhập OpenMetadata-First

- Giao diện EW Model mặc định đăng nhập bằng **Email + Mật khẩu** (có mục thu gọn dùng **OIDC token** dự phòng).
- EW gọi trực tiếp OpenMetadata `POST /api/v1/users/login` (mã hóa base64 mật khẩu theo chuẩn OM) — **không lưu mật khẩu trong database EW**.
- Cơ chế bảo vệ: khóa tạm sau **5 lần sai / 5 phút**, tự động đồng bộ thông tin người dùng mới nếu chưa có trong EW, từ chối fail-closed nếu tài khoản `inactive` hoặc không có quyền, cấp phiên **HS256 JWT 8 giờ** (`POST /api/v2/auth/login`) và thu hồi `jti` khi đăng xuất (`POST /api/v2/auth/logout`).

### 6.2 Chạy script reset riêng EW & tạo sẵn 6 tài khoản vai trò

Script `reset_ew_and_provision_accounts.sh` **CHỈ xóa volume `ew-dev_data` của EW Model** (không chạm tới OpenMetadata, DGNAmetadata hay 4 DB nguồn demo):

```bash
cd /opt/ew_model
bash deploy/demo_multi_storage/reset_ew_and_provision_accounts.sh
```

Khi được hỏi, nhập mật khẩu hiện tại của `admin@open-metadata.org` (không hiển thị ra màn hình). *(Có thể truyền trước `DEMO_USER_PASSWORD` nếu muốn tự chọn mật khẩu; nếu bỏ trống script sẽ sinh ngẫu nhiên và lưu vào `.demo_accounts.txt` quyền `600`).*

### 6.3 Danh sách 7 tài khoản dùng chung (OM / DGNAmetadata / EW Model)

| Email đăng nhập | Vai trò OM | Vai trò EW | Team | Domain phụ trách | Mật khẩu |
|---|---|---|---|---|---|
| `admin@open-metadata.org` | Admin | Administrator | — | `*` (Toàn bộ) | Mật khẩu admin OM bạn đã đặt |
| `de.bank@datamind.local` | `DataEngineer` | Data Engineer | `team_banking_ops` | `Banking` | Xem `.demo_accounts.txt` |
| `de.ecom@datamind.local` | `DataEngineer` | Data Engineer | `team_ecom_data` | `Ecommerce` | Xem `.demo_accounts.txt` |
| `ops.digital@datamind.local` | `DataPlatformOps` | Data Platform Ops | `team_digital_platform` | `Digital` | Xem `.demo_accounts.txt` |
| `steward.fin@datamind.local` | `DataSteward` | Data Steward | `team_finance_risk` | `Finance`, `Banking` | Xem `.demo_accounts.txt` |
| `owner.exec@datamind.local` | `DataOwner` | Data Owner | `team_finance_risk` | `Banking`, `Ecommerce`, `Digital`, `Finance` | Xem `.demo_accounts.txt` |
| `manager.biz@datamind.local` | `DataConsumer` | Manager (Read-only) | `team_finance_risk` | `Banking`, `Ecommerce`, `Digital`, `Finance` | Xem `.demo_accounts.txt` |

Xem lại mật khẩu đã sinh trên máy chủ:

```bash
cat /opt/ew_model/deploy/demo_multi_storage/.demo_accounts.txt
```

---

## Phần 7 — Truy cập từ máy cá nhân qua SSH Tunnel

Mở **1 cửa sổ terminal / PowerShell** trên máy cá nhân và giữ nguyên phiên SSH:

```bash
ssh -N \
  -L 8443:127.0.0.1:8443 \
  -L 3443:127.0.0.1:3443 \
  -L 8743:127.0.0.1:8743 \
  -L 8080:127.0.0.1:8080 \
  -L 9003:127.0.0.1:9003 \
  ewops@<SERVER_IP>
```

*(Nếu dùng user khác hoặc SSH key riêng, thêm `-i <duong_dan_key>`).*

Sau khi tunnel chạy, mở trực tiếp các URL sau trên trình duyệt máy cá nhân:

| Dịch vụ | URL truy cập trên máy cá nhân | Ghi chú |
|---|---|---|
| **EW Model Operator Workspace** | `https://127.0.0.1:8743` | Bỏ qua cảnh báo self-signed cert 1 lần (*Advanced -> Proceed*). |
| **DataMind Portal (`DGNAmetadata`)** | `https://127.0.0.1:3443` | Bỏ qua cảnh báo self-signed cert 1 lần. |
| **OpenMetadata `2.1.2`** | `https://127.0.0.1:8443` | Bỏ qua cảnh báo self-signed cert 1 lần. |
| **Airflow 3 Ingestion UI** | `http://127.0.0.1:8080` | Kiểm tra trạng thái DAG metadata ingestion. |
| **RustFS S3 Console** | `http://127.0.0.1:9003` | Đăng nhập bằng `DEMO_MINIO_USER` / `DEMO_MINIO_PASS` trong `.env.demo`. |

---

## Phần 8 — Hướng dẫn toàn trình thao tác trên giao diện EW Model

> Kịch bản dưới đây giả định bạn vừa reset sạch EW (Phần 6) và muốn tự thực hiện toàn bộ quy trình **từ trắng đến khi có đủ kết nối, bảng, monitor và sự cố**.

### Bước 1 — Đăng nhập

1. Mở `https://127.0.0.1:8743`.
2. Đăng nhập bằng tài khoản `admin@open-metadata.org` (để cấu hình nguồn & đồng bộ toàn bộ) hoặc `steward.fin@datamind.local` / `de.bank@datamind.local` (để trải nghiệm phân quyền theo vai trò và Domain).

### Bước 2 — Đồng bộ danh mục & tổ chức từ OpenMetadata

1. Vào mục **Quản trị / Cấu hình -> OpenMetadata Sync** (hoặc nút đồng bộ OpenMetadata trên màn hình Nguồn dữ liệu / Quản trị).
2. Bấm **Đồng bộ từ OpenMetadata** (`POST /api/v2/openmetadata/sync`).
3. Xác nhận hệ thống kéo về đủ Domains (`Banking`, `Ecommerce`, `Digital`, `Finance`), Teams, Users, Roles, bảng và Lineage từ OM `2.1.2`.

### Bước 3 — Khai báo & Kiểm tra 4 kết nối DB chỉ đọc

Vào **Nguồn dữ liệu -> Thêm kết nối chỉ đọc**. **Phải làm bước này trước khi nhập bảng từ OpenMetadata.**

Nhập chính xác từng nguồn theo bảng sau (dùng **tên biến môi trường mật khẩu**, tuyệt đối không nhập mật khẩu thô):

| Trường | PostgreSQL | MySQL | ClickHouse | SQLite |
|---|---|---|---|---|
| `conn_id` | `demo_bank_pg` | `demo_ecom_mysql` | `demo_telemetry_ch` | `demo_finance_sqlite` |
| **Tên hiển thị** | `Demo Bank DWH (PostgreSQL 16)` | `Demo Ecommerce OLTP (MySQL 8.4)` | `Demo Telemetry OLAP (ClickHouse 24.8)` | `Demo Finance Lake (SQLite Read-Only)` |
| **Hệ CSDL (`db_type`)** | `postgresql` | `mysql_singlestore` | `clickhouse` | `sqlite` |
| **Host** | `demo_bank_pg` | `demo_ecom_mysql` | `demo_telemetry_ch` | — |
| **Port** | `5432` | `3306` | `8123` | — |
| **Database** | `bank_dwh` | `ecom_oltp` | `analytics_olap` | — |
| **Schema mặc định** | `raw` | `ecom_oltp` | `analytics_olap` | `main` |
| **File Path** | — | — | — | `/var/lib/ew_model/demo_sqlite/demo_finance_lake.db` |
| **Username** | `dwh_ro` | `ecom_ro` | `ch_ro` | — |
| **Biến env mật khẩu** | `DEMO_PG_RO_PASS` | `DEMO_MYSQL_RO_PASS` | `DEMO_CH_RO_PASS` | — |
| **Chế độ** | `Read-only = true` | `Read-only = true` | `Read-only = true` | `Read-only = true` |

Với mỗi kết nối sau khi bấm **Lưu**, bấm **Test Connection** để xác nhận kết quả live thật trả **`VERIFIED_REMOTE`** (`Truy vấn chỉ đọc thật (SELECT 1) ... thành công.`).

### Bước 4 — Nhập bảng từ OpenMetadata (**Chọn từ OpenMetadata**)

Giao diện có cơ chế an toàn **2 bước** (SP-17), do đó nút **"Xác nhận nhập"** **sẽ bị khóa** cho đến khi bạn làm đúng thứ tự sau:

1. Ở khung **Chọn từ OpenMetadata**, chọn **Kết nối EW đích** (dropdown phía trên bảng, ví dụ `demo_bank_pg`).
   - *Nếu chưa có kết nối nào (`Kết nối đã khai báo (0)`), nút **"Xem trước thay đổi & xung đột"** sẽ luôn bị khóa.*
2. Bấm **Tải danh sách từ OM**.
3. **Chỉ tick các bảng nghiệp vụ** (`raw.*`, `stg.*`, `core.*`, `mart.*`, `ecom_oltp.*`, `ecom_mart.*`, `analytics_olap.*`).
   - *Không tick các bảng hệ thống `information_schema.*` do Airflow metadata ingestion kéo về.*
   - Mẹo: gõ `raw_`, `core.`, `mart.` vào ô tìm kiếm để lọc nhanh.
4. Bấm **"Xem trước thay đổi & xung đột"**.
5. Khi bản xem trước hiển thị **không có xung đột chặn** (`has_blocking_conflicts = false`), nút **"Xác nhận nhập"** sẽ tự bật sáng -> bấm **"Xác nhận nhập"** để hoàn tất ánh xạ bảng sang EW.

Lặp lại tương tự cho `demo_ecom_mysql` và `demo_telemetry_ch`.

### Bước 5 — Tạo & Chạy Monitor DQ

#### Cách A — Tạo nhanh toàn bộ 10 starter monitors bằng script (khuyến nghị khi test lại nhanh)

```bash
cd /opt/ew_model/deploy/demo_multi_storage
set -a; source .env.demo; source /opt/ew_model/deploy/docker/.env; set +a
docker compose --env-file .env.demo --profile tools run --rm \
  -e EW_API_URL="http://web:8766" \
  -e DQ_OIDC_ISSUER="${DQ_OIDC_ISSUER}" \
  -e DQ_OIDC_AUDIENCE="${DQ_OIDC_AUDIENCE}" \
  -e DQ_OIDC_HS256_SECRET="${DQ_OIDC_HS256_SECRET}" \
  demo_seeder python /app/sync_to_ew.py
```

#### Cách B — Tạo thủ công trên giao diện EW (**Monitors -> Tạo Monitor**)

Danh sách 10 monitor mẫu chuẩn (khớp `deploy/demo_multi_storage/catalog_spec.py`) phủ đủ 4 hệ lưu trữ có thể truy vấn trực tiếp:

| Monitor ID | Mã cảnh báo | Kết nối (`conn_id`) | Bảng (`schema.table`) | Cột | Metric | Ngưỡng / `rule_spec` | Tier |
|---|---|---|---|---|---|---|---|
| `MON-DEMO-PG-VOL` | `DQ02-T01` | `demo_bank_pg` | `raw.raw_payment_txn` | `txn_id` | `rows_inserted` | Baseline tự động | 1 |
| `MON-DEMO-PG-NULL` | `DQ03-T01` | `demo_bank_pg` | `raw.raw_customer_kyc` | `national_id` | `null_rate` | `max_allowed = 0.05` | 1 |
| `MON-DEMO-PG-DUP` | `DQ04-T01` | `demo_bank_pg` | `raw.raw_payment_txn` | `txn_id` | `duplicate_count` | `max_allowed = 0.01` | 1 |
| `MON-DEMO-PG-SEG` | `DQ14-T01` | `demo_bank_pg` | `raw.raw_payment_txn` | `province_code` | `segment_row_count` | `{"segment_col": "province_code"}` | 1 |
| `MON-DEMO-PG-VAL` | `DQ05-T01` | `demo_bank_pg` | `raw.raw_payment_txn` | `amount` | `rule_fail_rate` | `{"rule_type": "range", "min_value": 0}`, `max_allowed = 0.001` | 1 |
| `MON-DEMO-MY-DUP` | `DQ04-T01` | `demo_ecom_mysql` | `ecom_oltp.orders` | `order_id` | `duplicate_count` | `max_allowed = 0.01` | 1 |
| `MON-DEMO-MY-NULL` | `DQ03-T01` | `demo_ecom_mysql` | `ecom_oltp.customers` | `customer_email` | `null_rate` | `max_allowed = 0.05` | 2 |
| `MON-DEMO-CH-NULL` | `DQ03-T01` | `demo_telemetry_ch` | `analytics_olap.raw_app_events` | `user_id` | `null_rate` | `max_allowed = 0.02` | 1 |
| `MON-DEMO-CH-VAL` | `DQ05-T01` | `demo_telemetry_ch` | `analytics_olap.raw_sms_otp_delivery` | `otp_delivery_ms` | `rule_fail_rate` | `{"rule_type": "range", "min_value": 0}`, `max_allowed = 0.0` | 1 |
| `MON-DEMO-SQ-RECON` | `DQ11-T01` | `demo_finance_sqlite` | `main.nostro_recon_daily` | `source_amount` | `source_total` | `{"target_table": "gl_daily_settlement", "source_amount_col": "source_amount", "target_amount_col": "settled_amount"}` | 1 |

Sau khi tạo xong mỗi monitor, bấm **Chạy kiểm tra** với `observed_for` = ngày hôm nay (giờ Việt Nam, GMT+7).

### Bước 6 — Trải nghiệm vòng đời xử lý sự cố

1. **Sự cố (Incidents):** Kiểm tra các cảnh báo mới phát sinh (volume drop, NULL spike, duplicate, negative amount, segment drop, lỗi đối soát).
2. **Lineage & Tác động:** Mở chi tiết sự cố để xem ảnh hưởng ngược/xuôi tới bảng đích `mart.rpt_executive_revenue_daily` và `mart.rpt_sbv_regulatory_summary`.
3. **Chẩn đoán AI:** Vào **Cài đặt AI cá nhân** để cấu hình kết nối LLM riêng của bạn (nếu muốn dùng AI thật; khi chưa cấu hình, hệ thống không gọi mạng ngoài).
4. **Phương án xử lý & Phê duyệt:** Bấm **Đề xuất cách sửa** để AI lập phương án, đọc lại rồi bấm **Đồng ý và gửi duyệt**. Người khác duyệt, người có quyền thực thi bấm chạy. Đo lại đạt thì đóng sự cố.
5. **Sửa dữ liệu thật:** Quản trị viên khai báo job trước tại **Quản trị > Job sửa dữ liệu**. Job cần một tài khoản ghi riêng, khác tài khoản chỉ đọc của kết nối. Trên PostgreSQL, tài khoản này cần `SELECT, INSERT, DELETE` trên bảng cần sửa, `SELECT` trên bảng nguồn và `CREATE` trên schema chứa bảng sao lưu. Chi tiết: [SP-25](../docs/SP25_SUA_DU_LIEU_VA_TRAI_NGHIEM.md).

---

## Phần 9 — Vận hành hằng ngày, Cập nhật code & Khắc phục sự cố

### 9.1 Cập nhật EW Model lên code mới (giữ nguyên dữ liệu)

```bash
cd /opt/ew_model
git fetch origin feat/dev-multi-storage-demo
git pull --ff-only origin feat/dev-multi-storage-demo

cd /opt/ew_model/deploy/docker
export EW_GIT_SHA="$(git rev-parse HEAD)" EW_GIT_BRANCH="$(git rev-parse --abbrev-ref HEAD)"
docker compose --env-file .env -f compose.dev.yml -f compose.override.yml build web
docker build -t ew-model-dev-multidb:local \
  -f /opt/ew_model/deploy/demo_multi_storage/Dockerfile.ew-multidb \
  /opt/ew_model/deploy/demo_multi_storage

docker compose \
  --env-file .env \
  --env-file /opt/ew_model/deploy/demo_multi_storage/.env.demo \
  -f compose.dev.yml \
  -f compose.override.yml \
  -f /opt/ew_model/deploy/demo_multi_storage/compose.ew-multidb.yml \
  up -d --force-recreate web scheduler outbox
```

### 9.2 Kiểm tra sức khỏe toàn hệ thống (1 lần chạy)

```bash
echo "===== CONTAINERS ====="
docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"

echo "===== HEALTH CHECKS ====="
curl -fsS http://127.0.0.1:8585/api/v1/system/version; echo ""
curl -fsS http://127.0.0.1:3000/api/bff/health; echo ""
curl -fsS http://127.0.0.1:8766/readyz | jq '{ready, reasons, om_connected: .health.components.om_rest_catalog_connected, db_connections: .health.components.db_connections_count}'
curl -fsS http://127.0.0.1:8080/api/v2/monitor/health | jq '{metadatabase: .metadatabase.status, scheduler: .scheduler.status, dag_processor: .dag_processor.status}'
```

### 9.3 Khắc phục các lỗi thực tế đã gặp

| # | Triệu chứng / Lỗi | Nguyên nhân | Cách khắc phục |
|---|---|---|---|
| 1 | Nút **"Xem trước thay đổi & xung đột"** hoặc **"Xác nhận nhập"** bị khóa (disabled). | (a) Chưa tạo kết nối DB đích (`Kết nối đã khai báo (0)`), nên dropdown kết nối đích trống. (b) Chưa bấm **"Xem trước..."** hoặc còn xung đột chặn. | Tạo kết nối chỉ đọc & bấm `Test Connection` -> chọn kết nối đích ở khung OM -> tick bảng nghiệp vụ -> bấm **"Xem trước thay đổi & xung đột"** -> nút **"Xác nhận nhập"** sẽ bật sáng. |
| 2 | OpenMetadata báo `Failed to trigger pipeline [...] Airflow answered the trigger with HTTP 500`. | Container `openmetadata_ingestion` đang dừng hoặc pipeline được tạo lúc Airflow chưa sẵn sàng. | Kiểm tra `docker ps \| grep ingestion` và `http://127.0.0.1:8080/api/v2/monitor/health`; khởi động lại nếu cần (`docker restart openmetadata_ingestion`), đợi `scheduler` & `dag_processor` healthy, sau đó vào OM bấm **Deploy / Re-deploy** pipeline trước khi bấm **Run**. |
| 3 | `openmetadata_postgresql` unhealthy với lỗi `global/pg_filenode.map: Permission denied`. | Sai quyền sở hữu thư mục/volume PGDATA (thường do từng thao tác trộn `root` và user DB). | Dừng OM PostgreSQL, sửa lại owner thư mục dữ liệu PGDATA về đúng UID/GID `postgres` bên trong container (thường `999:999` hoặc kiểm tra image), sau đó start lại PostgreSQL -> đợi healthy -> start lại `openmetadata_server` & `openmetadata_ingestion`. |
| 4 | `Pool overlaps with other one on this address space` khi chạy `docker compose up` cho OpenMetadata. | Dải subnet mặc định trong `docker-compose-postgres.yml` trùng với mạng Docker đang tồn tại trên máy. | Kiểm tra `docker network inspect $(docker network ls -q) --format '{{.Name}} -> {{range .IPAM.Config}}{{.Subnet}} {{end}}'` và đổi/bỏ khai báo subnet trùng trong file compose OM (hoặc tái sử dụng project/network OM đang chạy). |
| 5 | ClickHouse báo `Setting readonly is readonly` khi EW `Test Connection`. | Tài khoản `ch_ro` bị đặt cứng `SETTINGS readonly = 2` nên xung đột với tùy chọn session `readonly=1` của `clickhouse-connect`. | Cấp quyền chỉ đọc bằng RBAC `GRANT SELECT ON analytics_olap.* TO ch_ro` (không set `readonly = 2`). Bản `seed_all_sources.py` hiện tại đã áp dụng cách này. |
| 6 | `botocore` báo lỗi endpoint không hợp lệ với MinIO/RustFS. | Tên service có dấu gạch dưới (`demo_datalake_minio`) bị `botocore` từ chối. | Luôn dùng alias có dấu gạch nối `http://demo-datalake-minio:9000` (đã cấu hình sẵn trong `deploy/demo_multi_storage/docker-compose.yml`). |
| 7 | EW báo `Permission denied` khi mở file SQLite demo. | Thư mục `/opt/ew_model/demo_sqlite` hoặc file `.db` thiếu quyền đọc cho user chạy container EW. | Chạy `chmod 755 /opt/ew_model/demo_sqlite` và để seeder đặt `0644` cho `demo_finance_lake.db` (đã tự động hóa trong `seed_all_sources.py`). |

### 9.4 Reset / Dọn dẹp từng phần

**Chỉ reset sạch dữ liệu EW Model** (giữ nguyên OpenMetadata, DGNAmetadata và 4 DB demo):

```bash
cd /opt/ew_model
bash deploy/demo_multi_storage/reset_ew_and_provision_accounts.sh
```

**Dọn sạch 4 container lưu trữ demo & dữ liệu SQLite demo:**

```bash
cd /opt/ew_model/deploy/demo_multi_storage
docker compose --env-file .env.demo down -v
rm -rf /opt/ew_model/demo_sqlite
```

*(Lưu ý: thao tác này xóa vĩnh viễn dữ liệu demo đã seed; chạy lại `bash deploy/demo_multi_storage/run_demo_setup.sh` để dựng lại từ đầu.)*

---

## Phần 10 — Nghiệm thu SP-24

- Nâng bản có sao lưu và kiểm khôi phục: `deploy/demo_multi_storage/sp24_upgrade.sh`, xem [quyết định phát hành](../docs/SP24_RELEASE_DECISION.md).
- Chạy nghiệm thu: `deploy/demo_multi_storage/sp24.sh`, xem mục 4 của [báo cáo kiểm thử](../docs/SP24_KIEM_THU_TICH_HOP_DEV.md).
