# SP-09 — Giới hạn Mô hình, Lỗi Bỏ sót & Yêu cầu Dữ liệu Đầu vào (`SP09_MODEL_LIMITATIONS`)

- **Nguồn phân tích:** `benchmarks/enterprise_validation_v2/artifacts/summary.json` (`fn_analysis`, `fp_analysis`, `value_assessment`)
- **Nguyên tắc:** Công khai trung thực các loại lỗi mà hệ thống hiện tại **CHƯA thể phát hiện**, các trường hợp **bắt buộc dùng Business Rule**, dữ liệu đầu vào còn thiếu và điều kiện để triển khai trên dữ liệu doanh nghiệp thật.

---

## 1. Bóc tách 100% các trường hợp Bỏ sót (False Negative) của Full Engine (`E`)

Trong `2,730` lượt có sự cố thật (`91` kịch bản lỗi × `30` seed), Full Engine `E` bắt được `2,640` lượt (`Recall = 96.70%`, `P1 Recall = 99.95%`) và bỏ sót đúng **`90` lượt** tập trung vào **4 kịch bản** sau:

| Mã kịch bản | Nhóm DQ | Mức độ | Số seed bỏ sót / 30 | Nguyên nhân gốc | Phân loại giới hạn |
|---|---|---|---:|---|---|
| **`EV2-110`** (`undetectable_semantic_typo`) | `DQ-16` | P3 | **30 / 30** (`100%`) | Tên sản phẩm tiếng Việt sai chính tả 15% dòng; mọi chỉ số định lượng (`row_count`, `null_rate`, `dup_rate`, `schema`) đều bình thường. | **Ngoài khả năng thống kê** — cần bộ kiểm tra từ điển/ngữ nghĩa chuyên ngành. |
| **`EV2-111`** (`undetectable_legal_policy_change`) | `DQ-16` | P2 | **29 / 30** (`96.7%`) | Văn bản điều khoản đồng thuận phiên bản cũ chưa cập nhật; không có tín hiệu metric nếu thiếu metadata hợp đồng pháp lý. | **Thiếu dữ liệu đầu vào** — cần đối chiếu `policy_version` trong hợp đồng dữ liệu. |
| **`EV2-035`** (`novel_interest_rate_outlier`) | `DQ-05` | P2 | **30 / 30** (`100%`, `holdout_novel`) | Tỷ lệ bản ghi lãi suất vượt 100% là `0.9%`, vượt ngưỡng mong muốn `0.5%`, nhưng `dq_core_dimensions.evaluate_validity` hiện dùng ngưỡng mặc định nội bộ `1%` (`fail_rate=0.01`) khi khóa `max_invalid_rate` không khớp tên tham số mặc định. | **Cấu hình rule & tên tham số** — cần đồng nhất contract tham số `max_invalid_rate` / `fail_rate` trong `dq_core_dimensions.py`. |
| **`EV2-102`** (`root_cause_cascade_lineage`) | `DQ-16` | P1 | **1 / 30** (`3.3%`) | 1/30 seed có biến động nền ngẫu nhiên rộng trùng ngày sụt giảm khiến `z`-score của 1 kịch bản rơi sát biên ngưỡng. | **Nhiễu biên thống kê** (tỷ lệ bỏ sót P1: `0.05%` = `1/1,950`). |

---

## 2. Phân định Rạch ròi: Loại Lỗi Nào KHÔNG Thể Dùng Thống kê (Bắt buộc Business Rule)

Kết quả đối chứng `B` (Statistical Only: `58.28%` Recall) vs `C` (Statistical + Business Rules: `93.08%` Recall) chứng minh bằng số liệu rằng **6 nhóm lỗi doanh nghiệp sau KHÔNG thể dựa vào phát hiện bất thường thống kê** mà bắt buộc phải khai báo bằng Business Rule / Data Contract:

1. **Sai doanh thu nhưng đúng `row_count` (`DQ-11`: `EV2-069..075`, `117`):** Thống kê theo số dòng bỏ sót `100%`. Bắt buộc có luật đối soát Decimal giữa nguồn – đích hoặc bảng sổ cái – báo cáo.
2. **Thiếu dữ liệu một tỉnh / một kênh bị che lấp bởi tổng toàn quốc — Simpson's Paradox (`DQ-14`: `EV2-089..092`, `095`):** Thống kê cấp bảng bỏ sót `87–100%`. Bắt buộc có danh sách phân khúc kỳ vọng (`expected_segments`) và kiểm tra độ phủ từng phân khúc.
3. **Thay đổi Schema phá vỡ & thay đổi quyền (`DQ-09`: `EV2-055..058`, `061`):** Thống kê metric bỏ sót `100%`. Bắt buộc có `STATE_DIFF` / `classify_schema_diff` gắn với hợp đồng tương thích.
4. **Vi phạm miền giá trị (`DQ-05`) & nhất quán chéo cột (`DQ-06`):** Số tiền âm, lãi suất > 100%, trạng thái `COMPLETED` nhưng `amount = 0` — bắt buộc dùng rule nghiệp vụ.
5. **Nạp lại dữ liệu cũ (`EV2-002`) & đứng watermark (`EV2-004`):** `row_count` trông hoàn toàn bình thường; bắt buộc có kiểm tra `watermark_advanced` và `watermark_regressed`.
6. **Duplicate nhỏ trên dữ liệu tài chính (`EV2-025`, `0.35%`):** Nằm dưới nhiễu nền thống kê nhưng vi phạm quy định kế toán; bắt buộc có luật `duplicate_count <= max_allowed`.

---

## 3. Các Hạn chế Hiện hữu & Dữ liệu Đầu vào Còn Thiếu

1. **Độ chính xác xác minh phục hồi một phần (`Recovery Detection Accuracy = 51.67%`):** Khi độ trễ freshness giảm từ `110` phút xuống `42` phút (phục hồi một phần, vẫn chưa đạt SLA `<= 30` phút), bộ MAD thuần túy có thể xem `42` phút là chưa vượt `k_fail` -> cần kết hợp ngưỡng SLA cứng khi kiểm tra phục hồi (`remeasure`), không chỉ dựa vào MAD lịch sử.
2. **FP trên batch khởi động chậm rồi phục hồi (`EV2-079`, `30/30` FP):** Chế độ `recovery_policy_mode` hiện giữ ở `shadow` để bảo vệ P1; muốn giảm FP này cần sự phê duyệt chính sách vận hành chính thức.
3. **Tính nhạy tham số của `dq_core_dimensions`:** `evaluate_consistency` (báo lỗi cứng khi `conflict_count > 0`, gây `30/30` FP trên `EV2-040`) và `evaluate_validity` (bỏ sót `0.9%` trên `EV2-035`) cho thấy cần chuẩn hóa bảng cấu hình ngưỡng theo Tier trước khi chạy trên dữ liệu thật.
4. **Dữ liệu đầu vào còn thiếu trong mô phỏng hiện tại & cần có khi lên dữ liệu thật:**
   - Lịch thay đổi mã ETL / lịch release ứng dụng (để phân biệt drift do deploy hợp lệ vs lỗi).
   - Metadata hợp đồng dữ liệu có phiên bản (`contract_version`, `policy_version`, `approved_adjustment_amount`).
   - Dữ liệu lịch sử ngày lễ nhiều năm (ít nhất 2–3 chu kỳ Tết / 2-9 / 11-11) để hiệu chuẩn riêng biên độ ngày lễ theo từng bảng.
   - Bảng ánh xạ SLA & dung sai chính thức cho từng Tier do chủ sở hữu nghiệp vụ phê duyệt (`Q-26`, `Q-58`, `Q-59`).

---

## 4. Điều kiện Tiên quyết Để Triển khai trên Dữ liệu Doanh nghiệp Thật

1. Chạy tối thiểu **14–30 ngày ở chế độ `SHADOW`** trên dữ liệu thật để đo FPR thực tế và hiệu chuẩn ngưỡng theo từng bảng/Tier trước khi chuyển sang `ACTIVE`.
2. Bắt buộc khai báo bộ **Business Rules tối thiểu** cho bảng Tier 1/2 (khóa chính, đối soát tiền Decimal, danh sách phân khúc tỉnh/kênh, hợp đồng schema, lịch ngày lễ/EOM).
3. Chốt chính thức các quyết định nghiệp vụ mở (`Q-26`, `Q-58`, `Q-59`) và kiểm chứng tích hợp trên PostgreSQL 15/16 thật + OpenMetadata DEV thật + 6 DB dialect ngoài SQLite.
