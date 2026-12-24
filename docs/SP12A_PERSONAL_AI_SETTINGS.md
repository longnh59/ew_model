# SP-12A — Đặc tả Cài đặt AI Cá nhân (Personal AI Settings)

**Đường dẫn giao diện:** `Avatar (góc phải thanh Topbar)` → **`Cài đặt cá nhân → Kết nối AI`** (`#/personal_ai_settings`)  
**Mã nguồn:** `datamind_deploy/static/spm05/personal_ai_view.js`, `datamind_deploy/sp12a_personal_ai_service.py`, `datamind_deploy/om_workspace_server.py`

---

## 1. Quyền Sở hữu & Cô lập Tuyệt đối Theo Tài khoản

- Mọi thao tác CRUD đều xác định `owner_user_id` **duy nhất từ phiên xác thực phía backend (`session_id` / OIDC token)** — trường `owner_user_id` nếu client cố tình gửi trong JSON body sẽ bị bỏ qua hoàn toàn.
- Mỗi tài khoản có thể tạo nhiều kết nối AI cá nhân khác nhau (ví dụ: 1 kết nối Gemini Cloud, 1 kết nối Ollama nội bộ) và đánh dấu 1 kết nối mặc định (`is_default`).
- Mọi thay đổi (thêm, sửa, xoay key, bật/tắt, đổi model, xóa) có hiệu lực **ngay lập tức, không cần khởi động lại server** và **không yêu cầu khai báo API Key qua `.env`**.
- **Chuyển đổi tài khoản:** Khi đổi tài khoản trên `#identitySelect`, `app.js` lập tức gọi `AiAdvisorView.abortActiveStream()`, xóa toàn bộ `state.aiConnections`, `state.selectedAiConnId`, `state.activeConversationId`, đóng drawer/modal và tải dữ liệu riêng của tài khoản mới.

---

## 2. Danh mục Endpoint API Cá nhân & Quản trị Policy

| Phương thức | Endpoint | Quyền | Mô tả |
|---|---|---|---|
| `GET` | `/api/v2/ai/providers` | Người dùng đăng nhập | Trả danh mục 11 provider chính + 4 extension kèm chính sách hiện hành và `crypto_backend` |
| `POST` | `/api/v2/ai/provider-policies/<provider_id>` | Chỉ Admin (`manage_governance`) | Bật/tắt provider, allowlist hosts, custom endpoint, `max_request_bytes`, `max_timeout_s`, `rate_limit_per_min` (Admin **không** xem được API key cá nhân) |
| `GET` | `/api/v2/me/ai-connections` | Chủ sở hữu session | Liệt kê các kết nối AI của riêng tài khoản hiện tại (chỉ trả `key_hint`, không bao giờ trả API Key) |
| `POST` | `/api/v2/me/ai-connections` | Chủ sở hữu session | Tạo kết nối mới, kiểm tra allowlist/SSRF, mã hóa API Key AES-256-GCM |
| `PATCH` / `POST` | `/api/v2/me/ai-connections/<id>` | Chủ sở hữu (`403` nếu khác user) | Sửa tên, endpoint, model, temperature, max_tokens, timeout, streaming, enabled, default, hoặc **xoay API Key** (thu hồi bản ghi key cũ & reset trạng thái xác minh về `UNVERIFIED`) |
| `DELETE` | `/api/v2/me/ai-connections/<id>` | Chủ sở hữu (`403` nếu khác user) | Thu hồi `ai_credential_reference` (`revoked_at`) và xóa kết nối |
| `POST` | `/api/v2/me/ai-connections/<id>/test` | Chủ sở hữu (`403` nếu khác user) | Kiểm thử kết nối 3 mức (`level`: `config` / `connection` / `inference`, kèm `confirm_cost`) |
