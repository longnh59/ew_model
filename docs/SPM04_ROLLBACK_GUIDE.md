# SP-M04 — Hướng Dẫn Rollback & An Toàn Mặc Định (Rollback Guide)

## 1. Cấu Hình Feature Flag Mặc Định (`dq_ew/defaults.json`)

Toàn bộ 6 feature flag mới của SP-M04 trong `dq_ew/defaults.json` đều mặc định **`false`**:

```json
"spm04": {
  "dq_core_dimensions": false,
  "dq_statistical": false,
  "dq_pipeline_contract": false,
  "dq_reconciliation": false,
  "enterprise_lineage_impact": false,
  "operator_summary": false
}
```

Toàn bộ 32 template trong `dq_ew/config/dq_scenario_catalog.json` đều mặc định **`"enabled": false`**.

---

## 2. Quy Trình Rollback Tức Thì (Zero-Downtime, Không Mất Dữ Liệu)

1. **Rollback mức cấu hình (khuyến nghị, < 1 phút):**
   - Đặt lại toàn bộ 6 cờ trong khối `spm04` của `dq_ew/defaults.json` về `false`.
   - Khi cờ `false`, mọi method mới (`DQ_FRESHNESS`, `DQ_VOLUME`, `DQ_COMPLETENESS`, `DQ_UNIQUENESS`, `DQ_VALIDITY`, `DQ_CONSISTENCY`, `DQ_REFERENTIAL`, `DQ_DRIFT`, `DQ_COVERAGE`, `DQ_CROSS_METRIC`, `DQ_SCHEMA`, `DQ_PIPELINE`, `DQ_TIMELINESS`, `DQ_CONTRACT`, `DQ_RECONCILIATION`) tự động trả `SKIP` mà không ảnh hưởng bất kỳ monitor/lịch sử/sự cố nào thuộc baseline SP-M03 trở về trước.
   - Không có thay đổi schema bảng SQLite nào trong SP-M04 → không cần chạy migration rollback CSDL.
2. **Rollback mức mã nguồn (nếu cần gỡ hoàn toàn nhánh):**
   - Quay về base commit `09bd12c7117e6c560adef72a4782438b05d663ac` trên nhánh `feat/spm03-input-reliability-eta-robustness`.
   - Chạy lại bộ kiểm thử hồi quy 246 test baseline với `-W default` để xác nhận.
