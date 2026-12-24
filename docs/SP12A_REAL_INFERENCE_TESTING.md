# SP-12A — Đặc tả Kiểm thử Kết nối & Suy luận Thật 3 Mức

**Endpoint:** `POST /api/v2/me/ai-connections/<connection_id>/test`  
**Mã nguồn:** `datamind_deploy/sp12a_personal_ai_service.py` (`test_my_connection`)

---

## 1. Ba Mức Kiểm thử Tách biệt

| Mức (`level`) | Trạng thái đạt được | Hành vi thực tế của Backend | Có gọi mạng ra Provider? | Xác nhận chi phí? |
|---|---|---|---|---|
| **1. `config`** | `CONFIG_VALID` | Kiểm tra cấu trúc URL, allowlist `ai_provider_policy`, chống SSRF, giới hạn timeout/token, sự tồn tại credential khi provider yêu cầu. | **Không** | Không |
| **2. `connection`** | `CONNECTION_VERIFIED` | Gọi HTTP thật tới endpoint khám phá model (`/models` hoặc `/api/tags`), xác thực credential, tải danh sách model sống, ghi nhận `latency_ms`, `request_id`, `last_verified_at`. | **Có (Read-only GET)** | Không |
| **3. `inference`** | `INFERENCE_VERIFIED` | Sinh **thử thách động tại thời điểm chạy** (mã `nonce` hex ngẫu nhiên 8 ký tự + phép cộng 2 số ngẫu nhiên + timestamp hiện tại — **không dùng đáp án cố định**), gọi model đã chọn, xác minh phản hồi không rỗng, kiểm tra `nonce_echoed`, lưu `token_usage`, `latency_ms`, `request_id`. | **Có (Live POST Inference)** | **Bắt buộc `confirm_cost=true` với Cloud provider** |

---

## 2. Xử lý Lỗi & Làm sạch Thông tin Trả về

Khi kiểm thử ở bất kỳ mức nào gặp sự cố:
- **KHÔNG** trả `ok=True` khi chưa cấu hình (`test_ai_gateway` khi trống URL trả `ok=False`, `verification_status="NOT_CONFIGURED"`, `error_code="AI_NOT_CONFIGURED"`).
- Mọi thay đổi endpoint / provider / key trên kết nối sẽ tự động reset `connection_status` và `inference_status` về `UNVERIFIED` (không giữ nhãn VERIFIED cũ).
- Dữ liệu hiển thị đầy đủ trên thẻ kết nối trong `Personal AI Settings`:
  - `Provider`, `Model`, 3 badge trạng thái (`config_status`, `connection_status`, `inference_status`), `last_verified_at`, `latency_ms`, `token_usage`, `request_id`, và `last_error_clean` (đã loại bỏ hoàn toàn API Key / Bearer token).
- Các mã lỗi chuẩn: `AI_NOT_CONFIGURED`, `AUTH_FAILED`, `MODEL_NOT_FOUND`, `PROVIDER_UNAVAILABLE`, `RATE_LIMITED`, `INFERENCE_TIMEOUT`, `INVALID_RESPONSE`, `POLICY_BLOCKED`, `COST_CONFIRMATION_REQUIRED`.
