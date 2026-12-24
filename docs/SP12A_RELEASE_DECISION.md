# SP-12A — Quyết định Phát hành & Mức độ Sẵn sàng (Release Decision)

**Nhánh:** `feat/sp12a-real-llm-personal-workspace`  
**Base commit:** `bc50ddba60682aaf84ba92a59ca27b0f34bb9317` (`feat/sp11-om-server-readiness`)  
**Trạng thái hiện tại:** `REVIEW` (dừng chờ thẩm định độc lập & kiểm chứng live bằng API Key cá nhân của người dùng / cụm LLM tự dựng)

---

## 1. Đánh giá Cổng Nghiệm thu SP-12A

| Cổng thẩm định | Trạng thái | Phân loại bằng chứng |
|---|---|---|
| **G-01: Loại bỏ hoàn toàn câu trả lời AI giả & fallback 11 mục** | **PASS** | `CONTRACT_PASS` (`test_01`, 4 bộ test nền đã cập nhật) |
| **G-02: Khung Trợ lý AI Sticky `420px`, resize, cuộn độc lập, SSE streaming, Stop, Dark/Light** | **PASS** | `CONTRACT_PASS` + Browser QA tại `1366x768`, `1440x900`, `1920x1080` (7 ảnh thật) |
| **G-03: Personal AI Settings CRUD theo tài khoản + Không cần `.env` cho API Key** | **PASS** | `CONTRACT_PASS` (`test_02`, cô lập 2 user, đổi user xóa cache) |
| **G-04: Mã hóa chuẩn AES-256-GCM độc lập khóa hạ tầng + SSRF/Redirect/PII/Rate-Limit** | **PASS** | `UNIT_PASS` (`openssl_libcrypto_aes256_gcm`) + `MOCK_PASS` (`test_03`) |
| **G-05: 11 nhà cung cấp chính + 4 khung mở rộng + 3 mức test thật (`CONFIG`/`CONNECTION`/`INFERENCE`)** | **PASS (kỹ thuật) / `LIVE_INFERENCE_UNVERIFIED`** | `MOCK_PASS` (`test_04`) — chưa gọi cloud API thật do không có API Key người dùng |
| **G-06: Hồi quy toàn repo & toàn vẹn thư mục đóng băng** | **PASS** | **343/343 PASS** (`-W default`, 0 cảnh báo); `dq_ew/`, `live_lab/`, `benchmarks/` 0 thay đổi |

---

## 2. Kết luận Chính thức

- **Sẵn sàng bàn giao thẩm định độc lập (`REVIEW`) & nghiệm thu với API Key / Ollama thật của Product Owner:** **CÓ**.
- **Trạng thái kiểm chứng LLM sống:** **`LIVE_INFERENCE_UNVERIFIED`** (do nguyên tắc tuyệt đối không dùng credential có sẵn trên máy hay tài khoản Antigravity, và không quy đổi `MOCK_PASS` thành `LIVE_INFERENCE_VERIFIED`).
- **Bước tiếp theo khi Product Owner nghiệm thu sống:**
  1. Khởi chạy server local (`python datamind_deploy/om_workspace_server.py --mode spm05 --host 127.0.0.1 --port 8766`).
  2. Mở **Avatar → Cài đặt cá nhân → Kết nối AI**, thêm API Key thật (Gemini / OpenAI / Claude / DeepSeek / OpenRouter) hoặc endpoint Ollama/LM Studio/vLLM nội bộ.
  3. Bấm lần lượt **1. Kiểm tra cấu hình** → **2. Kết nối & Tải Model** → **3. Kiểm thử suy luận thật (xác nhận chi phí)** để nâng trạng thái sang `LIVE_CONNECTION_VERIFIED` và `LIVE_INFERENCE_VERIFIED`.
  4. Mở sự cố `INC-003` hoặc sự cố sinh mới từ Scheduler để kiểm chứng hội thoại streaming thật trên ngữ cảnh bằng chứng thật.
