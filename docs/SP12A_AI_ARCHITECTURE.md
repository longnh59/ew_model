# SP-12A — Kiến trúc Tích hợp LLM Thật & Không gian Điều tra AI Cá nhân

**Nhánh:** `feat/sp12a-real-llm-personal-workspace`  
**Base branch / commit:** `feat/sp11-om-server-readiness` @ `bc50ddba60682aaf84ba92a59ca27b0f34bb9317`  
**Quan hệ nhánh phát triển song song:** Nhánh `feat/sp12-complete-dq-runtime` (`3109791`) phát triển độc lập từ cùng `bc50ddb` trong worktree riêng (`dq_ew_sp12`) và không bị ghi đè. Nhánh `feat/sp12a-real-llm-personal-workspace` phát triển trong worktree tách biệt (`dq_ew_sp12a`), sẵn sàng merge sạch về sau.

---

## 1. Tóm tắt Tái hiện Các Lỗi Gốc (Phase 0 — Trước khi Sửa)

Kiểm chứng trực tiếp trên commit nền `bc50ddb` tái hiện đầy đủ các phát hiện độc lập của ChatGPT:

1. **`om_spm05_service.py:2532-2544` (`test_ai_gateway`):** Trả `ok=True`, `mode="LOCAL_EVIDENCE_ADVISOR"` ngay cả khi chưa cấu hình URL AI Gateway.
2. **Dữ liệu SQLite ngẫu nhiên (1.707 bản ghi, 323 NULL -> Scheduler sinh `INC-SCH-146EFF`):** Khi chưa cấu hình LLM, gửi 2 câu hỏi hoàn toàn khác nhau cho `diagnose_with_ai` vẫn trả `mode="LOCAL_EVIDENCE_ADVISOR"` và 11 mục nội dung giống hệt nhau (`identical_11_sections_for_diff_prompts=True`).
3. **`om_spm05_service.py:698-705` (`INC-003`):** Có `root_causes` khai báo sẵn trong seed fixture và `diagnose_with_ai` cũ tự trích lại làm giả thuyết AI.
4. **`static/spm05/ai_advisor_view.js:88-124`:** Chứa nút `"Mô phỏng mất AI (Fallback)"` (`#btnSimAiOutage`) và mặc định sinh nội dung fallback trên giao diện vận hành.

---

## 2. Kiến trúc SP-12A (Zero Fake Fallback · OpenMetadata-First · Per-User LLM)

```mermaid
flowchart LR
    UI["Sticky AI Workspace & Personal AI Settings (UI)"] -->|"Bearer session_id (NO API key in LocalStorage)"| API["om_workspace_server.py (/api/v2/me/ai-connections, /ai-chat/stream)"]
    API --> IAM["Backend IAM Session Auth (owner_user_id từ session)"]
    API --> PAI["sp12a_personal_ai_service.py (PersonalAIService)"]
    PAI --> CTX["Real Investigation Context Builder (scrubbed PII/SQL, NO seed root_causes)"]
    PAI --> VAULT["CredentialVault (AES-256-GCM: cryptography / OpenSSL libcrypto)"]
    PAI --> POL["ai_provider_policy (Allowlist, SSRF/Redirect block, Rate Limit, Size Cap)"]
    PAI --> REG["11-Provider Adapter Registry (OpenAI, Gemini, Claude, DeepSeek, OpenRouter, Ollama, LM Studio, vLLM, LiteLLM, Custom, Enterprise)"]
    PAI --> DB["6 Bảng SP-12A (ai_user_connection, ai_credential_reference, ai_conversation, ai_message, ai_inference_audit, ai_provider_policy)"]
    API --> SYSEV["/api/v2/incidents/{id}/system-evidence (Bằng chứng hệ thống Engine — KHÔNG gắn nhãn AI)"]
```

### Nguyên tắc tách bạch cốt lõi
1. **Không còn AI giả lập:** Khi người dùng chưa kết nối LLM -> trả mã lỗi chuẩn `AI_NOT_CONFIGURED` (HTTP 412) và UI hiển thị `"Chưa kết nối mô hình AI"` + CTA `"Thiết lập AI"`.
2. **Không tự chuyển fallback khi provider lỗi:** Các lỗi được ánh xạ tường minh: `AUTH_FAILED` (401), `MODEL_NOT_FOUND` (404), `RATE_LIMITED` (429), `INFERENCE_TIMEOUT` (504), `PROVIDER_UNAVAILABLE` (503), `INVALID_RESPONSE` (502), `POLICY_BLOCKED` (403/400).
3. **Bằng chứng hệ thống tách biệt:** Số liệu thống kê từ `dq_ew.Engine` và truy vấn kiểm tra chỉ đọc phục vụ riêng tại `GET /api/v2/incidents/<id>/system-evidence` với nhãn `is_ai_generated: false` (`Bằng chứng hệ thống (Engine thống kê — KHÔNG phải AI)`).
4. **Ngữ cảnh điều tra thật (`build_real_investigation_context`):** Thu thập trực tiếp từ incident, `original_evidence`, `remeasure_evidence`, lịch sử metric, các sự cố trước trên cùng tài sản, `sp07_scheduler_run`, lineage upstream/downstream đã lọc theo quyền domain của người dùng và quy định HITL/Q-59 — **loại bỏ hoàn toàn** `inc["root_causes"]` khai báo sẵn của fixture khỏi `observed_facts`.
5. **Giữ vững HITL & Read-Only:** Chặn tuyệt đối SQL ghi (`WRITE_SQL_RE`) và PII (`scan_for_sensitive_data`) trước khi gửi ra ngoài; không tự thực thi SQL ghi và không tự đóng incident.
