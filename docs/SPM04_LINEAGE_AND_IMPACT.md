# SP-M04 — Lineage, Phân Tích Nguyên Nhân Gốc & Phạm Vi Ảnh Hưởng (DQ-12)

- **Vai trò:** Agent 6 — Enterprise Metadata Architect
- **Mã nguồn:** `datamind_deploy/enterprise_lineage.py` (tương thích định danh OpenMetadata FQN + UUIDv5).
- **Kiểm thử:** `datamind_deploy/test_spm04_lineage_impact.py` (4/4 test phủ đủ 14 kịch bản + fixture doanh nghiệp 5 domain / 50 bảng / 10 pipeline / 10 mart / 5 dashboard / 10 user / 5 team).

---

## 1. Luồng Tương Quan Sự Cố & Phân Tích Nguyên Nhân Gốc (Mermaid)

```mermaid
flowchart TD
    SIG["Tập tín hiệu bất thường đang mở"] --> TRAV["Duyệt đồ thị Upstream (Cycle-Safe BFS)"]
    TRAV --> HAS_UP{"Có upstream cùng lỗi<br/>theo đồ thị lineage?"}
    HAS_UP -- "Có" --> CHILD["DOWNSTREAM_IMPACT<br/>Khử trùng thông báo con"]
    HAS_UP -- "Không" --> MISS_LINK{"Thiếu liên kết /<br/>tài sản ngoài catalog?"}
    MISS_LINK -- "Có" --> UNK["UNKNOWN_CAUSE<br/>Không suy diễn từ timestamp"]
    MISS_LINK -- "Không" --> CONF{"Có bằng chứng<br/>xác nhận gốc?"}
    CONF -- "Có" --> ROOT_C["CONFIRMED_ROOT_CAUSE"]
    CONF -- "Không" --> UP_OK{"Có upstream nhưng<br/>đều khỏe mạnh?"}
    UP_OK -- "Có" --> IND["INDEPENDENT_INCIDENT"]
    UP_OK -- "Không" --> ROOT_P["ROOT_CAUSE_CANDIDATE"]
```

## 2. Luồng Định Tuyến Chủ Sở Hữu (Owner Resolution)

```mermaid
flowchart LR
    ASSET["Tài sản bị sự cố (FQN)"] --> OWN{"Danh sách owner<br/>trong catalog"}
    OWN -- "Có >=1 owner active" --> ACT["Giao active owner(s) + Team<br/>(MULTI_OWNER_ACTIVE / ACTIVE_OWNER)"]
    OWN -- "Chỉ có owner inactive" --> INACT["Bỏ qua user inactive<br/>Fallback về Team Queue"]
    OWN -- "Không có owner" --> MISS["MISSING_OWNER<br/>Đẩy hàng đợi Escalation"]
```

## 3. Luồng Xác Minh Phục Hồi (Recovery Verification)

```mermaid
flowchart LR
    ROOT_RE["Đo lại sự cố gốc (Root Asset)"] --> R_OK{"Root == PASS?"}
    R_OK -- "Không" --> KEEP["Giữ mở sự cố gốc & con"]
    R_OK -- "Có" --> D_CHK["Đo lại toàn bộ Downstream bị ảnh hưởng"]
    D_CHK --> D_OK{"100% Downstream == PASS?"}
    D_OK -- "Không" --> BLOCK["Cho đóng gốc nhưng CHẶN<br/>đóng tự động sự cố con"]
    D_OK -- "Có" --> CLOSE["Đủ điều kiện đóng thủ công<br/>(FULL_RECOVERY_VERIFIED)"]
```

## 4. Các Ràng Buộc Đã Thực Thi

- Không suy diễn quan hệ nhân quả chỉ dựa vào tương quan thời gian.
- Phát hiện và ngăn lặp vô hạn khi đồ thị lineage có vòng lặp (`lineage_cycle_detected=True`).
- Đánh dấu đề xuất nâng mức ưu tiên khi bảng Tier 4 ảnh hưởng trực tiếp tới báo cáo Tier 1 mà không tự ghi đè cấu hình Tier chính thức.
- Tái tính phạm vi tác động khi `lineage_version` thay đổi trong thời gian sự cố đang mở.
