# SP-12A — Ma trận Nhà cung cấp LLM (11 Chính + 4 Khung Mở rộng)

**Mã nguồn:** `datamind_deploy/sp12a_llm_vault_and_providers.py` (`PROVIDER_REGISTRY`)

**Quy tắc trung thực:**
- Không hardcode model mặc định lỗi thời; mọi kết nối ưu tiên tải danh sách model sống từ API của nhà cung cấp (`GET /models` hoặc `/api/tags`).
- **Không đánh dấu `LIVE_INFERENCE_VERIFIED` nếu chưa thực hiện cuộc gọi API thật bằng credential hợp lệ của người dùng.** Các kiểm thử giao thức loopback trong SP-12A được phân loại trung thực là `MOCK_PASS` / `CONTRACT_PASS`.

---

## 1. Danh mục 11 Nhà cung cấp Chính (`status: SUPPORTED`)

| # | Provider ID | Tên hiển thị | Loại | Giao thức | Xác thực | Endpoint mặc định | Model Discovery | Streaming | Usage | Trạng thái kiểm chứng SP-12A |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `openai` | OpenAI | Cloud | `openai_chat` | `Authorization: Bearer` | `https://api.openai.com/v1` | Có (`/models`) | SSE | Có | `CONTRACT_PASS` / `LIVE_INFERENCE_UNVERIFIED` *(chưa có key thật)* |
| 2 | `gemini` | Google Gemini | Cloud | `gemini_rest` | Header `x-goog-api-key` | `https://generativelanguage.googleapis.com/v1beta` | Có (`/models`) | SSE (`alt=sse`) | Có (`usageMetadata`) | `MOCK_PASS` (loopback) / `LIVE_INFERENCE_UNVERIFIED` |
| 3 | `anthropic` | Anthropic Claude | Cloud | `anthropic_messages` | Header `x-api-key` + `anthropic-version` | `https://api.anthropic.com/v1` | Có (`/models`) | SSE (`content_block_delta`) | Có | `MOCK_PASS` (loopback) / `LIVE_INFERENCE_UNVERIFIED` |
| 4 | `deepseek` | DeepSeek | Cloud | `openai_chat` | `Authorization: Bearer` | `https://api.deepseek.com/v1` | Có (`/models`) | SSE | Có | `CONTRACT_PASS` / `LIVE_INFERENCE_UNVERIFIED` |
| 5 | `openrouter` | OpenRouter | Cloud | `openai_chat` | `Authorization: Bearer` | `https://openrouter.ai/api/v1` | Có (`/models`) | SSE | Có | `CONTRACT_PASS` / `LIVE_INFERENCE_UNVERIFIED` |
| 6 | `ollama` | Ollama (Self-Hosted) | Self-Hosted | `ollama_chat` | Optional Bearer | `http://127.0.0.1:11434` | Có (`/api/tags`) | NDJSON | Có | `MOCK_PASS` (loopback) / `LIVE_INFERENCE_UNVERIFIED` |
| 7 | `lmstudio` | LM Studio (Self-Hosted) | Self-Hosted | `openai_chat` | Optional Bearer | `http://127.0.0.1:1234/v1` | Có (`/models`) | SSE | Có | `CONTRACT_PASS` / `LIVE_INFERENCE_UNVERIFIED` |
| 8 | `vllm` | vLLM (Self-Hosted) | Self-Hosted | `openai_chat` | Optional Bearer | `http://127.0.0.1:8000/v1` | Có (`/models`) | SSE | Có | `CONTRACT_PASS` / `LIVE_INFERENCE_UNVERIFIED` |
| 9 | `litellm` | LiteLLM Proxy | Self-Hosted | `openai_chat` | `Authorization: Bearer` | `http://127.0.0.1:4000/v1` | Có (`/models`) | SSE | Có | `CONTRACT_PASS` / `LIVE_INFERENCE_UNVERIFIED` |
| 10 | `openai_compatible` | OpenAI-Compatible Custom | Enterprise / Custom | `openai_chat` | Optional Bearer | *(người dùng khai báo)* | Có (`/models`) | SSE | Có | `MOCK_PASS` (loopback) / `LIVE_INFERENCE_UNVERIFIED` |
| 11 | `internal_enterprise_gateway` | Internal Enterprise AI Gateway | Enterprise | `openai_chat` | `Authorization: Bearer` | *(theo allowlist quản trị)* | Có (`/models`) | SSE / JSON | Có | `CONTRACT_PASS` / `LIVE_INFERENCE_UNVERIFIED` |

---

## 2. Bốn Khung Mở rộng Sẵn sàng (`status: PLANNED_EXTENSION`)

| # | Provider ID | Tên hiển thị | Phương thức xác thực dự kiến | Trạng thái |
|---|---|---|---|---|
| 12 | `azure_openai` | Azure OpenAI | `api-key` header + deployment URL | `PLANNED_EXTENSION` (`UNVERIFIED`) |
| 13 | `aws_bedrock` | AWS Bedrock | AWS SigV4 / IAM Role trên server | `PLANNED_EXTENSION` (`UNVERIFIED`) |
| 14 | `vertex_ai` | Google Vertex AI | GCP OAuth2 / Workload Identity | `PLANNED_EXTENSION` (`UNVERIFIED`) |
| 15 | `mistral` | Mistral AI | `Authorization: Bearer` (OpenAI-compat) | `PLANNED_EXTENSION` (`UNVERIFIED`) |

---

## 3. Lưu ý Quan trọng về Dịch vụ Self-Hosted

Giao diện thêm kết nối và danh mục provider hiển thị cảnh báo bắt buộc đối với tất cả dịch vụ Self-Hosted (`ollama`, `lmstudio`, `vllm`, `litellm`, `openai_compatible`, `internal_enterprise_gateway`):
> *"Endpoint được gọi trực tiếp từ backend EW Server, KHÔNG phải từ trình duyệt của bạn. Địa chỉ `localhost` / `127.0.0.1` chỉ trỏ tới chính máy chủ chạy EW (chỉ hoạt động nếu dịch vụ LLM cài cùng máy chủ đó)."*
