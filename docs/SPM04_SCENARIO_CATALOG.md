# SP-M04 — Danh Mục Cảnh Báo Dùng Chung & Đầu Ra Chuẩn Người Vận Hành

## 1. Kiến Trúc Tách 5 Tầng Cấu Hình (Không Tạo Nguồn Cạnh Tranh)

| Tầng | Nguồn chuẩn duy nhất | Vai trò | Không được trộn lẫn với |
|---|---|---|---|
| **1. Alert Template** | `dq_ew/config/dq_scenario_catalog.json` | Khai báo mẫu cảnh báo cho 16 nhóm `DQ-01..DQ-16` (31 trường siêu dữ liệu, mặc định `enabled=false`), làm đầu vào cho UI cấu hình SP-M05 | Không ghi đè ngưỡng chạy thực tế trong `defaults.json` hoặc `policy.json` |
| **2. Model Defaults** | `dq_ew/defaults.json` | Tham số mô hình (`DEC-xx`) và feature flags (`spm02`, `spm02_1`, `spm03`, `spm04`) — tất cả mặc định `false` | Không chứa chính sách SLA/Tier |
| **3. Business Policy** | `dq_ew/policy.json` | Tier, ưu tiên `P1..P4`, SLA tiếp nhận/xử lý, giới hạn nguồn, quy tắc thông báo (`POL-01..POL-10`) | Không hardcode trong detector |
| **4. Monitor Instance** | `dq_ew/monitors.csv` (hoặc `cfg_monitors`) | Thể hiện cụ thể gắn một template vào một bảng/cột/segment thật | Không trộn với runtime result |
| **5. Runtime Result & Incident** | Bảng `result`, `incident`, `notification` trong SQLite + `OperatorIncidentSummary` | Kết quả đánh giá từng kỳ, sự cố đã gom nhóm, bằng chứng gốc & đo lại | Không lưu PII thô hoặc dữ liệu dòng thô |

---

## 2. Cấu Trúc 31 Trường Bắt Buộc Trong `dq_scenario_catalog.json`

Mỗi template cảnh báo trong `dq_ew/config/dq_scenario_catalog.json` (tổng `32` template bao phủ đầy đủ `16/16` nhóm `DQ-01..DQ-16`) gồm đầy đủ 31 trường:
`alert_code`, `dq_dimension`, `name_vi`, `description_vi`, `business_definition`, `business_impact`, `required_metrics`, `optional_metrics`, `detection_type`, `detector`, `applicability`, `aggregation_level`, `evaluation_frequency`, `baseline_requirement`, `threshold_source`, `severity_policy`, `tier_policy`, `consecutive_policy`, `maintenance_policy`, `holiday_policy`, `grace_period`, `owner_resolution`, `lineage_policy`, `notification_policy`, `recovery_condition`, `evidence_template`, `investigation_steps`, `suggested_remediation`, `openmetadata_mapping`, `enabled`, `version`.

- Toàn bộ template để `"enabled": false` để kích hoạt có kiểm soát theo từng bảng/domain sau khi có phê duyệt nghiệp vụ.
- Mọi ngưỡng chưa có phê duyệt chính thức được trỏ về `"policy.json / Chưa xác định"` thay vì gán cứng làm chính sách Production.

---

## 3. Hợp Đồng Đầu Ra Chuẩn Cho Người Vận Hành (`dq_ew/operator_summary.py`)

Hàm `build_operator_incident_summary()` tạo bản tóm tắt chuẩn bằng tiếng Việt dùng chung cho UI, OpenMetadata và Read-Only AI Advisor với các nguyên tắc an toàn bắt buộc:
1. **Chống rò rỉ PII / Raw Row / Secret:** Quét đệ quy từ chối mọi trường `raw_rows`, `sample_rows`, `password`, `api_key`, `token`, email, số điện thoại Việt Nam, hoặc CCCD thô (`OperatorSummarySafetyError`).
2. **Không bịa nguyên nhân gốc:** Mọi ứng viên trong `root_cause_candidates` nếu thiếu bằng chứng (`evidence == []`) tự động hạ xuống `confidence = "LOW"` và `status = "UNVERIFIED_HYPOTHESIS"`.
3. **Không tự động khắc phục:** Luôn khóa cứng `"approval_required": true` và `"auto_remediation_executed": false`.
4. **Dẫn chiếu OpenMetadata:** Gắn trường `openmetadata_refs` (chỉ định danh FQN/UUID offline, không gọi API thật trong SP-M04).
