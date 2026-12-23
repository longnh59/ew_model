# SP-M04 — 7 Nhóm Chất Lượng Dữ Liệu Cốt Lõi (DQ-01..DQ-07)

- **Vai trò:** Agent 2 — Senior Data Quality Engineer
- **Mã nguồn:** `dq_ew/dq_core_dimensions.py`, tích hợp trực tiếp trong `dq_ew/engine.py` (`Engine._eval`) dưới feature flag `spm04.dq_core_dimensions` (mặc định `false`).
- **Kiểm thử:** `dq_ew/test_spm04_core_dimensions.py` (4/4 test PASS).

---

## 1. Phạm Vi Bao Phủ Theo Từng Nhóm

| Nhóm | Method trong `Engine` | Các tình huống được kiểm chứng | Tái sử dụng & Bảo vệ |
|---|---|---|---|
| **DQ-01 Freshness** | `DQ_FRESHNESS` | Không có dữ liệu mới, cập nhật muộn, sai lịch (`off_schedule`), đứng yên dù `job_status=SUCCESS`, watermark không tiến (`watermark_advanced=False`), thiếu bản ghi trong cửa sổ | Bảo vệ `missing_observation -> SKIP`, không suy diễn `PASS` |
| **DQ-02 Volume** | `DQ_VOLUME` | Giảm/tăng đột ngột, zero rows, suy giảm kéo dài (`CUSUM`), tải lặp nhiều lần (`reload_count > 1`), DOW/EOM/ngày lễ hợp lệ vs giảm nghiêm trọng ngày lễ | Tái sử dụng `detect.mad_band` & `detect.cusum`; phân biệt `missing` vs `0` |
| **DQ-03 Completeness** | `DQ_COMPLETENESS` | Tăng `null_rate`, `empty_string_rate`, `default_value_rate`, thiếu trường bắt buộc, thiếu partition, thiếu ngày, thiếu nhóm nghiệp vụ, tải thiếu một phần batch | Chặn `denominator == 0` và bảng nhỏ (`min_denominator`) |
| **DQ-04 Uniqueness** | `DQ_UNIQUENESS` | Duplicate primary/business/composite key, giao dịch ghi nhận 2 lần, duplicate do retry, duplicate xuyên partition | Hỗ trợ ngưỡng tuyệt đối + tương đối; `denominator == 0 -> SKIP` |
| **DQ-05 Validity** | `DQ_VALIDITY` | Sai định dạng, ngoài miền, ngày không hợp lệ, số âm cấm, mã danh mục không tồn tại, sai độ dài, sai precision/scale, vi phạm đa cột | Kết hợp với `dq_ew/rules_validator.py`; chỉ xử lý số tổng hợp |
| **DQ-06 Consistency** | `DQ_CONSISTENCY` | Cùng đối tượng khác thông tin, mâu thuẫn giữa các bảng, trạng thái không đồng nhất, lệch tỷ giá/đơn vị đo, trạng thái nghiệp vụ không hợp lệ | MỚI trong SP-M04; hỗ trợ tuyệt đối + tương đối + `approved_exception` |
| **DQ-07 Referential Integrity** | `DQ_REFERENTIAL` | Orphan records, thiếu dimension, late-arriving dimension (chế độ `grace_period -> WARN`), quan hệ cha-con sai, khóa hết hiệu lực, bội số quan hệ `join_ratio > 1.0` | Không báo `FAIL` giả trong grace period của late-arriving dimension |

---

## 2. An Toàn Tài Nguyên & SQL Push-Down (R-05)

- Không tải dữ liệu dòng thô vào RAM; mọi detector làm việc trên tập chỉ số tổng hợp (`denominator`, `bad_count`, `rate`, `watermark_advanced`).
- Hàm `build_core_dq_pushdown_sql()` tái sử dụng `db_adapters.get_adapter(dialect).qid()` và kiểm tra định danh theo regex `^[A-Za-z_][A-Za-z0-9_]{0,127}$` để sinh truy vấn tổng hợp cho 7 dialect SQL mà không bị SQL injection.
- Mọi detector đều kiểm tra cửa sổ bảo trì (`in_maintenance -> SKIP`) và ngoại lệ đã duyệt (`approved_exception -> PASS`).
