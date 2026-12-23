# SP-M03 — Độ tin cậy Gửi Thông báo & Xác nhận Delivery Offline (Agent 6 — F-56)

- **Commit:** `5efc07e` (`feat(spm03): implement offline delivery confirmation`)
- **Module:** `datamind_deploy/delivery_reliability.py` (tái sử dụng kiến trúc SQLite outbox + `dq_ew.engine.sanitize_notification_message`, đọc cấu hình retry từ `policy.json` `notify_retry`, không gọi endpoint ngoài, không lưu secret, không gửi PII).
- **Kiểm thử:** `datamind_deploy/test_spm03_notification_reliability.py` (5 hàm test bao phủ đủ 16 kịch bản lỗi, đồng thời, restart & phục hồi).

---

## 1. Khắc phục F-56: 7 Trạng thái & 5 Mốc Truy vết Tách biệt

- **Lỗi gốc F-56 (`benchmarks/early_warning_v2_2/runner.py:378`):** `notif_delivered = notif_created` — mặc định tạo thông báo đồng nghĩa đã gửi thành công.
- **7 trạng thái chuẩn (`DeliveryState`):** `CREATED` $\rightarrow$ `QUEUED` $\rightarrow$ `SENDING` $\rightarrow$ `DELIVERED` | `RETRY_PENDING` | `FAILED` | `DEAD_LETTER`.
- **5 mốc phân biệt tường minh trong `summary_milestones()` (tuyệt đối không đánh đồng):**
  1. `queued` (`queued_at`)
  2. `delivery_attempted` (`attempt_count > 0`, `last_attempted_at`)
  3. `transport_accepted` (`transport_accepted_at` — kể cả khi timeout sau tiếp nhận!)
  4. `delivery_confirmed` (`state == DELIVERED` & `delivery_confirmed_at` & `ack_id` — **chỉ đánh dấu khi nhận được xác nhận**)
  5. `human_acknowledged` (`human_acknowledged_at`, `human_acknowledged_by` — tách biệt hoàn toàn với xác nhận tầng transport).
- **Ngữ nghĩa giao hàng:** **At-least-once kết hợp `idempotency_key` khử trùng phía nhận** (không tuyên bố sai là exactly-once khi transport có thể timeout sau tiếp nhận).

---

## 2. Kết quả Ma trận Giao hàng Offline (`FakeDeliveryTransport` — 7 Kịch bản Chuẩn)

| Kịch bản | Created | Attempted | Confirmed | Retry | Failed | Trạng thái cuối | Kênh cuối |
|---|---:|---:|---:|---:|---:|---|---|
| `first_attempt_ok` | 1 | 1 | 1 | 0 | 0 | `DELIVERED` | `chat` |
| `timeout_before_send_then_ok` | 1 | 2 | 1 | 1 | 0 | `DELIVERED` | `chat` |
| `timeout_after_accept_idempotent` | 1 | 2 | 1 | 1 | 0 | `DELIVERED` | `chat` |
| `http_429_backoff_then_ok` | 1 | 3 | 1 | 2 | 0 | `DELIVERED` | `chat` |
| `http_400_non_retryable` | 1 | 1 | **0** | **0** | **1** | `FAILED` | `chat` |
| `primary_fail_fallback_ok` | 1 | 3 | 1 | 2 | 0 | `DELIVERED` | `sms` |
| `exhausted_max_attempts_dlq` | 1 | 3 | **0** | 2 | **1** | `DEAD_LETTER` | `chat` |

---

## 3. Bao phủ Đủ 16 Tình huống Kiểm thử (`test_spm03_notification_reliability.py`)

1. Gửi thành công lần đầu (`test_01`)
2. Timeout trước khi gửi (`test_02`)
3. Timeout sau khi phía nhận đã tiếp nhận (`test_02` — không đánh dấu `DELIVERED` trước khi nhận ack, retry khớp `idempotency_key`)
4. HTTP 429 giả lập (`test_03`)
5. HTTP 500 giả lập (`test_03`)
6. HTTP 400 không retry (`test_03` — `attempt_count == 1`, `state == FAILED`)
7. Mất kết nối tạm thời `DISCONNECTED` (`test_03`)
8. Retry đến giới hạn `max_attempts` $\rightarrow$ `DEAD_LETTER` (`test_03`)
9. Outbox SQLite trên đĩa tồn tại sau restart (`test_04`)
10. Hai worker đồng thời trên 2 kết nối SQLite tranh chấp lease fencing (`test_04` — worker thứ 2 nhận `None`, không gửi trùng)
11. Duplicate enqueue / delivery (`test_04` — `idempotency_key` UNIQUE chống tạo trùng)
12. Duplicate human acknowledgement (`test_04` — idempotent và ghi audit `duplicate_human_ack_ignored`)
13. Crash sau khi transport tiếp nhận, trước khi lưu ack vào SQLite (`test_04` — khôi phục sau hết hạn lease mà không tạo bản ghi trùng phía nhận)
14. Kênh chính thất bại (`test_05`)
15. Chuyển sang kênh dự phòng cấu hình `fallback_channel` (`test_05`)
16. Dead-letter và `manual_replay_dead_letter(actor)` kèm audit trail đầy đủ (`test_05`).
