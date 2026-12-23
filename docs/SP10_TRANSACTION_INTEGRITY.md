# SP-10 — Toàn Vẹn Giao Dịch, Phục Hồi Sau Crash & Điều Phối Đa Worker (F-84, F-81, F-83)

> **Nhánh:** `feat/sp10-runtime-model-qualification`  
> **Agent phụ trách:** Agent 1 (Transactional Integrity) & Agent 6 (Database & Multiworker)  
> **Phạm vi kiểm chứng:** SQLite trên đĩa (VERIFIED), PostgreSQL SQL/CAS/Migration tĩnh & Mock (UNVERIFIED_ON_LIVE_PG)

---

## 1. Bối cảnh & Tái hiện phát hiện F-84 (CRITICAL)

### 1.1. Lỗi gốc trong SP-09 (`datamind_deploy/sp07_config_and_scheduler.py:1272-1288, 1477-1487, 1491-1497`)
Trong kiểm định độc lập SP-09, một luồng `run_single_monitor` ghi nhận trạng thái `ALERT_WARN` / `ALERT_FAIL` vào bảng `sp07_scheduler_run` **trước** khi tạo `spm05_incident`, và giao dịch tạo sự cố + đẩy `NotificationDeliveryOutbox` nằm ở các bước ghi rời rạc phía sau.

Khi mô phỏng tiến trình dừng đột ngột tại ranh giới sau khi `ALERT_WARN` được commit và trước khi tạo sự cố, tái hiện trước khi sửa cho kết quả:
- **Lần 1 (crash trước tạo incident):** `sp07_scheduler_run` lưu `status='ALERT_WARN'`, `incident_id=NULL`; bảng `spm05_incident` có **0 bản ghi**; bảng `notification_delivery` có **0 bản ghi**.
- **Lỗi khóa bổ sung phát hiện khi tái hiện:** Crash giữa chừng khi `self.service.con` đang mở giao dịch ghi làm nhánh `finally: lease_mgr.release_lease()` (mở kết nối SQLite riêng với `BEGIN IMMEDIATE`) văng `sqlite3.OperationalError: database is locked`.
- **Lần 2 (sau restart tiến trình):** Truy vấn idempotency chỉ kiểm tra `status IN TERMINAL_BUSINESS_STATUSES` mà không kiểm tra `incident_id IS NOT NULL`, nên trả về:
  - `status = "SKIPPED_IDEMPOTENT"`
  - `incident_id = None`
  - **Hậu quả vận hành:** Sự cố bị mất vĩnh viễn dù scheduler báo đã hoàn tất nghiệp vụ.

---

## 2. Kiến trúc khắc phục nguyên tử & Đối soát (SP-10)

### 2.1. Hợp nhất ranh giới giao dịch nguyên tử (`sp07_config_and_scheduler.py`)
1. **Giao dịch đơn có hàng rào (Atomic Fenced Transaction):** Toàn bộ các bản ghi:
   - `spm05_incident` (upsert sự cố kèm `original_evidence_json`, `notification_status='PENDING_OUTBOX'`)
   - `spm05_audit` (`_audit_in_tx` ghi trên chính `tx_con`)
   - `sp07_scheduler_run` (`status='ALERT_WARN' | 'ALERT_FAIL'`, `incident_id=<non-null>`)
   - `sp08_monitor_retry_state` (xóa hoặc cập nhật trạng thái retry)
   được thực thi bên trong **một callback `_atomic_persist(tx_con)` duy nhất** thông qua `DistributedLeaseManager.execute_fenced_write(...)`.
2. **Rollback toàn phần khi crash trước commit:** Nếu tiến trình sập tại bất kỳ thời điểm nào trước `tx_con.commit()`, cả `sp07_scheduler_run`, `spm05_incident` và `spm05_audit` đều rollback hoàn toàn — không bao giờ tồn tại bản ghi `ALERT_*` có `incident_id IS NULL`.
3. **Transactional Outbox + Reconciliation Idempotent (`reconcile_pending_outbox`):**
   - Sau khi giao dịch nguyên tử commit thành công, `spm05_incident` mang dấu `notification_status = 'PENDING_OUTBOX'`.
   - Nếu tiến trình sập **sau khi commit sự cố + run nhưng trước khi đẩy vào `notification_delivery`**, hàm `recover_interrupted_runs()` khi khởi động lại sẽ:
     - Đánh dấu các bản ghi `RUNNING` gián đoạn thành `INTERRUPTED_RECOVERED`.
     - Quét và đánh dấu mọi bản ghi di sản (legacy) có `ALERT_*` nhưng `incident_id IS NULL` thành `NEEDS_RECONCILE_NO_INCIDENT` để không bao giờ bị nuốt bởi `SKIPPED_IDEMPOTENT`.
     - Chạy `reconcile_pending_outbox()` để tự động đẩy bù toàn bộ sự cố còn `PENDING_OUTBOX` vào `NotificationDeliveryOutbox` bằng `idempotency_key = "notif:{incident_id}:{observed_for}"`, sau đó cập nhật `notification_status = 'ENQUEUED'` kèm `audit`.
4. **Củng cố khóa idempotency cho chạy theo lịch:** Truy vấn `SKIPPED_IDEMPOTENT` bổ sung điều kiện bắt buộc:
   ```sql
   AND (status NOT IN ('ALERT_WARN','ALERT_FAIL') OR (incident_id IS NOT NULL AND incident_id != ''))
   ```
5. **Giải phóng lease an toàn trong `finally`:** Bọc `release_lease` để không che khuất ngoại lệ gốc nếu tiến trình đang sập giữa giao dịch.

---

## 3. Kiểm định Đa Worker, CAS Lease & PostgreSQL (F-81, F-83 — Agent 6)

### 3.1. Củng cố `DistributedLeaseManager` (`datamind_deploy/sp08_runtime_core.py`)
- **Tranh chấp lease chưa tồn tại (New Lease Race):** Dùng `INSERT INTO sp08_monitor_lease ... ON CONFLICT(lease_key) DO NOTHING` và kiểm tra `cur.rowcount == 1`. Đảm bảo khi 2 worker dùng `threading.Barrier(2)` đồng thời chiếm cùng `monitor_id + observed_for` trên SQLite file trên đĩa, **chính xác 1 worker** nhận được lease (`acquired=True, fencing_token=1`), worker còn lại nhận `acquired=False`.
- **Tranh chấp lease vừa hết hạn (Expired Lease Takeover CAS):** Dùng cập nhật điều kiện Compare-And-Swap:
  ```sql
  UPDATE sp08_monitor_lease
  SET worker_id=?, fencing_token=?, lease_acquired_at=?, lease_expires_at=?, heartbeat_at=?, status='HELD'
  WHERE lease_key=? AND fencing_token=?
  ```
  (và `SELECT ... FOR UPDATE` trên đường PostgreSQL). Khi 2 worker đồng thời lao vào tiếp quản một lease vừa hết hạn (`fencing_token=1`), **chính xác 1 worker** tăng token thành `2` và `rowcount == 1`; worker còn lại thấy `rowcount == 0` và bị từ chối sạch sẽ.
- **Bảo toàn F-83 (Fencing Token Verification):** `execute_fenced_write(...)` khóa ghi và kiểm tra nguyên tử `worker_id`, `fencing_token`, `status='HELD'`, và `lease_expires_at > now` trên cùng giao dịch ghi kết quả. Worker chạy chậm mất lease không thể ghi đè kết quả của worker tiếp quản.

### 3.2. Ma trận kiểm thử ranh giới crash & đa worker (`datamind_deploy/test_sp10_findings_f84_f88.py`)

| Kịch bản kiểm thử | Mô phỏng lỗi | Trước SP-10 | Sau SP-10 | Trạng thái |
|---|---|---|---|---|
| **Crash trước khi tạo incident** (`test_01`) | Ném `RuntimeError` ngay trong bước upsert `spm05_incident` | `ALERT_WARN` commit với `incident_id=None`; restart trả `SKIPPED_IDEMPOTENT` (mất sự cố) | Rollback toàn phần; restart chạy lại tạo đúng 1 incident + 1 outbox; chạy lại lần 3 trả `SKIPPED_IDEMPOTENT` với đúng `incident_id`, 0 bản trùng | **VERIFIED (PASS)** |
| **Crash sau tạo incident, trước outbox** (`test_02`) | Ném `RuntimeError` trước `enqueue_and_deliver` | `database is locked` ở `release_lease`; outbox bị bỏ sót | Incident & run giữ nguyên; `recover_interrupted_runs()` tự bù đúng 1 bản ghi outbox; gọi lại `reconcile_pending_outbox()` lần 2 là idempotent (`0` bản trùng) | **VERIFIED (PASS)** |
| **2 worker tranh chấp lease mới (10 vòng)** (`test_03`) | `threading.Barrier(2)` trên SQLite on-disk | Tiềm ẩn race condition `SELECT -> INSERT` | `10/10` vòng chính xác **1 worker thắng, 1 worker bị từ chối** | **VERIFIED (PASS)** |
| **2 worker tranh chấp lease hết hạn (5 vòng)** (`test_03`) | `threading.Barrier(2)` khi `clock` vượt TTL | Tiềm ẩn 2 worker cùng `UPDATE` | `5/5` vòng chính xác **1 worker thắng** nhờ CAS `WHERE fencing_token=?` | **VERIFIED (PASS)** |
| **Crash giữa commit ghi nguyên tử** (`test_03`) | Exception trong callback `execute_fenced_write` | Có thể để lại dữ liệu nửa vời | Rollback hoàn toàn, `sp07_scheduler_run` còn 0 dòng rác | **VERIFIED (PASS)** |
| **PostgreSQL thật (Live Server)** | Migration v1..v4, `FOR UPDATE`, `ON CONFLICT`, `execute_fenced_write` | Chưa có PG server trong môi trường offline | Đã rà soát cú pháp SQL, placeholder `%s`, transaction & CAS trên mock PG; **chưa chạy trên PostgreSQL thật** | **UNVERIFIED_ON_LIVE_PG** |

---

## 4. Rủi ro còn tồn tại & Lưu ý triển khai
- **Trạng thái PostgreSQL:** Giữ nguyên nhãn **`UNVERIFIED_ON_LIVE_PG`** cho tới khi chạy integration test trực tiếp trên cụm PostgreSQL DEV thật (đặc biệt kiểm tra `psycopg2` isolation level `READ COMMITTED` với `SELECT ... FOR UPDATE` và hiệu năng lock dưới tải đa worker).
- **Outbox bảng riêng với DB chính:** Trong chế độ SQLite local, `NotificationDeliveryOutbox` dùng bảng riêng cùng file DB (hoặc file riêng khi tách). Cơ chế đánh dấu `notification_status = 'PENDING_OUTBOX' -> 'ENQUEUED'` + `reconcile_pending_outbox()` khi khởi động và theo chu kỳ đảm bảo không mất thông báo ngay cả khi 2 store tách kết nối.
