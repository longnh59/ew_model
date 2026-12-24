# SP-12A — Báo cáo Kiểm thử Độc lập (Independent QA Report)

**Nhánh:** `feat/sp12a-real-llm-personal-workspace`  
**Base commit:** `bc50ddba60682aaf84ba92a59ca27b0f34bb9317`  
**Môi trường kiểm thử:** Python `3.12.13` (`-W default`), OpenSSL `3.5.6` (`openssl_libcrypto_aes256_gcm`), trình duyệt Chromium tại `1366x768`, `1440x900`, `1920x1080`.  
**Tuân thủ tuyệt đối:** KHÔNG dùng credential có sẵn trên máy hay tài khoản Antigravity để gọi model; KHÔNG gộp `MOCK_PASS` thành `LIVE_INFERENCE_VERIFIED`.

---

## 1. Kết quả Hồi quy Toàn Repository (`python -W default`)

| Bộ kiểm thử | Số test | Thời gian | Kết quả | Cảnh báo (`-W default`) |
|---|---:|---:|---|---|
| `dq_ew` (đóng băng) | 82 | 67.799s | **82/82 PASS** | 0 |
| `live_lab` (đóng băng) | 63 | 18.476s | **63/63 PASS** | 0 |
| `datamind_deploy` (145 nền + 5 SP-12A) | 150 | 63.082s | **150/150 PASS** | 0 |
| `benchmarks` (đóng băng) | 48 | 239.813s | **48/48 PASS** | 0 |
| **Tổng cộng toàn repository** | **343** | **389.170s** | **343/343 PASS (0 FAIL, 0 ERROR, 0 SKIP)** | **0** |

---

## 2. Danh sách Các Test Cũ Được Cập nhật Theo Đặc tả Mới của Product Owner

*(Không xóa bất kỳ test nào; chỉ cập nhật assertion kỳ vọng fallback giả cũ sang đặc tả mới không chấp nhận câu trả lời AI dựng sẵn.)*

| Tệp test | Test method | Kỳ vọng CŨ (trước SP-12A) | Kỳ vọng MỚI (theo SP-12A) | Lý do |
|---|---|---|---|---|
| `datamind_deploy/test_sp06_ux_ai_ops.py` | `test_01_ai_gateway_loopback_pii_block_evidence_grounding_and_fallback` | Gateway trả SQL ghi / 503 -> HTTP `200` + `LOCAL_RULE_FALLBACK` | HTTP `503` + `error_code="PROVIDER_UNAVAILABLE"` (0 fallback giả); bước 1 đọc `adv["hypotheses"]` từ gateway | Product Owner cấm âm thầm trả lời fallback 11 mục khi provider lỗi |
| `datamind_deploy/test_sp07_integrated_ops.py` | `test_01_full_14_step_e2e_closed_loop_...`, `test_02_all_eight_mandatory_failure_and_edge_cases` | Chưa cấu hình LLM -> HTTP `200` sinh 11 mục giả; LLM 503 -> HTTP `200` `LOCAL_RULE_FALLBACK` | Chưa cấu hình -> HTTP `412` `AI_NOT_CONFIGURED` + kiểm tra `/system-evidence` (`is_ai_generated=False`, SQL chỉ đọc, `observed_facts >= 2`); LLM 503 -> HTTP `503` `PROVIDER_UNAVAILABLE` | Tách biệt Bằng chứng hệ thống (Engine) khỏi Trợ lý AI; không sinh câu trả lời giả |
| `datamind_deploy/test_sp11_e2e_and_16dq_parity.py` | `test_03_full_e2e_lifecycle_source_to_manual_close_and_restart_persistence` | Chưa cấu hình AI -> HTTP `200` | Chưa cấu hình -> HTTP `412` `AI_NOT_CONFIGURED` + xác nhận `/system-evidence` `200` trước khi lập kế hoạch HITL | Đồng bộ đặc tả Zero Fake Fallback |
| `datamind_deploy/test_spm05_journeys.py` | `test_02_j09_to_j16_ai_fallback_hitl_approval_remeasure_and_close` | J09/J10 trả HTTP `200` + 11 mục / `LOCAL_RULE_FALLBACK` | J09 chưa cấu hình -> `412 AI_NOT_CONFIGURED` + `/system-evidence` `200` (`is_ai_generated=False`); J10 provider outage -> `503 PROVIDER_UNAVAILABLE` | Đồng bộ đặc tả mới của Product Owner |

---

## 3. Bảng Phân loại Kết quả Kiểm thử Chuẩn SP-12A

| Hạng mục kiểm thử | Tệp / Phương pháp kiểm chứng | Phân loại chuẩn | Ghi chú |
|---|---|---|---|
| Kho mã hóa AES-256-GCM (`openssl_libcrypto_aes256_gcm`), khóa chủ tách biệt, fail-closed Production, chặn sai chủ sở hữu & sai tag | `test_sp12a_real_llm_workspace.py:test_02` | **`UNIT_PASS`** | Đã xác minh trên OpenSSL `3.5.6` |
| Chưa cấu hình LLM (`412 AI_NOT_CONFIGURED`), `test_ai_gateway` trả `ok=False`, SQLite ngẫu nhiên 1707/323, loại bỏ `root_causes` có sẵn của `INC-003` | `test_sp12a_real_llm_workspace.py:test_01` | **`CONTRACT_PASS`** | 0 câu trả lời AI giả, 0 fallback |
| CRUD kết nối cá nhân, 2 user cô lập, Admin không thấy key bản rõ, xoay key, xóa & thu hồi credential, không rò rỉ key trong DB/API/lỗi | `test_sp12a_real_llm_workspace.py:test_02` | **`CONTRACT_PASS`** | `owner_user_id` từ backend session |
| Toàn bộ mã lỗi (`AUTH_FAILED`, `MODEL_NOT_FOUND`, `PROVIDER_UNAVAILABLE`, `RATE_LIMITED`, `INFERENCE_TIMEOUT`, `INVALID_RESPONSE`, `POLICY_BLOCKED`), chặn SSRF/Redirect 302, chặn PII & SQL ghi | `test_sp12a_real_llm_workspace.py:test_03` | **`MOCK_PASS`** | Kiểm thử qua loopback HTTP multi-mode server |
| Kiểm thử 3 mức (`CONFIG_VALID` / `CONNECTION_VERIFIED` / `INFERENCE_VERIFIED` với `confirm_cost` & nonce động) trên 4 giao thức (`openai_compatible`, `gemini`, `anthropic`, `ollama`), 2 câu hỏi khác nhau, cập nhật ngữ cảnh sau đo lại | `test_sp12a_real_llm_workspace.py:test_04` | **`MOCK_PASS`** | Chỉ kiểm chứng giao thức qua loopback — **KHÔNG** tính là `LIVE_INFERENCE_VERIFIED` |
| SSE Streaming, Stop generation (`cancel_check`), khôi phục hội thoại & giải mã key sau restart, xóa hội thoại giữ audit, vệ sinh UI (0 inline `onclick`/`style`, xóa nút giả fallback) | `test_sp12a_real_llm_workspace.py:test_05` | **`CONTRACT_PASS` / `MOCK_PASS`** | 100% PASS |
| Kiểm thử trình duyệt thật tại `1366x768`, `1440x900`, `1920x1080` (Sticky `420px`, cuộn độc lập, Avatar menu, lỗi kết nối cổng `19999` thật, Dark/Light mode, đổi user xóa cache) | Browser QA (`docs/screenshots/sp12a/`) | **`CONTRACT_PASS`** | 7 ảnh chụp thực tế, 0 tràn ngang |
| Gọi API Cloud thật (OpenAI, Gemini, Anthropic, DeepSeek, OpenRouter) hoặc LLM Self-Hosted thật (Ollama/vLLM/LM Studio) | *(Chưa có API Key cá nhân người dùng / LLM server chạy sẵn)* | **`UNVERIFIED`** (`LIVE_INFERENCE_UNVERIFIED`) | **Chưa kiểm chứng live** — chờ người dùng nhập API Key cá nhân hoặc dựng Ollama/vLLM thật để chạy bước 2 & 3 ngay trên UI |
