# SP-10 — Quyết Định Phát Hành & Cổng Thẩm Định Độc Lập (`REVIEW`)

> **Nhánh bàn giao:** `feat/sp10-runtime-model-qualification`  
> **Base commit:** `f257756a6ab1f486b1d419fc0cdf877d8c8e273d` (`feat/sp09-enterprise-model-validation`)  
> **Trạng thái hiện tại:** **`REVIEW` — Dừng để thẩm định kiến trúc & kiểm định độc lập (KHÔNG merge `main`, KHÔNG triển khai DEV/PROD)**

---

## 1. Kết luận mức độ sẵn sàng (Trung thực, phân cấp rõ)

| Môi trường / Cổng | Phán quyết SP-10 | Cơ sở bằng chứng |
|---|---|---|
| **Offline Qualification & Code Review** | **PASS (READY FOR INDEPENDENT AUDIT)** | `325/325` test PASS (`-W default`, `0` warning); `F-84`, `F-86` (+`F-86a/b`), `F-87`, `F-88` đã sửa và chứng minh; `F-85` và `Agent 5 ETA` đã định lượng đầy đủ 30 seed; 0 sửa đổi thư mục đóng băng |
| **Triển khai Pilot (DEV/UAT chế độ SHADOW)** | **CONDITIONAL — CHỜ 3 CỔNG HẠ TẦNG** | Cần hoàn tất: (1) chạy integration test xác minh trên **PostgreSQL thật** (đóng `UNVERIFIED_ON_LIVE_PG`), (2) xác minh REST/OIDC trên **OpenMetadata DEV**, (3) kiểm thử read-only trên 1–2 dialect CSDL Pilot |
| **Triển khai Production (Vận hành chính thức)** | **NOT READY (BLOCKED BY GOVERNANCE & LIVE PILOT)** | Cần hoàn tất Pilot 30 ngày trên dữ liệu thật + phê duyệt chính thức bằng văn bản cho **`Q-26`, `Q-58`, `Q-59`**, chính sách ưu tiên Tier 2/Batch SLA (F-85), và TTL bằng chứng đo lại (F-88) |

---

## 2. Danh sách quyết định nghiệp vụ mở (KHÔNG tự chốt trong SP-10)

1. **`Q-26` (IAM & Phân quyền theo Role OpenMetadata):** Giữ cấu hình mapping động, chờ phê duyệt ma trận quyền chính thức.
2. **`Q-58` (Kênh & khung giờ gửi thông báo / Digest):** Giữ cấu hình động, giữ nguyên `aggregate_only` (không truyền PII).
3. **`Q-59` (Đóng sự cố tự động hay bắt buộc thủ công):** `sp10_recovery_verifier` khóa `auto_closed = False` (`0` ca tự đóng), chờ phê duyệt trước khi mở tùy chọn khác.
4. **Chính sách ưu tiên P1/P2/P3 (F-85):** Đề xuất Shadow (`P1->P3: 30->0`, `P2->P1: 511->150`, `Exact P1 Precision: 76.38%->90.00%`) giữ ở trạng thái `SHADOW_ONLY_NOT_ACTIVE`, chờ phê duyệt.
5. **TTL hiệu lực bằng chứng đo lại & số kỳ ổn định liên tiếp (F-88):** Giữ dưới dạng tham số chính sách cấu hình được.

---

## 3. Hướng dẫn tái lập đầy đủ cho Thẩm định viên độc lập

Chạy trực tiếp trên nhánh `feat/sp10-runtime-model-qualification`:

```bash
# 1. Kiểm thử toàn bộ SP-10 findings (F-84, F-81/F-83, F-88)
python -W default -m unittest datamind_deploy/test_sp10_findings_f84_f88.py datamind_deploy/test_sp10_recovery_verifier.py -v

# 2. Chạy tái lập kiểm định 30 seed (F-85, F-86/F-87, F-88, Agent 5 ETA) & xuất artifacts
python -W default -m benchmarks.runtime_qualification_v3.run_qualification --seeds 30

# 3. Chạy kiểm thử QA độc lập bộ v3 (khớp CSV vs JSON, chống hardcode/leakage)
python -W default -m unittest benchmarks.runtime_qualification_v3.test_benchmark -v

# 4. Chạy toàn bộ 325 test hồi quy CI
python -W default -m unittest discover -s dq_ew -p "test*.py"
python -W default -m unittest discover -s live_lab -p "test*.py"
python -W default -m unittest discover -s datamind_deploy -p "test*.py"
python -W default -m unittest \
  benchmarks.early_warning.test_benchmark \
  benchmarks.early_warning_v2.test_benchmark \
  benchmarks.early_warning_v2_1.test_benchmark \
  benchmarks.early_warning_v2_2.test_benchmark \
  benchmarks.early_warning_v2_3.test_benchmark \
  benchmarks.enterprise_dq_v1.test_benchmark \
  benchmarks.enterprise_validation_v2.test_benchmark \
  benchmarks.runtime_qualification_v3.test_benchmark
```

---

## 4. Danh mục 9 tài liệu bàn giao SP-10
1. `docs/SP10_FINDINGS_F84_F88.md`
2. `docs/SP10_TRANSACTION_INTEGRITY.md`
3. `docs/SP10_PRIORITY_CALIBRATION.md`
4. `docs/SP10_RUNTIME_PARITY.md`
5. `docs/SP10_RECOVERY_VALIDATION.md`
6. `docs/SP10_ETA_VALIDATION.md`
7. `docs/SP10_BUSINESS_ACCEPTANCE.md`
8. `docs/SP10_QA_REPORT.md`
9. `docs/SP10_RELEASE_DECISION.md`
